from datetime import date

from odoo.tests import freeze_time, tagged

from .common import TODAY, LoanCommon


@tagged("post_install", "-at_install", "l10n_ve_accountant_loans")
class TestEntriesFlow(LoanCommon):
    """Asientos del préstamo, de la confirmación a la última cuota: asignación, intereses,
    reclasificación, publicación automática con la tasa real y pago desde el banco."""

    def _amls(self, move, account):
        return move.line_ids.filtered(lambda l: l.account_id == account)

    # ---------------------------------------------------------------- Caso A
    def test_case_a_bs_with_usd_alternate_entries(self):
        loan, _wiz = self._full_flow(
            100000, 1, 1, loan_values={"name": "A", "disbursement_account_id": self.bank_bs.id}
        )
        self.assertEqual(loan.state, "running")
        lines = loan.line_ids.sorted("date")
        # asignación: Dr banco Bs / Cr CP, a la fecha del desembolso (ya publicada)
        assign = self._moves(loan, "assign")
        self.assertEqual(len(assign), 1)
        self.assertEqual(assign.state, "posted")
        self.assertEqual(assign.date, date(2026, 11, 24))
        self.assertAlmostEqual(self._amls(assign, self.bank_bs).debit, 100000.00, 2)
        self.assertAlmostEqual(self._amls(assign, self.short_term).credit, 100000.00, 2)
        self.assertFalse(self._amls(assign, self.long_term))  # 12 cuotas: todo es corto plazo
        # Bs: sin diferencial ni reclasificación (solo 12 cuotas)
        self.assertFalse(self._moves(loan, "exchange"))
        self.assertFalse(self._moves(loan, "reclass"))
        # intereses de la cuota 1: publicados, en Bs, con el equivalente USD como referencia
        interest = self._moves(loan, "interest")
        self.assertEqual(len(interest), 12)
        first = interest[0]
        self.assertEqual((first.date, first.state), (date(2026, 11, 30), "posted"))
        expense = self._amls(first, self.expense)
        self.assertAlmostEqual(expense.debit, 16.67, 2)
        self.assertAlmostEqual(self._amls(first, self.short_term).credit, 16.67, 2)
        self.assertEqual(expense.currency_id, self.vef)
        self.assertEqual(first.foreign_currency_id, self.usd)
        self.assertAlmostEqual(expense.foreign_debit, 0.02, 2)
        # las demás cuotas esperan su fecha, con publicación automática
        self.assertTrue(all(m.state == "draft" and m.auto_post == "at_date" for m in interest[1:]))
        # pago de la cuota 1 desde el banco: 8.378,54 Bs; el saldo del préstamo es el pendiente
        self._pay_installment(loan, lines[0], 8378.54, date(2026, 11, 30))
        balance, _ = self._balance_of(self.short_term)
        self.assertAlmostEqual(balance, -(100000 + 16.67 - 8378.54), 2)
        self.assertAlmostEqual(-balance, lines[0].outstanding_balance, 2)
        # llegada la fecha de la cuota 2 el cron la publica con la tasa BCV del día
        self._post_due("2026-12-31")
        second = interest[1]
        self.assertEqual(second.state, "posted")
        self.assertAlmostEqual(second.loan_installment_rate, self.usd_rate(date(2026, 12, 31)), 3)
        self.assertAlmostEqual(lines[1].rate, self.usd_rate(date(2026, 12, 31)), 3)

    def test_case_a_closes_after_last_installment(self):
        loan, _wiz = self._full_flow(
            100000, 1, 1, loan_values={"name": "A cierre", "disbursement_account_id": self.bank_bs.id}
        )
        lines = loan.line_ids.sorted("date")
        for line in lines[:1]:
            self._pay_installment(loan, line, line.payment, line.date)
        self.assertEqual(loan.state, "running")
        self._post_due("2027-12-01")
        for line in lines[1:]:
            self._pay_installment(loan, line, line.payment, line.date)
        self.assertEqual(loan.state, "closed")
        balance, _ = self._balance_of(self.short_term, self.long_term)
        self.assertAlmostEqual(balance, 0.0, 1)
        # toda la deuda se saldó: el equivalente en USD de los intereses quedó guardado
        self.assertTrue(all(l.rate for l in lines))

    # ---------------------------------------------------------------- Caso B
    def test_case_b_usd_with_bs_alternate_entries(self):
        loan, _wiz = self._full_flow(
            10000,
            12,
            12,
            term_unit="months",
            currency=self.usd,
            loan_values={"name": "B", "disbursement_account_id": self.bank_usd.id},
        )
        lines = loan.line_ids.sorted("date")
        # 1) asignación a la tasa del desembolso: apuntes en Bs con amount_currency en USD
        assign = self._moves(loan, "assign")
        self.assertEqual(assign.currency_id, self.usd)
        bank, short = self._amls(assign, self.bank_usd), self._amls(assign, self.short_term)
        self.assertAlmostEqual(bank.debit, 8881183.00, 2)
        self.assertAlmostEqual(bank.amount_currency, 10000.00, 2)
        self.assertAlmostEqual(short.credit, 8881183.00, 2)
        self.assertAlmostEqual(short.amount_currency, -10000.00, 2)
        self.assertFalse(self._amls(assign, self.long_term))
        # 2) intereses de la cuota 1 a la tasa del día (910,3213)
        interest = self._moves(loan, "interest")[0]
        self.assertAlmostEqual(self._amls(interest, self.expense).debit, 18206.43, 2)
        self.assertAlmostEqual(self._amls(interest, self.expense).amount_currency, 20.00, 2)
        self.assertAlmostEqual(self._amls(interest, self.short_term).credit, 18206.43, 2)
        # diferencial de la cuota 1: 10.000 USD × (910,3213 − 888,1183) = 222.030,00 de pérdida
        exchange = self._moves(loan, "exchange")[0]
        self.assertEqual(exchange.state, "posted")
        self.assertAlmostEqual(self._amls(exchange, self.loss).debit, 222030.00, 2)
        self.assertAlmostEqual(self._amls(exchange, self.short_term).credit, 222030.00, 2)
        self.assertEqual(self._amls(exchange, self.short_term).amount_currency, 0.0)
        self.assertAlmostEqual(loan.exchange_difference_total, 222030.00, 2)
        # 3) pago de la cuota 1: 888,49 USD × 910,3213 = 808.811,38 Bs
        payment = self._pay_installment(loan, lines[0], 888.49, date(2026, 11, 30))
        self.assertAlmostEqual(self._amls(payment, self.short_term).debit, 808811.38, delta=0.02)
        # control: 8.881.183,00 + 222.030,00 + 18.206,43 − 808.811,38 = 8.312.608,05 Bs
        # = 9.131,51 USD × 910,3213
        balance, usd = self._balance_of(self.short_term)
        self.assertAlmostEqual(balance, -8312608.05, delta=0.02)
        self.assertAlmostEqual(-usd, 9131.51, 2)
        self.assertAlmostEqual(-balance, 9131.51 * 910.3213, 1)
        # cuota 2 el 31/12 con su tasa (933,0793): 9.131,51 USD × 22,758 = 207.814,90
        self._post_due("2026-12-31")
        exchange2 = self._moves(loan, "exchange")[1]
        self.assertEqual(exchange2.state, "posted")
        self.assertAlmostEqual(self._amls(exchange2, self.loss).debit, 207814.90, 1)
        self.assertAlmostEqual(lines[1].rate, 933.0793, 3)
        self.assertAlmostEqual(exchange2.loan_previous_rate, 910.3213, 3)

    def test_case_b_long_term_split_and_reclassification(self):
        """24 meses: el corto plazo es el principal de las próximas 12 cuotas, el resto largo
        plazo, y cada cuota pasa a corto plazo el principal de la cuota que entra en la ventana."""
        loan, _wiz = self._full_flow(
            10000,
            12,
            24,
            term_unit="months",
            currency=self.usd,
            loan_values={"name": "B24", "disbursement_account_id": self.bank_usd.id},
        )
        lines = loan.line_ids.sorted("date")
        assign = self._moves(loan, "assign")
        short_usd = sum(lines[:12].mapped("principal"))
        self.assertAlmostEqual(-self._amls(assign, self.short_term).amount_currency, short_usd, 2)
        self.assertAlmostEqual(-self._amls(assign, self.long_term).amount_currency, 10000 - short_usd, 2)
        reclass = self._moves(loan, "reclass")
        self.assertEqual(len(reclass), 12)  # cuotas 1..12 reclasifican la 13..24
        first = reclass[0]
        self.assertAlmostEqual(self._amls(first, self.long_term).amount_currency, lines[12].principal, 2)
        self.assertAlmostEqual(self._amls(first, self.long_term).debit, lines[12].principal * 910.3213, 1)
        # la deuda se reparte en corto/largo según el saldo de cada uno
        exchange = self._moves(loan, "exchange")[0]
        total_fx = self._amls(exchange, self.loss).debit
        self.assertAlmostEqual(total_fx, 10000 * (910.3213 - 888.1183), 2)
        self.assertAlmostEqual(self._amls(exchange, self.short_term).credit, total_fx * short_usd / 10000, 1)
        self.assertAlmostEqual(
            self._amls(exchange, self.short_term).credit + self._amls(exchange, self.long_term).credit, total_fx, 2
        )
        # tras pagar la cuota 1 y reclasificar: corto plazo = principal de las cuotas 2..13
        self._pay_installment(loan, lines[0], lines[0].payment, date(2026, 11, 30))
        _bal, short = self._balance_of(self.short_term)
        _bal, long_ = self._balance_of(self.long_term)
        self.assertAlmostEqual(-short, sum(lines[1:13].mapped("principal")), 2)
        self.assertAlmostEqual(-long_, sum(lines[13:].mapped("principal")), 2)

    # ---------------------------------------------------------------- Caso C
    def test_case_c_bs_with_eur_alternate_entries(self):
        loan, _wiz = self._full_flow(
            100000,
            1,
            1,
            alternate=self.eur,
            loan_values={"name": "C", "disbursement_account_id": self.bank_bs.id},
        )
        lines = loan.line_ids.sorted("date")
        eur_rate = round(989.7190 * 1.025, 4)
        interest = self._moves(loan, "interest")[0]
        self.assertEqual(interest.foreign_currency_id, self.eur)
        expense = self._amls(interest, self.expense)
        self.assertAlmostEqual(expense.debit, 16.67, 2)  # el asiento sigue en Bs
        self.assertAlmostEqual(expense.foreign_debit, round(16.67 / eur_rate, 2), 2)
        self.assertEqual(expense.foreign_currency_id, self.eur)
        self.assertFalse(self._moves(loan, "exchange"))
        self._post_due("2026-12-31")
        self.assertAlmostEqual(lines[1].rate, round(989.7190 * 1.025**2, 4), 3)

    # ------------------------------------------------- Todas las combinaciones
    def test_every_case_term_payment_method_runs_the_whole_flow(self):
        """Casos A, B y C, con plazo en años y en meses, los dos tipos de pago y los métodos
        30E/360 y A/365F: del asistente a la última cuota pagada, con el saldo en ambas monedas
        en cero y el préstamo cerrado."""
        cases = {
            "A": dict(amount=100000, rate=1, currency=None, alternate=None),
            "B": dict(amount=10000, rate=12, currency=self.usd, alternate=None),
            "C": dict(amount=100000, rate=1, currency=None, alternate=self.eur),
        }
        for case, params in cases.items():
            for term_unit, term in (("years", 1), ("months", 12)):
                for payment in ("end_of_month", "at_anniversary"):
                    for method in ("30E/360", "A/365F"):
                        label = f"{case}-{term_unit}-{payment}-{method}"
                        with self.subTest(label), self.env.cr.savepoint():
                            loan, _wiz = self._full_flow(
                                params["amount"],
                                params["rate"],
                                term,
                                term_unit=term_unit,
                                currency=params["currency"],
                                alternate=params["alternate"],
                                payment=payment,
                                method=method,
                                loan_values={"name": label, "disbursement_account_id": self.bank_usd.id},
                            )
                            self._run_until_closed(loan)

    def _run_until_closed(self, loan):
        lines = loan.line_ids.sorted("date")
        self.assertEqual(len(lines), 12)
        self.assertEqual(loan.state, "running")
        paid = set()
        for line in lines:
            if line.date <= date.fromisoformat(TODAY):
                self._pay_installment(loan, line, line.payment, line.date)
                paid.add(line.id)
        self._post_due("2028-01-01")
        for line in lines.filtered(lambda l: l.id not in paid):
            self._pay_installment(loan, line, line.payment, line.date)
        self.assertEqual(loan.state, "closed")
        self.assertTrue(all(m.state == "posted" for m in loan.line_ids.generated_move_ids))
        balance, foreign = self._balance_of(self.short_term, self.long_term)
        self.assertAlmostEqual(balance, 0.0, delta=0.5)
        if loan.is_foreign_loan:
            self.assertAlmostEqual(foreign, 0.0, delta=0.05)
        for line in lines:
            self.assertTrue(line.rate)

    # ------------------------------------------- Pago desde el extracto bancario
    def test_installment_paid_from_a_bank_statement_line(self):
        """La cuota se paga desde el diario de banco en USD: la línea del extracto se concilia
        contra la cuenta del préstamo con el widget real de account_accountant."""
        loan, _wiz = self._full_flow(
            10000,
            12,
            12,
            term_unit="months",
            currency=self.usd,
            loan_values={"name": "extracto", "disbursement_account_id": self.bank_usd.id},
        )
        lines = loan.line_ids.sorted("date")
        suspense_account = self.env["account.account"].create(
            {"code": "1.1.99.001", "name": "Pagos pendientes", "account_type": "asset_current"}
        )
        bank = self.env["account.journal"].create(
            {
                "name": "Banco USD",
                "code": "BUSD",
                "type": "bank",
                "currency_id": self.usd.id,
                "company_id": self.company.id,
                "default_account_id": self.bank_usd.id,
                "suspense_account_id": suspense_account.id,
            }
        )
        st_line = self.env["account.bank.statement.line"].create(
            {
                "journal_id": bank.id,
                "amount": -lines[0].payment,
                "date": date(2026, 11, 30),
                "payment_ref": "Cuota 1 préstamo",
            }
        )
        suspense = st_line.line_ids.filtered(lambda l: l.account_id == bank.suspense_account_id)
        st_line.set_account_bank_statement_line(suspense.id, self.short_term.id)
        self.assertEqual(st_line.move_id.state, "posted")
        # el mismo control que con el pago manual: la deuda pendiente en USD y en Bs
        balance, usd = self._balance_of(self.short_term)
        self.assertAlmostEqual(-usd, 9131.51, 2)
        self.assertAlmostEqual(-balance, 9131.51 * 910.3213, delta=0.05)
