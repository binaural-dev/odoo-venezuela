from datetime import date

from odoo.tests import tagged

from .common import LoanCommon


@tagged("post_install", "-at_install", "l10n_ve_accountant_loans")
class TestExchangeDifference(LoanCommon):
    """Diferencial cambiario de los préstamos en divisa: pérdida si la tasa sube, ganancia si
    baja, sin diferencial en préstamos en Bs y sin duplicarlo cuando no se revalúa."""

    def _amls(self, move, account):
        return move.line_ids.filtered(lambda l: l.account_id == account)

    def _usd_loan(self, name, term=12, **loan_values):
        loan, _wiz = self._full_flow(
            10000,
            12,
            term,
            term_unit="months",
            currency=self.usd,
            loan_values={"name": name, "disbursement_account_id": self.bank_usd.id, **loan_values},
        )
        return loan

    def _liability(self, loan):
        """(Bs, USD) de toda la deuda: debe valer el saldo en divisa × la tasa del cierre."""
        balance, foreign = self._balance_of(loan.short_term_account_id, loan.long_term_account_id)
        return -balance, -foreign

    def test_rate_goes_up_is_a_loss(self):
        loan = self._usd_loan("sube")
        exchange = self._moves(loan, "exchange")[0]
        self.assertTrue(self._amls(exchange, self.loss).debit > 0)
        self.assertFalse(self._amls(exchange, self.gain))
        self.assertGreater(loan.exchange_difference_total, 0)
        bs, usd = self._liability(loan)
        self.assertAlmostEqual(bs, usd * 910.3213, 1)

    def test_rate_goes_down_is_a_gain(self):
        # la tasa real baja 1 % por mes aunque el plan proyectara una devaluación de 2,5 %
        self._seed_rates(usd_growth=0.99)
        loan = self._usd_loan("baja")
        lines = loan.line_ids.sorted("date")
        rate1 = self.usd_rate(date(2026, 11, 30), growth=0.99)
        exchange = self._moves(loan, "exchange")[0]
        diff = 10000 * (rate1 - 888.1183)
        self.assertLess(diff, 0)
        gain = self._amls(exchange, self.gain)
        self.assertAlmostEqual(gain.credit, -diff, 1)
        self.assertFalse(self._amls(exchange, self.loss))
        # va contra la cuenta del préstamo: la deuda en Bs baja
        self.assertAlmostEqual(self._amls(exchange, self.short_term).debit, -diff, 1)
        self.assertLess(loan.exchange_difference_total, 0)
        # la tasa del plan (proyectada) se reemplazó por la real
        self.assertAlmostEqual(lines[0].rate, rate1, 3)
        bs, usd = self._liability(loan)
        self.assertAlmostEqual(bs, usd * rate1, 1)
        # cuota 2: sigue bajando y se publica a la tasa de su día
        self._pay_installment(loan, lines[0], lines[0].payment, date(2026, 11, 30))
        self._post_due("2026-12-31")
        exchange2 = self._moves(loan, "exchange")[1]
        rate2 = self.usd_rate(date(2026, 12, 31), growth=0.99)
        self.assertAlmostEqual(
            self._amls(exchange2, self.gain).credit, lines[0].outstanding_balance * (rate1 - rate2), 1
        )

    def test_rate_up_then_down_flips_the_side_of_the_entry(self):
        loan = self._usd_loan("sube-baja")
        lines = loan.line_ids.sorted("date")
        self._pay_installment(loan, lines[0], lines[0].payment, date(2026, 11, 30))
        # a partir de diciembre la tasa real cae por debajo de la de noviembre
        for day, value in ((date(2026, 12, 31), 900.0), (date(2027, 1, 31), 880.0)):
            self.env["res.currency.rate"].search(
                [("name", "=", day), ("currency_id", "=", self.usd.id), ("company_id", "=", self.company.id)]
            ).inverse_company_rate = value
        self._post_due("2026-12-31")
        exchange2 = self._moves(loan, "exchange")[1]
        # la proyectada (pérdida) se vuelve ganancia con la tasa real
        self.assertTrue(self._amls(exchange2, self.gain))
        self.assertFalse(self._amls(exchange2, self.loss) and self._amls(exchange2, self.loss).debit)
        self.assertAlmostEqual(
            self._amls(exchange2, self.gain).credit, lines[0].outstanding_balance * (910.3213 - 900.0), 1
        )
        self._pay_installment(loan, lines[1], lines[1].payment, date(2026, 12, 31), rate=900.0)
        bs, usd = self._liability(loan)
        self.assertAlmostEqual(bs, usd * 900.0, 1)

    def test_bs_loan_has_no_exchange_difference(self):
        for alternate in (self.usd, self.eur):
            with self.subTest(alternate.name):
                loan, _wiz = self._full_flow(
                    100000, 1, 1, alternate=alternate, loan_values={"name": f"Bs-{alternate.name}"}
                )
                self._post_due("2027-12-01")
                self.assertFalse(self._moves(loan, "exchange"))
                self.assertEqual(loan.exchange_difference_total, 0.0)

    def test_no_revaluation_does_not_post_the_difference_twice(self):
        loan = self._usd_loan("sin revaluar", revaluation="none", exchange_loss_account_id=False)
        self.assertFalse(self._moves(loan, "exchange"))
        self._post_due("2027-12-01")
        self.assertFalse(self._moves(loan, "exchange"))
        self.assertTrue(self._moves(loan, "interest"))

    def test_revaluation_at_month_end_dates_the_entry_on_the_last_day(self):
        loan, _wiz = self._full_flow(
            10000,
            12,
            12,
            term_unit="months",
            currency=self.usd,
            payment="at_anniversary",
            loan_values={"name": "fin de mes", "revaluation": "period_end"},
        )
        lines = loan.line_ids.sorted("date")
        self.assertEqual(lines[0].date, date(2026, 12, 24))
        exchange = self._moves(loan, "exchange")
        self.assertEqual(exchange[0].date, date(2026, 12, 31))
        self.assertEqual(self._moves(loan, "interest")[0].date, date(2026, 12, 24))
        # el diferencial usa la tasa del cierre del mes sobre la del cierre anterior (el desembolso)
        self._post_due("2026-12-31")
        self.assertEqual(exchange[0].state, "posted")
        self.assertAlmostEqual(
            self._amls(exchange[0], self.loss).debit,
            10000 * (self.usd_rate(date(2026, 12, 31)) - 888.1183),
            1,
        )

    def test_payment_on_another_date_leaves_the_realized_difference_for_reconciliation(self):
        """Si la cuota se paga con otra tasa, el diferencial realizado lo genera la
        conciliación estándar; el saldo en divisa queda correcto."""
        loan = self._usd_loan("pago tardío")
        lines = loan.line_ids.sorted("date")
        late = date(2026, 12, 31)
        self._pay_installment(loan, lines[0], lines[0].payment, late)
        bs, usd = self._liability(loan)
        self.assertAlmostEqual(usd, 10000 - lines[0].principal, 2)
        late_rate = self.usd_rate(late)
        self.assertGreater(late_rate, 910.3213)
        # residuo en Bs que el asiento estándar de diferencia de cambio absorbería
        self.assertAlmostEqual(bs - usd * 910.3213, lines[0].payment * (910.3213 - late_rate), 1)

    def test_manual_rate_source_uses_the_rate_of_the_line(self):
        loan = self._usd_loan("manual", rate_source="manual")
        lines = loan.line_ids.sorted("date")
        exchange = self._moves(loan, "exchange")[0]
        # con tasa manual el asiento toma la del plan, no la de la tabla
        self.assertAlmostEqual(exchange.loan_installment_rate, lines[0].rate, 3)
        self.assertAlmostEqual(
            self._amls(exchange, self.loss).debit, 10000 * (lines[0].rate - loan.disbursement_rate), 1
        )
        lines[1].rate = 950.0
        self._post_due("2026-12-31")
        exchange2 = self._moves(loan, "exchange")[1]
        self.assertAlmostEqual(exchange2.loan_installment_rate, 950.0, 3)
