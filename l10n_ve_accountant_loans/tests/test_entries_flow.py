from datetime import date

from odoo.tests import freeze_time, tagged

from .common import TODAY, LoanCommon, statement_field_mismatch


@tagged("post_install", "-at_install", "l10n_ve_accountant_loans")
class TestEntriesFlow(LoanCommon):
    """Loan entries, from confirmation to the last installment: allocation, interest,
    reclassification, automatic posting with the real rate and payment from the bank."""

    def _amls(self, move, account):
        return move.line_ids.filtered(lambda l: l.account_id == account)

    # ---------------------------------------------------------------- Case A
    def test_case_a_bs_with_usd_alternate_entries(self):
        loan, _wiz = self._full_flow(
            100000, 1, 1, loan_values={"name": "A", "disbursement_account_id": self.bank_bs.id}
        )
        self.assertEqual(loan.state, "running")
        lines = loan.line_ids.sorted("date")
        # allocation: Dr Bs bank / Cr ST, on the disbursement date (already posted)
        assign = self._moves(loan, "assign")
        self.assertEqual(len(assign), 1)
        self.assertEqual(assign.state, "posted")
        self.assertEqual(assign.date, date(2026, 11, 24))
        self.assertAlmostEqual(self._amls(assign, self.bank_bs).debit, 100000.00, 2)
        self.assertAlmostEqual(self._amls(assign, self.short_term).credit, 100000.00, 2)
        self.assertFalse(self._amls(assign, self.long_term))  # 12 installments: everything is short term
        # Bs: no reclassification (only 12 installments)
        self.assertFalse(self._moves(loan, "reclass"))
        # interest of installment 1: posted, in Bs, with the USD equivalent as reference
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
        # the other installments wait for their date, with automatic posting
        self.assertTrue(all(m.state == "draft" and m.auto_post == "at_date" for m in interest[1:]))
        # payment of installment 1 from the bank: 8,378.54 Bs; the loan balance is what is pending
        self._pay_installment(loan, lines[0], 8378.54, date(2026, 11, 30))
        balance, _ = self._balance_of(self.short_term)
        self.assertAlmostEqual(balance, -(100000 + 16.67 - 8378.54), 2)
        self.assertAlmostEqual(-balance, lines[0].outstanding_balance, 2)
        # when the date of installment 2 arrives the cron posts it with the BCV rate of the day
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
        # without a payment journal it does not close on its own: reconcile and close manually
        self.assertEqual(loan.state, "running")
        self._settle_and_close(loan, "2027-12-01")
        self.assertEqual(loan.state, "closed")
        balance, _ = self._balance_of(self.short_term, self.long_term)
        self.assertAlmostEqual(balance, 0.0, 1)
        # the whole debt was settled: the USD equivalent of the interest was kept
        self.assertTrue(all(l.rate for l in lines))

    # ---------------------------------------------------------------- Case B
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
        # 1) allocation at the disbursement rate: items in Bs with amount_currency in USD
        assign = self._moves(loan, "assign")
        self.assertEqual(assign.currency_id, self.usd)
        bank, short = self._amls(assign, self.bank_usd), self._amls(assign, self.short_term)
        self.assertAlmostEqual(bank.debit, 8881183.00, 2)
        self.assertAlmostEqual(bank.amount_currency, 10000.00, 2)
        self.assertAlmostEqual(short.credit, 8881183.00, 2)
        self.assertAlmostEqual(short.amount_currency, -10000.00, 2)
        self.assertFalse(self._amls(assign, self.long_term))
        # 2) interest of installment 1 at the rate of the day (910.3213)
        interest = self._moves(loan, "interest")[0]
        self.assertAlmostEqual(self._amls(interest, self.expense).debit, 18206.43, 2)
        self.assertAlmostEqual(self._amls(interest, self.expense).amount_currency, 20.00, 2)
        self.assertAlmostEqual(self._amls(interest, self.short_term).credit, 18206.43, 2)
        # 3) payment of installment 1: 888.49 USD × 910.3213 = 808,811.38 Bs
        payment = self._pay_installment(loan, lines[0], 888.49, date(2026, 11, 30))
        self.assertAlmostEqual(self._amls(payment, self.short_term).debit, 808811.38, delta=0.02)
        # check: 8,881,183.00 + 18,206.43 − 808,811.38 = 8,090,578.05 Bs; in USD the debt is
        # 9,131.51. The difference with 9,131.51 × 910.3213 (the exchange difference) is NOT booked
        # by this module: Odoo's standard foreign currency revaluation does it.
        balance, usd = self._balance_of(self.short_term)
        self.assertAlmostEqual(balance, -8090578.05, delta=0.02)
        self.assertAlmostEqual(-usd, 9131.51, 2)
        # there is no own exchange difference entry and installment 2 uses the BCV rate of its day
        self._post_due("2026-12-31")
        self.assertAlmostEqual(lines[1].rate, 933.0793, 3)
        self.assertEqual(set(self.env["account.move"].search([("loan_id", "=", loan.id)]).mapped("loan_entry_type")),
                         {"assign", "interest"})

    def test_case_b_long_term_split_and_reclassification(self):
        """24 months: the short term is the principal of the next 12 installments, the rest is long
        term, and each installment moves to short term the principal of the one entering the window."""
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
        self.assertEqual(len(reclass), 12)  # installments 1..12 reclassify 13..24
        first = reclass[0]
        self.assertAlmostEqual(self._amls(first, self.long_term).amount_currency, lines[12].principal, 2)
        self.assertAlmostEqual(self._amls(first, self.long_term).debit, lines[12].principal * 910.3213, 1)
        # after paying installment 1 and reclassifying: short term = principal of installments 2..13
        self._pay_installment(loan, lines[0], lines[0].payment, date(2026, 11, 30))
        _bal, short = self._balance_of(self.short_term)
        _bal, long_ = self._balance_of(self.long_term)
        self.assertAlmostEqual(-short, sum(lines[1:13].mapped("principal")), 2)
        self.assertAlmostEqual(-long_, sum(lines[13:].mapped("principal")), 2)

    # ---------------------------------------------------------------- Case C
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
        self.assertAlmostEqual(expense.debit, 16.67, 2)  # the entry is still in Bs
        self.assertAlmostEqual(expense.foreign_debit, round(16.67 / eur_rate, 2), 2)
        self.assertEqual(expense.foreign_currency_id, self.eur)
        self._post_due("2026-12-31")
        self.assertAlmostEqual(lines[1].rate, round(989.7190 * 1.025**2, 4), 3)

    # ------------------------------------------------- All combinations
    def test_every_case_term_payment_method_runs_the_whole_flow(self):
        """Cases A, B and C, with duration in years and months, both payment types and the
        30E/360 and A/365F methods: from the wizard to the last installment paid, with the balance
        in both currencies at zero and the loan closed."""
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
                            # the savepoint does not roll back if all goes well: compare against the
                            # starting balance
                            baseline = self._balance_of(self.short_term, self.long_term)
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
                            self._run_until_closed(loan, baseline)

    def _run_until_closed(self, loan, baseline):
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
        self.assertEqual(loan.state, "running")
        self._settle_and_close(loan, "2028-01-01")
        self.assertEqual(loan.state, "closed")
        self.assertTrue(all(m.state == "posted" for m in loan.line_ids.generated_move_ids))
        balance, foreign = self._balance_of(self.short_term, self.long_term)
        balance, foreign = balance - baseline[0], foreign - baseline[1]
        if loan.is_foreign_loan:
            # in foreign currency the debt is settled in USD; the Bs difference is the exchange
            # difference, booked by Odoo's standard revaluation and not by this module
            self.assertAlmostEqual(foreign, 0.0, delta=0.05)
        else:
            self.assertAlmostEqual(balance, 0.0, delta=0.5)
        for line in lines:
            self.assertTrue(line.rate)

    # ------------------------------------------- Payment from the bank statement
    def test_installment_paid_from_a_bank_statement_line(self):
        """The installment is paid from the USD bank journal: the statement line is reconciled
        against the loan account with the real account_accountant widget."""
        if statement_field_mismatch(self.env):
            self.skipTest(
                "Enterprise requiere account.bank.statement.line.sanitized_account_number "
                "y el community no lo define (versiones desalineadas)"
            )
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
        # the same check as with the manual payment: pending debt in USD and in Bs
        balance, usd = self._balance_of(self.short_term)
        self.assertAlmostEqual(-usd, 9131.51, 2)
        self.assertAlmostEqual(-balance, 8090578.05, delta=0.05)  # no own exchange difference
