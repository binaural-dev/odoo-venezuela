import re
from datetime import date

from odoo.tests import Form, freeze_time, tagged
from odoo.tools.misc import format_date, formatLang

from .common import TODAY, START, LoanCommon


@tagged("post_install", "-at_install", "l10n_ve_accountant_loans")
class TestWizardPlan(LoanCommon):
    """"Compute" wizard: currencies, duration in years or months and preview. Each test goes
    through the full flow: create the loan, compute with the wizard, apply and review the plan
    left on the form."""

    def _lines(self, loan):
        return loan.line_ids.sorted("date")

    def test_case_a_bs_with_usd_alternate(self):
        """Case A: 100,000 Bs at 1 % for 1 year, USD alternate (the company default)."""
        loan, wizard = self._full_flow(100000, 1, 1, loan_values={"name": "A"})
        lines = self._lines(loan)
        self.assertEqual(loan.loan_currency_id, self.vef)
        self.assertEqual(loan.alternate_currency_id, self.usd)
        self.assertFalse(loan.is_foreign_loan)
        self.assertEqual(len(lines), 12)
        first = lines[0]
        self.assertEqual(first.date, date(2026, 11, 30))
        self.assertAlmostEqual(first.principal, 8361.87, 2)
        self.assertAlmostEqual(first.interest, 16.67, 2)
        self.assertAlmostEqual(first.payment, 8378.54, 2)
        self.assertAlmostEqual(sum(lines.mapped("principal")), 100000.00, 2)
        self.assertAlmostEqual(sum(lines.mapped("interest")), 474.75, 2)
        self.assertAlmostEqual(sum(lines.mapped("payment")), 100474.75, 2)
        self.assertAlmostEqual(loan.duration, 12)
        self.assertEqual(loan.duration_display, "1 year (12 months)")
        # alternate currency: each installment converted with its own rate (the BCV of its day)
        self.assertAlmostEqual(first.rate, 910.3213, 3)
        self.assertAlmostEqual(first.principal_alt, 9.19, 2)
        self.assertAlmostEqual(first.interest_alt, 0.02, 2)
        self.assertAlmostEqual(first.payment_alt, 9.20, 2)
        self.assertAlmostEqual(first.outstanding_balance_alt, 100.67, 2)
        self.assertAlmostEqual(sum(lines.mapped("principal_alt")), 96.24, 2)
        self.assertAlmostEqual(sum(lines.mapped("interest_alt")), 0.47, 2)
        self.assertAlmostEqual(sum(lines.mapped("payment_alt")), 96.72, 2)
        # the alternate principal is not the amount borrowed converted at disbursement
        self.assertNotAlmostEqual(sum(lines.mapped("principal_alt")), loan.amount_borrowed_alt, 0)
        self.assertAlmostEqual(loan.amount_borrowed_alt, 112.60, 2)

    def test_case_b_usd_with_bs_alternate(self):
        """Case B: 10,000 USD at 12 % for 12 months, Bs alternate."""
        loan, wizard = self._full_flow(
            10000, 12, 12, term_unit="months", currency=self.usd, loan_values={"name": "B"}
        )
        lines = self._lines(loan)
        self.assertEqual(loan.loan_currency_id, self.usd)
        self.assertEqual(loan.alternate_currency_id, self.vef)
        self.assertTrue(loan.is_foreign_loan)
        self.assertEqual(loan.disbursement_rate, 888.1183)
        self.assertAlmostEqual(lines[0].payment, 888.49, 2)
        self.assertAlmostEqual(sum(lines.mapped("principal")), 10000.00, 2)
        self.assertAlmostEqual(sum(lines.mapped("interest")), 571.97, 2)
        self.assertAlmostEqual(sum(lines.mapped("payment")), 10571.97, 2)
        # Bs alternate: each installment at its rate
        self.assertAlmostEqual(lines[0].payment_alt, 888.49 * lines[0].rate, 1)
        self.assertAlmostEqual(lines[0].outstanding_balance, 9131.51, 2)
        self.assertEqual(loan.amount_borrowed_alt, 8881183.00)

    def test_case_c_bs_with_eur_alternate(self):
        """Case C: 100,000 Bs at 1 % for 1 year, EUR alternate."""
        loan, wizard = self._full_flow(100000, 1, 1, alternate=self.eur, loan_values={"name": "C"})
        lines = self._lines(loan)
        self.assertEqual(loan.alternate_currency_id, self.eur)
        self.assertEqual(loan.disbursement_rate, 989.7190)
        self.assertAlmostEqual(lines[0].principal, 8361.87, 2)
        self.assertAlmostEqual(lines[0].rate, 989.7190 * 1.025, 3)
        self.assertAlmostEqual(lines[0].payment_alt, 8378.54 / (989.7190 * 1.025), 2)

    def test_term_in_years_equals_term_in_months(self):
        loan_years, _ = self._full_flow(100000, 1, 1, term_unit="years", loan_values={"name": "años"})
        loan_months, _ = self._full_flow(100000, 1, 12, term_unit="months", loan_values={"name": "meses"})
        self.assertEqual(
            self._lines(loan_years).mapped(lambda l: (l.date, l.principal, l.interest)),
            self._lines(loan_months).mapped(lambda l: (l.date, l.principal, l.interest)),
        )
        # a duration that is not a multiple of 12 is also respected
        loan18, _ = self._full_flow(100000, 1, 18, term_unit="months", loan_values={"name": "18m"})
        self.assertEqual(len(self._lines(loan18)), 18)
        self.assertAlmostEqual(sum(loan18.line_ids.mapped("principal")), 100000, 2)
        self.assertEqual(loan18.duration_display, "1 year (18 months)")

    def test_payment_at_anniversary_and_methods(self):
        """Both payment types and the 30E/360 and A/365F methods are respected in any currency."""
        for currency in (self.vef, self.usd):
            for payment in ("end_of_month", "at_anniversary"):
                for method in ("30E/360", "A/365F"):
                    with self.subTest(currency=currency.name, payment=payment, method=method):
                        loan, _ = self._full_flow(
                            10000,
                            12,
                            12,
                            term_unit="months",
                            currency=currency,
                            payment=payment,
                            method=method,
                            loan_values={"name": f"{currency.name}-{payment}-{method}"},
                        )
                        lines = self._lines(loan)
                        self.assertEqual(len(lines), 12)
                        self.assertAlmostEqual(sum(lines.mapped("principal")), 10000, 2)
                        if payment == "end_of_month":
                            self.assertEqual(lines[0].date, date(2026, 11, 30))
                        else:
                            self.assertEqual(lines[0].date, date(2026, 12, 24))
                        self.assertTrue(all(l.rate for l in lines))

    def test_installment_rate_modes(self):
        """BCV of the day (default) or fixed. The projected/devaluation modes no longer exist."""
        selection = dict(self.env["account.loan"]._fields["installment_rate_mode"].selection)
        self.assertEqual(list(selection), ["fixed", "bcv"])
        self.assertNotIn("estimated_devaluation", self.env["account.loan"]._fields)
        self.assertNotIn("revaluation", self.env["account.loan"]._fields)
        bcv, _ = self._full_flow(
            10000, 12, 12, term_unit="months", currency=self.usd, loan_values={"name": "bcv"}
        )
        fixed, _ = self._full_flow(
            10000, 12, 12, term_unit="months", currency=self.usd, mode="fixed", loan_values={"name": "fija"}
        )
        self.assertEqual(bcv.installment_rate_mode, "bcv")
        self.assertAlmostEqual(self._lines(bcv)[0].rate, self.usd_rate(date(2026, 11, 30)), 4)
        self.assertAlmostEqual(self._lines(bcv)[1].rate, self.usd_rate(date(2026, 12, 31)), 4)
        # fixed: all installments with the disbursement rate; the due one (30/11) was posted on
        # confirmation and its rate was replaced by the BCV of its day
        self.assertEqual(self._lines(fixed).mapped("rate")[1:], [888.1183] * 11)
        self.assertAlmostEqual(self._lines(fixed)[0].rate, 910.3213, 3)

    def test_bcv_plan_uses_the_last_known_rate_for_future_days(self):
        """No estimated devaluation: days without a loaded rate use the latest available one."""
        loan = self._new_loan(name="futuro")
        wizard = self.env["account.loan.compute.wizard"].browse(loan.action_open_compute_wizard()["res_id"])
        with freeze_time(TODAY), Form(wizard) as form:
            form.loan_currency_id = self.usd
            form.loan_amount = 10000
            form.interest_rate = 12
            form.loan_term = 48
            form.term_unit = "months"
            form.start_date = START
        rows = wizard._get_plan_rows()
        last_known = self.usd_rate(date(2027, 12, 31))
        self.assertAlmostEqual(rows[-1]["rate"], last_known, 4)  # 2030: no rate, uses the latest
        self.assertEqual(rows[-1]["rate"], rows[-2]["rate"])

    def test_preview_matches_the_saved_plan_with_anniversary_payment(self):
        """With payment on the anniversary pyloan leaves a 0.01 balance: the preview absorbs it
        like the saved plan does and ends at 0."""
        loan = self._new_loan(name="aniversario")
        wizard = self.env["account.loan.compute.wizard"].browse(loan.action_open_compute_wizard()["res_id"])
        with freeze_time(TODAY), Form(wizard) as form:
            form.loan_amount = 100000
            form.interest_rate = 1
            form.loan_term = 12
            form.term_unit = "months"
            form.start_date = START
            form.payment_end_of_month = "at_anniversary"
            form.first_payment_date = date(2026, 12, 24)
        rows = wizard._get_plan_rows()
        self.assertAlmostEqual(sum(r["principal"] for r in rows), 100000.00, 2)
        self.assertAlmostEqual(rows[-1]["balance"], 0.0, 2)
        with freeze_time(TODAY):
            wizard.action_save()
        saved = self._lines(loan)
        self.assertEqual([round(r["principal"], 2) for r in rows], [round(l.principal, 2) for l in saved])
        self.assertAlmostEqual(saved[-1].outstanding_balance, 0.0, 2)

    def test_preview_shows_month_end_dates_in_both_currencies(self):
        """The preview shows 30/11, 31/12 and 28/02 (not one day earlier) and the totals."""
        loan = self._new_loan(name="preview")
        wizard = self.env["account.loan.compute.wizard"].browse(loan.action_open_compute_wizard()["res_id"])
        with freeze_time(TODAY), Form(wizard) as form:
            form.loan_currency_id = self.usd
            form.loan_amount = 10000
            form.interest_rate = 12
            form.loan_term = 12
            form.term_unit = "months"
            form.start_date = START
        preview = wizard.preview
        env = self.env
        for expected in (date(2026, 11, 30), date(2026, 12, 31), date(2027, 2, 28)):
            self.assertIn(format_date(env, expected), preview)
        for wrong in (date(2026, 11, 29), date(2026, 12, 30), date(2027, 2, 27)):
            self.assertNotIn(format_date(env, wrong), preview)
        self.assertIn("Total", preview)
        self.assertIn("10,000.00", preview)
        self.assertIn("10,571.97", preview)
        self.assertIn("Rate", preview)
        # all installments (not only 5 + 5), with the rate at 6 decimals (the "Tasa" precision) and in local format
        self.assertNotIn("...", preview)
        self.assertEqual(len(re.findall(r"(?m)^\d\d/\d\d/\d{4}", preview)), 12)
        precision = self.env["decimal.precision"].precision_get("Tasa")
        self.assertIn(formatLang(self.env, 1004.8243, digits=precision), preview)
        lengths = {len(l) for l in preview.splitlines()}
        self.assertEqual(len(lengths), 1)  # aligned columns, no line shorter
        self.assertLessEqual(max(lengths), 150)

    def test_alternate_defaults_to_company_foreign_currency(self):
        loan = self._new_loan(name="defaults")
        wizard = self.env["account.loan.compute.wizard"].browse(loan.action_open_compute_wizard()["res_id"])
        self.assertEqual(wizard.loan_currency_id, self.vef)
        self.assertEqual(wizard.alternate_currency_id, self.usd)
        with Form(wizard) as form:
            form.loan_currency_id = self.eur
            self.assertEqual(form.alternate_currency_id, self.vef)
            form.loan_currency_id = self.vef
            form.alternate_currency_id = self.eur
        self.assertEqual(wizard.alternate_currency_id, self.eur)
