import re
from datetime import date

from odoo.tests import Form, freeze_time, tagged
from odoo.tools.misc import format_date, formatLang

from .common import TODAY, START, LoanCommon


@tagged("post_install", "-at_install", "l10n_ve_accountant_loans")
class TestWizardPlan(LoanCommon):
    """Asistente "Calcular": monedas, plazo en años o meses y previsualización. Cada prueba
    recorre el flujo completo: crear el préstamo, calcular con el asistente, aplicar y revisar el
    plan que queda en el formulario."""

    def _lines(self, loan):
        return loan.line_ids.sorted("date")

    def test_case_a_bs_with_usd_alternate(self):
        """Caso A: 100.000 Bs al 1 % a 1 año, alterna USD (por defecto la de la compañía)."""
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
        # moneda alterna: cada cuota convertida con su propia tasa (la BCV de su día)
        self.assertAlmostEqual(first.rate, 910.3213, 3)
        self.assertAlmostEqual(first.principal_alt, 9.19, 2)
        self.assertAlmostEqual(first.interest_alt, 0.02, 2)
        self.assertAlmostEqual(first.payment_alt, 9.20, 2)
        self.assertAlmostEqual(first.outstanding_balance_alt, 100.67, 2)
        self.assertAlmostEqual(sum(lines.mapped("principal_alt")), 96.24, 2)
        self.assertAlmostEqual(sum(lines.mapped("interest_alt")), 0.47, 2)
        self.assertAlmostEqual(sum(lines.mapped("payment_alt")), 96.72, 2)
        # el principal en alterna no es el monto prestado convertido al desembolso
        self.assertNotAlmostEqual(sum(lines.mapped("principal_alt")), loan.amount_borrowed_alt, 0)
        self.assertAlmostEqual(loan.amount_borrowed_alt, 112.60, 2)

    def test_case_b_usd_with_bs_alternate(self):
        """Caso B: 10.000 USD al 12 % a 12 meses, alterna Bs."""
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
        # alterna en Bs: cada cuota por su tasa
        self.assertAlmostEqual(lines[0].payment_alt, 888.49 * lines[0].rate, 1)
        self.assertAlmostEqual(lines[0].outstanding_balance, 9131.51, 2)
        self.assertEqual(loan.amount_borrowed_alt, 8881183.00)

    def test_case_c_bs_with_eur_alternate(self):
        """Caso C: 100.000 Bs al 1 % a 1 año, alterna EUR."""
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
        # un plazo que no es múltiplo de 12 también se respeta
        loan18, _ = self._full_flow(100000, 1, 18, term_unit="months", loan_values={"name": "18m"})
        self.assertEqual(len(self._lines(loan18)), 18)
        self.assertAlmostEqual(sum(loan18.line_ids.mapped("principal")), 100000, 2)
        self.assertEqual(loan18.duration_display, "1 year (18 months)")

    def test_payment_at_anniversary_and_methods(self):
        """Los dos tipos de pago y los métodos 30E/360 y A/365F se respetan en cualquier moneda."""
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
        """BCV del día (por defecto) o fija. Los modos proyectado/devaluación ya no existen."""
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
        # fija: todas las cuotas con la tasa del desembolso; la ya vencida (30/11) se publicó al
        # confirmar y su tasa se reemplazó por la BCV de su día
        self.assertEqual(self._lines(fixed).mapped("rate")[1:], [888.1183] * 11)
        self.assertAlmostEqual(self._lines(fixed)[0].rate, 910.3213, 3)

    def test_bcv_plan_uses_the_last_known_rate_for_future_days(self):
        """Sin devaluación estimada: los días sin tasa cargada usan la última disponible."""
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
        self.assertAlmostEqual(rows[-1]["rate"], last_known, 4)  # 2030: sin tasa, usa la última
        self.assertEqual(rows[-1]["rate"], rows[-2]["rate"])

    def test_preview_matches_the_saved_plan_with_anniversary_payment(self):
        """Con pago en el aniversario pyloan deja 0,01 de saldo: la previsualización lo absorbe
        igual que el plan guardado y cierra en 0."""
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
        """La previsualización muestra 30/11, 31/12 y 28/02 (no un día antes) y los totales."""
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
        # todas las cuotas (no solo 5 + 5), con la tasa a 6 decimales (la precisión "Tasa") y en formato local
        self.assertNotIn("...", preview)
        self.assertEqual(len(re.findall(r"(?m)^\d\d/\d\d/\d{4}", preview)), 12)
        precision = self.env["decimal.precision"].precision_get("Tasa")
        self.assertIn(formatLang(self.env, 1004.8243, digits=precision), preview)
        lengths = {len(l) for l in preview.splitlines()}
        self.assertEqual(len(lengths), 1)  # columnas alineadas, ninguna línea más corta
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
