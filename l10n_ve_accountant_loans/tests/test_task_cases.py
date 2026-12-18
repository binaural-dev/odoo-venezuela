"""Casos de prueba de la tarea 88153 (hoja de casos) que no cubren las otras pruebas, todos
llenando formularios con Form: Ajustes, plan, bloqueo tras confirmar, tasas al publicar y
cancelación."""

from datetime import date

from odoo.exceptions import UserError
from odoo.tests import Form, freeze_time, tagged

from odoo.addons.l10n_ve_accountant.tests.common_rates import set_rate

from .common import START, TODAY, LoanCommon


@tagged("post_install", "-at_install", "l10n_ve_accountant_loans")
class TestTaskCases(LoanCommon):
    def _lines(self, loan):
        return loan.line_ids.sorted("date")

    def _amls(self, move, account):
        return move.line_ids.filtered(lambda l: l.account_id == account)

    def _plan(self, amount, rate, term, **kwargs):
        """Préstamo con el plan aplicado pero sin confirmar."""
        loan_values = kwargs.pop("loan_values", {})
        with freeze_time(TODAY):
            loan = self._new_loan(**loan_values)
            self._compute_loan(loan, amount, rate, term, **kwargs)
        return loan

    # -------------------------------------------------- A. Ajustes (casos 1 y 3)
    def test_case_03_rate_source_options_and_manual_rate_on_post(self):
        selection = self.env["account.loan"]._fields["rate_source"].selection
        self.assertEqual([key for key, _label in selection], ["company", "manual"])
        loan, _wiz = self._full_flow(
            10000,
            12,
            12,
            term_unit="months",
            currency=self.usd,
            loan_values={"name": "manual", "rate_source": "manual"},
        )
        self.assertEqual(loan.rate_source, "manual")
        plan_rate = self._lines(loan)[1].rate
        # la tasa BCV del día de la cuota 2 cambia, pero con fuente manual rige la de la línea
        set_rate(self.env, self.usd, "2026-12-31", self.company, 905.0)
        self._post_due("2026-12-31")
        interest = self._moves(loan, "interest")[1]
        self.assertEqual(interest.state, "posted")
        self.assertAlmostEqual(interest.loan_installment_rate, plan_rate, 4)
        self.assertNotAlmostEqual(interest.loan_installment_rate, 905.0, 1)

    # ---------------------------------------- B. Asistente (casos 12, 13 y 14)
    def test_case_12_a365f_changes_the_interest_in_any_currency(self):
        a365 = self._plan(100000, 1, 1, method="A/365F", loan_values={"name": "A365"})
        e360 = self._plan(100000, 1, 1, method="30E/360", loan_values={"name": "E360"})
        lines, base = self._lines(a365), self._lines(e360)
        self.assertAlmostEqual(lines[0].interest, 16.44, 2)
        self.assertAlmostEqual(lines[0].principal, 8362.10, 2)
        self.assertAlmostEqual(lines[1].interest, 77.83, 2)
        self.assertAlmostEqual(lines[0].payment, 8378.54, 2)  # la cuota se mantiene
        self.assertAlmostEqual(base[0].interest, 16.67, 2)
        self.assertAlmostEqual(base[1].interest, 76.37, 2)

    def test_case_13_fixed_rate_uses_the_disbursement_rate_in_every_installment(self):
        loan = self._plan(100000, 1, 1, mode="fixed", loan_values={"name": "fija"})
        lines = self._lines(loan)
        self.assertEqual(lines.mapped("rate"), [888.1183] * 12)
        self.assertAlmostEqual(sum(lines.mapped("payment_alt")), 113.13, 2)
        # el modo fija no ofrece devaluación estimada
        wizard = self.env["account.loan.compute.wizard"]
        self.assertNotIn("estimated_devaluation", wizard._fields)

    def test_case_14_manual_disbursement_rate_recalculates_the_alternate_currency(self):
        loan = self._plan(
            10000,
            12,
            12,
            term_unit="months",
            currency=self.usd,
            mode="fixed",
            disbursement_rate=900.0,
            loan_values={"name": "tasa manual"},
        )
        lines = self._lines(loan)
        self.assertEqual(loan.disbursement_rate, 900.0)
        self.assertEqual(lines.mapped("rate"), [900.0] * 12)
        self.assertAlmostEqual(lines[0].payment_alt, 799641.00, 2)  # 888,49 USD × 900
        self.assertAlmostEqual(lines[0].payment, 888.49, 2)  # los USD no cambian

    # ------------------------------ C. Formulario y plan (casos 15, 16 y 17)
    def test_case_15_apply_moves_currencies_rate_and_plan_to_the_form(self):
        loan = self._plan(100000, 1, 1, loan_values={"name": "A"})
        with Form(loan) as form:
            self.assertEqual(form.amount_borrowed, 100000.0)
            self.assertAlmostEqual(form.amount_borrowed_alt, 112.60, 2)
            self.assertAlmostEqual(form.interest, 474.75, 2)
            self.assertAlmostEqual(form.interest_alt, 0.47, 2)
            self.assertEqual(form.loan_currency_id, self.vef)
            self.assertEqual(form.alternate_currency_id, self.usd)
            self.assertEqual(form.disbursement_rate, 888.1183)
            self.assertEqual(form.duration_display, "1 year (12 months)")

    def test_case_16_plan_columns_and_totals_in_both_currencies(self):
        loan = self._plan(10000, 12, 12, term_unit="months", currency=self.usd, loan_values={"name": "B"})
        lines = self._lines(loan)
        with Form(loan) as form:
            self.assertEqual(len(form.line_ids), 12)
        for field_name in ("rate", "principal_alt", "interest_alt", "payment_alt", "outstanding_balance_alt"):
            self.assertIn(field_name, lines._fields)
        self.assertAlmostEqual(sum(lines.mapped("payment_alt")), sum(l.payment * l.rate for l in lines), 4)
        self.assertAlmostEqual(lines[-1].outstanding_balance_alt, 0.0, 4)

    def test_case_17_currencies_and_rate_are_locked_after_confirming(self):
        loan, _wiz = self._full_flow(10000, 12, 12, term_unit="months", currency=self.usd, loan_values={"name": "B"})
        self.assertEqual(loan.state, "running")
        for field_name, value in (
            ("loan_currency_id", self.eur),
            ("alternate_currency_id", self.eur),
            ("disbursement_rate", 900.0),
            ("rate_source", "manual"),
        ):
            with self.subTest(field_name):
                form = Form(loan)  # sin guardar: el campo es de solo lectura al confirmar
                with self.assertRaises(AssertionError):
                    setattr(form, field_name, value)

    # ----------------------------------- F. Tasas al publicar (casos 37 y 38)
    def test_case_37_confirming_without_the_rate_of_a_due_installment_is_blocked(self):
        rate = self.env["res.currency.rate"].search(
            [("currency_id", "=", self.usd.id), ("name", "=", date(2026, 11, 30)), ("company_id", "=", self.company.id)]
        )
        rate.unlink()
        # el asistente ya avisa al aplicar; se aplica con la tasa y se quita después
        with freeze_time(TODAY):
            set_rate(self.env, self.usd, "2026-11-30", self.company, 910.3213)
            loan = self._new_loan(name="sin tasa")
            self._compute_loan(loan, 10000, 12, 12, term_unit="months", currency=self.usd)
            self.env["res.currency.rate"].search(
                [("currency_id", "=", self.usd.id), ("name", "=", date(2026, 11, 30)), ("company_id", "=", self.company.id)]
            ).unlink()
            with self.assertRaisesRegex(UserError, "no USD rate for these dates"):
                loan.action_confirm()
            self.assertEqual(loan.state, "draft")
            self.assertFalse(loan.line_ids.generated_move_ids)
            set_rate(self.env, self.usd, "2026-11-30", self.company, 910.3213)
            loan.action_confirm()
        self.assertEqual(loan.state, "running")

    def test_case_38_the_real_rate_of_the_day_replaces_the_plan_rate_up_and_down(self):
        for label, real_rate in (("sube", 950.0), ("baja", 880.0)):
            with self.subTest(label), self.env.cr.savepoint():
                loan, _wiz = self._full_flow(
                    10000, 12, 12, term_unit="months", currency=self.usd, loan_values={"name": f"BCV {label}"}
                )
                plan_rate = self._lines(loan)[1].rate
                set_rate(self.env, self.usd, "2026-12-31", self.company, real_rate)
                self._post_due("2026-12-31")
                interest = self._moves(loan, "interest")[1]
                self.assertEqual(interest.state, "posted")
                self.assertNotAlmostEqual(plan_rate, real_rate, 1)
                self.assertAlmostEqual(self._lines(loan)[1].rate, real_rate, 4)
                usd_interest = self._lines(loan)[1].interest
                self.assertAlmostEqual(self._amls(interest, self.expense).debit, usd_interest * real_rate, delta=0.01)
                self.assertAlmostEqual(self._amls(interest, self.expense).amount_currency, usd_interest, 2)
                # sin diferencial propio: lo registra la revaluación estándar de Odoo
                self.assertFalse(self._moves(loan, "exchange"))
                set_rate(self.env, self.usd, "2026-12-31", self.company, self.usd_rate(date(2026, 12, 31)))

    # ------------------------------------------------ G. Cancelar (caso 41)
    def test_case_41_cancel_removes_drafts_and_reverses_the_posted_entries(self):
        loan, _wiz = self._full_flow(
            10000,
            12,
            12,
            term_unit="months",
            currency=self.usd,
            loan_values={"name": "cancelar", "disbursement_account_id": self.bank_usd.id},
        )
        drafts = self._moves(loan, state="draft")
        posted = self._moves(loan, state="posted")
        self.assertTrue(drafts and posted)
        loan.action_cancel()
        self.assertEqual(loan.state, "cancelled")
        self.assertFalse(drafts.exists())
        self.assertTrue(all(m.reversal_move_ids for m in posted))
