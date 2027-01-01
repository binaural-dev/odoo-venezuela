"""Cancelling, skipping installments and settling the long term debt."""

from datetime import date

from dateutil.relativedelta import relativedelta

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import Form, freeze_time, tagged

from odoo.addons.l10n_ve_accountant.tests.common_rates import set_rate

from ..hooks import post_init_hook
from .common import LoanCommon, START, TODAY


@tagged("post_install", "-at_install", "l10n_ve_accountant_loans")
class TestReviewFixes(LoanCommon):
    def setUp(self):
        super().setUp()
        self._seed_rates()
        day = date(2028, 1, 1)
        while day <= date(2028, 12, 31):
            set_rate(self.env, self.usd, day.isoformat(), self.company, 1250.0)
            day += relativedelta(days=1)

    def _loan(self, months=12, currency=None, amount=10000, **loan_values):
        currency = self.usd if currency is None else currency
        loan, _wizard = self._full_flow(
            amount, 12, months, term_unit="months", currency=currency, loan_values=loan_values
        )
        return loan

    def _assert_accounts_are_settled(self):
        """Every account is at zero in company, foreign and alternate currency."""
        lines = self.env["account.move.line"].search(
            [("company_id", "=", self.company.id), ("parent_state", "=", "posted")]
        )
        self.assertTrue(lines)
        for account in lines.account_id:
            own = lines.filtered(lambda l: l.account_id == account)
            for field in ("balance", "amount_currency", "foreign_balance"):
                self.assertAlmostEqual(sum(own.mapped(field)), 0.0, places=2, msg=f"{account.code} {field}")

    def test_cancel_leaves_every_account_at_zero_for_a_usd_loan(self):
        loan = self._loan(disbursement_account_id=self.bank_usd)
        with freeze_time(TODAY):
            loan.action_cancel()
        self._assert_accounts_are_settled()

    def test_cancel_leaves_every_account_at_zero_for_a_bs_loan(self):
        loan = self._loan(currency=self.company.currency_id, amount=100000, disbursement_account_id=self.bank_bs)
        with freeze_time(TODAY):
            loan.action_cancel()
        self._assert_accounts_are_settled()

    def test_cancel_after_reclassification_leaves_every_account_at_zero(self):
        loan = self._loan(24, disbursement_account_id=self.bank_usd)
        self._post_due("2027-03-15")
        with freeze_time("2027-03-15 16:00:00"):
            loan.action_cancel()
        self._assert_accounts_are_settled()

    def test_skip_until_an_installment_date_keeps_the_balance_and_closes(self):
        loan = self._loan(
            payment_journal_id=self._bank_journal(self.bank_usd, "SKP"), skip_until_date=date(2026, 11, 30)
        )
        lines = loan.line_ids.sorted("date")
        self.assertEqual(lines[0].date, date(2026, 11, 30))
        self.assertAlmostEqual(loan.outstanding_balance, 10000 - lines[0].principal, places=2)
        # The standard only computes the balance of a running loan: check it before the last one.
        self._post_due("2027-09-30")
        self.assertEqual(loan.state, "running")
        self.assertAlmostEqual(loan.outstanding_balance, lines[-1].principal, places=2)
        self._post_due("2027-12-15")
        self.assertEqual(loan.state, "closed")

    def test_long_term_debt_is_settled_with_its_exchange_difference(self):
        loan = self._loan(24, disbursement_account_id=self.bank_usd)
        self._post_due("2028-12-15")
        self.assertTrue(loan.long_term_account_id.reconcile)
        balance, foreign = self._balance_of(loan.long_term_account_id)
        self.assertAlmostEqual(balance, 0.0, places=2)
        self.assertAlmostEqual(foreign, 0.0, places=2)

    def _cancel_and_reset(self, **loan_values):
        loan = self._loan(**loan_values)
        posted = self._moves(loan, state="posted")
        with freeze_time(TODAY):
            loan.action_cancel()
            reversals = posted.reversal_move_ids
            self.assertEqual(len(reversals), len(posted))
            loan.action_set_to_draft()
            loan.action_reset()
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertFalse(loan.line_ids)
        self.assertEqual(posted.exists(), posted)
        self.assertEqual(reversals.exists(), reversals)
        self._assert_accounts_are_settled()
        return loan

    def test_reset_keeps_the_posted_entries_with_reconciled_lines(self):
        self._cancel_and_reset(disbursement_account_id=self.bank_usd)

    def test_reset_keeps_the_posted_entries_without_reconciled_lines(self):
        self._cancel_and_reset()

    def test_loan_can_be_confirmed_again_after_reset(self):
        loan = self._cancel_and_reset(disbursement_account_id=self.bank_usd)
        with freeze_time(TODAY):
            self._compute_loan(loan, 10000, 12, 12, term_unit="months", currency=self.usd)
            loan.action_confirm()
        self.assertEqual(loan.state, "running")
        self.assertAlmostEqual(loan.outstanding_balance, 10000 - loan.line_ids.sorted("date")[0].principal, places=2)

    def _close(self, loan):
        action = loan.action_close()
        self.env["account.loan.close.wizard"].browse(action["res_id"]).action_save()

    def _pay_and_reconcile(self, loan, bank, day):
        """Bank payment of everything the loan owes, registered by hand and reconciled."""
        lines = self._moves(loan, state="posted").line_ids
        for account in loan.short_term_account_id | loan.long_term_account_id:
            owed = lines.filtered(lambda l: l.account_id == account and not l.reconciled)
            if not owed:
                continue
            residual = -sum(owed.mapped("amount_residual_currency"))
            form = Form(self.env["account.move"].with_context(default_move_type="entry"))
            form.date = day
            move = form.save()
            move.write({
                "line_ids": [
                    Command.create({"account_id": account.id, "currency_id": loan.currency_id.id,
                                    "amount_currency": residual, "balance": residual * 1250.0}),
                    Command.create({"account_id": bank.id, "currency_id": loan.currency_id.id,
                                    "amount_currency": -residual, "balance": -residual * 1250.0}),
                ]
            })
            move.action_post()
            (owed | move.line_ids.filtered(lambda l: l.account_id == account)).reconcile()

    def test_posting_keeps_the_analytic_distribution_of_the_draft(self):
        loan = self._loan(disbursement_account_id=self.bank_usd)
        plan = self.env["account.analytic.plan"].create({"name": "Loans"})
        analytic = self.env["account.analytic.account"].create({"name": "Branch", "plan_id": plan.id})
        draft = self._moves(loan, "interest", "draft")[0]
        line = draft.line_ids.filtered(lambda l: l.account_id == self.expense)
        line.analytic_distribution = {str(analytic.id): 100}
        self._post_due(draft.date.isoformat())
        self.assertEqual(draft.state, "posted")
        posted = draft.line_ids.filtered(lambda l: l.account_id == self.expense)
        self.assertEqual(posted.analytic_distribution, {str(analytic.id): 100})

    def test_without_payment_journal_the_loan_stays_running_until_the_debt_is_paid(self):
        loan = self._loan(disbursement_account_id=self.bank_usd)
        self._post_due("2027-12-15")
        self.assertEqual(loan.state, "running")
        owed = 10000 + sum(loan.line_ids.mapped("interest"))
        self.assertAlmostEqual(loan.pending_debt, owed, places=2)
        with freeze_time("2027-12-15 16:00:00"):
            with self.assertRaisesRegex(UserError, "still owes"):
                self._close(loan)
            self._pay_and_reconcile(loan, self.bank_usd, date(2027, 12, 15))
            self.assertAlmostEqual(loan.pending_debt, 0.0, places=2)
            self._close(loan)
        self.assertEqual(loan.state, "closed")

    def test_without_payment_journal_an_early_payoff_covers_both_terms(self):
        loan = self._loan(24, disbursement_account_id=self.bank_usd)
        with freeze_time(TODAY):
            # principal plus the interest of the first days, already posted today
            self.assertAlmostEqual(loan.pending_debt, 10020.0, places=2)
            with self.assertRaisesRegex(UserError, "still owes"):
                self._close(loan)
            self._pay_and_reconcile(loan, self.bank_usd, date.fromisoformat(TODAY[:10]))
            self.assertAlmostEqual(loan.pending_debt, 0.0, places=2)
            self._close(loan)
        self.assertEqual(loan.state, "closed")

    def test_without_payment_journal_the_allocation_entry_is_required(self):
        self.default_disbursement = False
        for values in ({}, {"disbursement_account_id": self.bank_usd, "skip_until_date": date(2026, 11, 30)}):
            with self.assertRaisesRegex(UserError, "Set a Payment journal"):
                self._loan(**values)

    def test_a_loan_of_a_branch_keeps_its_entries_in_the_branch(self):
        branch = self.env["res.company"].create(
            {"name": "Loans VE branch", "parent_id": self.company.id, "currency_id": self.company.currency_id.id,
             "foreign_currency_id": self.usd.id}
        )
        self.env.user.company_ids |= branch
        self.env = self.env(context=dict(self.env.context, allowed_company_ids=[branch.id, self.company.id]))
        loan = self._loan(disbursement_account_id=self.bank_usd)
        self.assertEqual(loan.company_id, branch)
        self.assertEqual(loan.line_ids.generated_move_ids.company_id, branch)
        self._post_due("2027-12-15")
        self.assertEqual(loan.state, "running")
        self.assertAlmostEqual(loan.pending_debt, 10000 + sum(loan.line_ids.mapped("interest")), places=2)
        with freeze_time("2027-12-15 16:00:00"):
            with self.assertRaisesRegex(UserError, "still owes"):
                self._close(loan)

    def _standard_loan(self):
        """A Bs loan without alternate currency: it follows the standard flow."""
        with freeze_time(TODAY):
            loan = self._new_loan()
            loan.alternate_currency_id = False
            wizard = self.env["account.loan.compute.wizard"].browse(loan.action_open_compute_wizard()["res_id"])
            with Form(wizard) as form:
                form.loan_amount = 12000
                form.interest_rate = 12
                form.loan_term = 12
                form.term_unit = "months"
                form.start_date = START
                form.payment_end_of_month = "end_of_month"
            wizard.action_save()
            self.assertFalse(loan.alternate_currency_id)
            loan.action_confirm()
        return loan

    def test_reset_keeps_the_posted_entries_of_a_loan_without_alternate_currency(self):
        loan = self._standard_loan()
        posted = loan.line_ids.generated_move_ids.filtered(lambda m: m.state == "posted")
        self.assertTrue(posted)
        with freeze_time(TODAY):
            loan.action_cancel()
            loan.action_set_to_draft()
            loan.action_reset()
        self.assertEqual(posted.exists(), posted)
        self._assert_accounts_are_settled()

    def test_install_leaves_existing_loans_in_the_standard_flow(self):
        loan = self._standard_loan()
        # What the compute of the new column does to the loans that were already there.
        self.env.cr.execute(
            "UPDATE account_loan SET alternate_currency_id = %s WHERE id = %s", (self.usd.id, loan.id)
        )
        loan.invalidate_recordset()
        post_init_hook(self.env)
        self.assertFalse(loan.alternate_currency_id)
        self.assertFalse(loan.rate_currency_id)
        self.assertEqual(loan.state, "running")

    def test_currencies_cannot_change_once_the_plan_is_computed(self):
        with freeze_time(TODAY):
            loan = self._new_loan()
            self._compute_loan(loan, 10000, 12, 12, term_unit="months", currency=self.eur)
            with self.assertRaisesRegex(UserError, "Reset the loan"):
                loan.loan_currency_id = self.usd
            with self.assertRaisesRegex(UserError, "Reset the loan"):
                loan.write({"loan_currency_id": self.company.currency_id.id})
            loan.action_reset()
            loan.loan_currency_id = self.usd

    def test_a_payment_does_not_settle_the_interest_of_another_installment(self):
        loan = self._loan(
            payment_journal_id=self._bank_journal(self.bank_usd, "OWN"), skip_until_date=date(2026, 11, 30)
        )
        self._post_due("2027-02-15")
        interests = self._moves(loan, "interest", "posted")
        self.assertEqual(len(interests), 2)
        for interest in interests:
            line = interest.line_ids.filtered(lambda l: l.account_id == loan.short_term_account_id)
            self.assertTrue(line.reconciled, interest.date)
            self.assertEqual(
                line.matched_debit_ids.debit_move_id.move_id.generating_loan_line_id,
                interest.generating_loan_line_id,
                interest.date,
            )
