from datetime import date

from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import Form, freeze_time, tagged

from .common import START, TODAY, LoanCommon


@tagged("post_install", "-at_install", "l10n_ve_accountant_loans")
class TestValidations(LoanCommon):
    """Validaciones, ajustes y casos de borde."""

    def test_loan_form_settings_tab(self):
        """Cuentas, diario y fuente de la tasa se cargan y se guardan desde el formulario, y el
        préstamo muestra moneda, tasa y duración. Ya no hay revaluación ni cuentas cambiarias."""
        with Form(self.env["account.loan"]) as form:
            form.name = "Formulario"
            form.long_term_account_id = self.long_term
            form.short_term_account_id = self.short_term
            form.expense_account_id = self.expense
            form.journal_id = self.journal
            form.rate_source = "manual"
            form.disbursement_account_id = self.bank_usd
            form.loan_currency_id = self.usd
            self.assertEqual(form.alternate_currency_id, self.vef)
        loan = form.save()
        self.assertEqual(loan.rate_source, "manual")
        self.assertEqual(loan.rate_currency_id, self.usd)
        for removed in ("revaluation", "exchange_loss_account_id", "exchange_gain_account_id", "exchange_difference_total"):
            self.assertNotIn(removed, loan._fields)

    def test_long_and_short_term_accounts_only_offer_the_right_types(self):
        fields = self.env["account.loan"]._fields
        self.assertIn("liability_non_current", str(fields["long_term_account_id"].domain))
        self.assertIn("liability_current", str(fields["short_term_account_id"].domain))

    def test_wrong_default_accounts_are_dropped(self):
        """El estándar precarga las cuentas del último préstamo: si no son del tipo del campo
        (p. ej. una cuenta por cobrar como corto plazo) no se ofrecen."""
        receivable = self.env["account.account"].create(
            {"code": "1.1.25.001", "name": "Por cobrar", "account_type": "asset_receivable"}
        )
        self._new_loan(name="previo", short_term_account_id=receivable.id)
        values = self.env["account.loan"].default_get(["long_term_account_id", "short_term_account_id"])
        self.assertNotIn("short_term_account_id", values)
        self.assertEqual(values.get("long_term_account_id", self.long_term.id), self.long_term.id)

    def test_foreign_loan_does_not_need_exchange_accounts(self):
        with freeze_time(TODAY):
            loan = self._new_loan(name="USD sin cuentas cambiarias")
            self._compute_loan(loan, 10000, 12, 12, term_unit="months", currency=self.usd)
            loan.action_confirm()
        self.assertEqual(loan.state, "running")
        self.assertFalse(self._moves(loan, "exchange"))

    def test_disbursement_account_in_another_currency_blocks_the_confirmation(self):
        usd_account = self.env["account.account"].create(
            {
                "code": "1.1.03.001",
                "name": "Banco $",
                "account_type": "asset_cash",
                "currency_id": self.usd.id,
            }
        )
        with freeze_time(TODAY):
            loan = self._new_loan(name="EUR a banco USD", disbursement_account_id=usd_account.id)
            self._compute_loan(loan, 10000, 12, 12, term_unit="months", currency=self.eur)
            with self.assertRaisesRegex(UserError, "disbursement account"):
                loan.action_confirm()
            self.assertEqual(loan.state, "draft")
            self.assertFalse(loan.line_ids.generated_move_ids)
            # con una cuenta en la moneda del préstamo (o sin moneda) se confirma
            loan.disbursement_account_id = self.bank_usd
            loan.action_confirm()
        self.assertEqual(loan.state, "running")

    def test_zero_interest_loan_has_no_interest_entries_and_can_close(self):
        with freeze_time(TODAY):
            loan = self._new_loan(name="0 %")
            self._compute_loan(loan, 12000, 0, 12, term_unit="months", currency=self.usd)
            loan.action_confirm()
        lines = loan.line_ids.sorted("date")
        self.assertEqual(len(lines), 12)
        self.assertAlmostEqual(lines[0].payment, 1000.0, 2)
        self.assertFalse(self._moves(loan, "interest"))
        # sin asiento de intereses, la cuota cuenta como atendida al llegar su fecha
        with freeze_time(TODAY):
            self.assertTrue(lines[0].is_payment_move_posted)
            self.assertFalse(lines[1].is_payment_move_posted)

    def test_standard_checks_still_apply(self):
        with freeze_time(TODAY):
            loan = self._new_loan(name="estándar")
            self._compute_loan(loan, 10000, 12, 12, term_unit="months", currency=self.usd)
            loan.expense_account_id = False
            with self.assertRaisesRegex(UserError, "accounts should be set"):
                loan.action_confirm()
            loan.expense_account_id = self.expense
            loan.amount_borrowed = 9000
            with self.assertRaisesRegex(UserError, "should be equal to the sum of the principals"):
                loan.action_confirm()

    def test_currency_constraints(self):
        loan = self._new_loan(name="monedas")
        with self.assertRaises(ValidationError):
            loan.alternate_currency_id = loan.loan_currency_id
        with self.assertRaises(ValidationError):
            loan.write({"loan_currency_id": self.usd.id, "alternate_currency_id": self.eur.id})
        loan.write({"loan_currency_id": self.eur.id})
        # un préstamo en divisa tiene siempre la moneda de la compañía como alterna
        self.assertEqual(loan.alternate_currency_id, self.vef)
        self.assertTrue(loan.is_foreign_loan)

    def test_missing_disbursement_rate_blocks_the_wizard(self):
        loan = self._new_loan(name="sin tasa")
        wizard = self.env["account.loan.compute.wizard"].browse(loan.action_open_compute_wizard()["res_id"])
        with Form(wizard) as form:
            form.loan_currency_id = self.usd
            form.loan_amount = 1000
            form.interest_rate = 12
            form.loan_term = 12
            form.term_unit = "months"
            form.start_date = date(2026, 10, 1)  # antes de la primera tasa sembrada
        self.assertEqual(wizard.disbursement_rate, 0.0)
        with self.assertRaisesRegex(ValidationError, "no rate"):
            wizard.action_save()
        wizard.disbursement_rate = 850.0
        # con tasa manual no se exigen las tasas BCV de las cuotas (el plan no tiene ninguna)
        loan.rate_source = "manual"
        wizard.action_save()
        self.assertEqual(loan.disbursement_rate, 850.0)

    def test_skip_until_date_is_inclusive(self):
        """Las cuotas con fecha igual o anterior a "Saltarse hasta" no generan asientos (ni la
        asignación): con 30/11 la primera cuota que se registra es la del 31/12."""
        with freeze_time(TODAY):
            loan = self._new_loan(
                name="saltar", skip_until_date=date(2026, 11, 30), disbursement_account_id=self.bank_usd.id
            )
            self._compute_loan(loan, 10000, 12, 12, term_unit="months", currency=self.usd)
            loan.action_confirm()
        self.assertFalse(self._moves(loan, "assign"))
        self.assertEqual(min(self._moves(loan, "interest").mapped("date")), date(2026, 12, 31))
        self.assertEqual(len(self._moves(loan, "interest")), 11)

    def test_cancel_and_set_to_draft_remove_the_generated_entries(self):
        loan, _wiz = self._full_flow(
            10000, 12, 12, term_unit="months", currency=self.usd, loan_values={"name": "cancelar"}
        )
        drafts = self._moves(loan, state="draft")
        self.assertTrue(drafts)
        loan.action_set_to_draft()
        self.assertEqual(loan.state, "draft")
        self.assertFalse(drafts.exists())
        # los asientos ya publicados se revierten, no se borran
        posted = loan.line_ids.generated_move_ids.filtered(lambda m: m.state == "posted" and not m.reversed_entry_id)
        self.assertTrue(all(m.reversal_move_ids for m in posted))

    def test_company_without_alternate_currency_keeps_the_standard_entries(self):
        """Sin moneda alterna ni préstamo en divisa se conserva el comportamiento del estándar
        (asiento de pago y reclasificación)."""
        company = self.env["res.company"].create({"name": "Sin alterna", "currency_id": self.vef.id})
        self.env.user.company_ids |= company
        env = self.env(context=dict(self.env.context, allowed_company_ids=company.ids))
        Account = env["account.account"]
        accounts = {
            code: Account.create({"code": code, "name": code, "account_type": t})
            for code, t in (("L1", "liability_non_current"), ("S1", "liability_current"), ("E1", "expense"))
        }
        journal = env["account.journal"].create(
            {"name": "Loan 2", "code": "LN2", "type": "general", "company_id": company.id}
        )
        with freeze_time(TODAY):
            loan = env["account.loan"].create(
                {
                    "name": "estándar",
                    "company_id": company.id,
                    "journal_id": journal.id,
                    "long_term_account_id": accounts["L1"].id,
                    "short_term_account_id": accounts["S1"].id,
                    "expense_account_id": accounts["E1"].id,
                }
            )
            self.assertFalse(loan.rate_currency_id)
            wizard = env["account.loan.compute.wizard"].browse(loan.action_open_compute_wizard()["res_id"])
            with Form(wizard) as form:
                form.loan_amount = 100000
                form.interest_rate = 1
                form.loan_term = 12
                form.term_unit = "months"
                form.start_date = START
            wizard.action_save()
            loan.action_confirm()
        moves = loan.line_ids.generated_move_ids
        self.assertFalse(any(moves.mapped("loan_entry_type")))
        self.assertTrue(moves.filtered("is_loan_payment_move"))
        self.assertEqual(len(moves.filtered("is_loan_payment_move")), 12)
        self.assertFalse(any(m.foreign_currency_id == self.usd for m in moves if m.foreign_currency_id))

    def test_apply_requires_the_past_rates(self):
        """Al aplicar se revisa que todas las tasas de las cuotas ya vencidas estén cargadas; las
        futuras no importan."""
        loan = self._new_loan(name="faltan tasas")
        self.env["res.currency.rate"].search(
            [("currency_id", "=", self.usd.id), ("name", "=", date(2026, 11, 30)), ("company_id", "=", self.company.id)]
        ).unlink()
        wizard = self.env["account.loan.compute.wizard"].browse(loan.action_open_compute_wizard()["res_id"])
        with freeze_time(TODAY), Form(wizard) as form:
            form.loan_currency_id = self.usd
            form.loan_amount = 10000
            form.interest_rate = 12
            form.loan_term = 12
            form.term_unit = "months"
            form.start_date = START
        with freeze_time(TODAY), self.assertRaisesRegex(ValidationError, "no USD rate for these dates"):
            wizard.action_save()
        self.assertFalse(loan.line_ids)

    def test_post_requires_the_exact_rate_of_the_day(self):
        """Al publicar una cuota la tasa es la BCV exacta del día: sin ella no se publica (ya no
        se usa la del día anterior)."""
        loan, _wiz = self._full_flow(10000, 12, 12, term_unit="months", currency=self.usd, loan_values={"name": "exacta"})
        rate = self.env["res.currency.rate"].search(
            [("currency_id", "=", self.usd.id), ("name", "=", date(2026, 12, 31)), ("company_id", "=", self.company.id)]
        )
        rate.unlink()
        interest = self._moves(loan, "interest")[1]
        with freeze_time("2026-12-31 16:00:00"), self.assertRaisesRegex(UserError, "no rate assigned"):
            interest.action_post()
        self.assertEqual(interest.state, "draft")

    def test_spanish_translations(self):
        """Mensajes y textos del módulo en es_VE."""
        self.env["res.lang"]._activate_lang("es_VE")
        self.env["ir.module.module"]._load_module_terms(["l10n_ve_accountant_loans"], ["es_VE"])
        env = self.env(context=dict(self.env.context, lang="es_VE"))
        usd_account = self.env["account.account"].create(
            {"code": "1.1.03.002", "name": "Banco $", "account_type": "asset_cash", "currency_id": self.usd.id}
        )
        loan = env["account.loan"].browse(
            self._new_loan(name="traducción", disbursement_account_id=usd_account.id).id
        )
        with freeze_time(TODAY):
            self._compute_loan(loan, 10000, 12, 12, term_unit="months", currency=self.eur)
            with self.assertRaisesRegex(UserError, "La cuenta de desembolso"):
                loan.action_confirm()
        self.assertEqual(loan.duration_display, "1 año (12 meses)")
        self.assertEqual(
            env["account.loan"]._fields["installment_rate_mode"].get_description(env)["string"],
            "Tasa de las cuotas",
        )
        self.assertEqual(
            dict(env["account.loan"]._fields["installment_rate_mode"].get_description(env)["selection"])["fixed"],
            "Fija",
        )
