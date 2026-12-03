from datetime import date

from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import Form, freeze_time, tagged

from .common import START, TODAY, LoanCommon


@tagged("post_install", "-at_install", "l10n_ve_accountant_loans")
class TestValidations(LoanCommon):
    """Validaciones, ajustes y casos de borde."""

    def test_loan_form_settings_tab(self):
        """Cuentas, diario, fuente de la tasa y revaluación se cargan y se guardan desde el
        formulario, y el préstamo muestra moneda, tasa y duración."""
        with Form(self.env["account.loan"]) as form:
            form.name = "Formulario"
            form.long_term_account_id = self.long_term
            form.short_term_account_id = self.short_term
            form.expense_account_id = self.expense
            form.journal_id = self.journal
            form.rate_source = "manual"
            form.revaluation = "period_end"
            form.disbursement_account_id = self.bank_usd
            form.loan_currency_id = self.usd
            self.assertEqual(form.alternate_currency_id, self.vef)
            # las cuentas cambiarias solo se ofrecen en préstamos en divisa
            form.exchange_loss_account_id = self.loss
            form.exchange_gain_account_id = self.gain
        loan = form.save()
        self.assertEqual(loan.exchange_loss_account_id, self.loss)
        self.assertEqual(loan.exchange_gain_account_id, self.gain)
        self.assertEqual(loan.rate_source, "manual")
        self.assertEqual(loan.revaluation, "period_end")
        self.assertEqual(loan.rate_currency_id, self.usd)

    def test_loss_and_gain_accounts_only_offer_the_right_types(self):
        fields = self.env["account.loan"]._fields
        self.assertIn("expense", str(fields["exchange_loss_account_id"].domain))
        self.assertIn("income_other", str(fields["exchange_gain_account_id"].domain))

    def test_foreign_loan_without_exchange_accounts_cannot_be_confirmed(self):
        with freeze_time(TODAY):
            loan = self._new_loan(
                name="sin cuentas", exchange_loss_account_id=False, exchange_gain_account_id=False
            )
            self._compute_loan(loan, 10000, 12, 12, term_unit="months", currency=self.usd)
            with self.assertRaisesRegex(UserError, "exchange loss and exchange gain"):
                loan.action_confirm()
            self.assertEqual(loan.state, "draft")
            self.assertFalse(loan.line_ids.generated_move_ids)
            # con las cuentas se confirma
            loan.write({"exchange_loss_account_id": self.loss.id, "exchange_gain_account_id": self.gain.id})
            loan.action_confirm()
            self.assertEqual(loan.state, "running")

    def test_bs_loan_does_not_need_exchange_accounts(self):
        with freeze_time(TODAY):
            loan = self._new_loan(
                name="Bs", exchange_loss_account_id=False, exchange_gain_account_id=False
            )
            self._compute_loan(loan, 100000, 1, 1)
            loan.action_confirm()
        self.assertEqual(loan.state, "running")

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
        wizard.action_save()
        self.assertEqual(loan.disbursement_rate, 850.0)

    def test_skip_until_date_skips_past_installments_and_the_allocation(self):
        with freeze_time(TODAY):
            loan = self._new_loan(
                name="saltar", skip_until_date=date(2026, 12, 31), disbursement_account_id=self.bank_usd.id
            )
            self._compute_loan(loan, 10000, 12, 12, term_unit="months", currency=self.usd)
            loan.action_confirm()
        self.assertFalse(self._moves(loan, "assign"))
        self.assertEqual(min(self._moves(loan, "interest").mapped("date")), date(2026, 12, 31))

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

    def test_spanish_translations(self):
        """Mensajes y textos del módulo en es_VE."""
        self.env["res.lang"]._activate_lang("es_VE")
        self.env["ir.module.module"]._load_module_terms(["l10n_ve_accountant_loans"], ["es_VE"])
        env = self.env(context=dict(self.env.context, lang="es_VE"))
        loan = env["account.loan"].browse(
            self._new_loan(name="traducción", exchange_loss_account_id=False, exchange_gain_account_id=False).id
        )
        with freeze_time(TODAY):
            self._compute_loan(loan, 10000, 12, 12, term_unit="months", currency=self.usd)
            with self.assertRaisesRegex(UserError, "necesita las cuentas de pérdida y ganancia cambiaria"):
                loan.action_confirm()
        self.assertEqual(loan.duration_display, "1 año (12 meses)")
        self.assertEqual(
            env["account.loan"]._fields["exchange_loss_account_id"].get_description(env)["string"],
            "Cuenta de pérdida cambiaria",
        )
        self.assertEqual(
            dict(env["account.loan"]._fields["revaluation"].get_description(env)["selection"])["none"],
            "No revaluar (usar revaluación estándar de Odoo)",
        )
