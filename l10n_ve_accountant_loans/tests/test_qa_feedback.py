"""QA remarks (Andreina, 04/12/2026) on cases A to E: each one is reproduced by filling in
forms with Form. With a fixed disbursement rate of 700.2249 and the BCV rates of the day
loaded, the entries use the exact rate of their day, generate no own exchange difference (the
standard Odoo revaluation does it) and inflate nothing in alternate currency."""

from datetime import date

from lxml import etree

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools.misc import format_date
from odoo.tests import Form, freeze_time, tagged

from odoo.addons.l10n_ve_accountant.tests.common_rates import set_rate

from .common import TODAY, LoanCommon

FIXED_RATE = 700.2249


@tagged("post_install", "-at_install", "l10n_ve_accountant_loans")
class TestQaFeedback(LoanCommon):
    def _run_case(self, label, amount, currency, alternate, mode):
        foreign = currency != self.vef
        bank = self.bank_usd if foreign else self.bank_bs
        loan, _wizard = self._full_flow(
            amount,
            12,
            12,
            term_unit="months",
            currency=currency,
            alternate=alternate,
            mode=mode,
            disbursement_rate=FIXED_RATE,
            loan_values={"name": label, "disbursement_account_id": bank},
        )
        # the next two month ends are posted by the automatic posting
        self._post_due("2026-12-31")
        self._post_due("2027-01-31")
        return loan, bank, foreign

    def _check_case(self, loan, bank, foreign):
        lines = loan.line_ids.sorted("date")
        # plan: with a fixed rate future installments carry the disbursement rate
        if loan.installment_rate_mode == "fixed":
            self.assertEqual(lines[5].rate, FIXED_RATE)
        # correct allocation entry
        assign = self._moves(loan, "assign")
        self.assertEqual(len(assign), 1)
        bank_line = assign.line_ids.filtered(lambda l: l.account_id == bank)
        if foreign:
            self.assertAlmostEqual(bank_line.debit, round(loan.amount_borrowed * FIXED_RATE, 2), 2)
            self.assertAlmostEqual(bank_line.amount_currency, loan.amount_borrowed, 2)
        else:
            self.assertAlmostEqual(bank_line.debit, loan.amount_borrowed, 2)
        # interest: each one with the exact BCV rate of its day (not the previous month's)
        interests = self._moves(loan, "interest", "posted")
        self.assertEqual(len(interests), 3)
        rates = []
        for move, line in zip(interests, lines):
            rate = loan._get_table_rate(move.date, exact=True)
            rates.append(rate)
            self.assertAlmostEqual(move.loan_installment_rate, rate, 4)
            self.assertAlmostEqual(line.rate, rate, 4)  # the projected one was replaced by the real one
            expense = move.line_ids.filtered(lambda l: l.account_id == self.expense)
            if foreign:
                self.assertAlmostEqual(expense.debit, round(line.interest * rate, 2), 2)
                self.assertAlmostEqual(expense.amount_currency, line.interest, 2)
            else:
                self.assertAlmostEqual(expense.debit, line.interest, 2)
                self.assertAlmostEqual(expense.foreign_debit_adjustment, round(line.interest / rate, 2), 2)
        self.assertEqual(len(set(rates)), 3, "cada cuota usa la tasa de su propio día")
        # no own exchange difference nor loss/gain accounts: only the loan ones
        self.assertFalse(self._moves(loan, "exchange"))
        used = loan.line_ids.generated_move_ids.line_ids.account_id
        self.assertLessEqual(used, bank | self.short_term | self.long_term | self.expense)
        # alternate currency not inflated: the alternate expense is the interest and nothing else
        if foreign:
            posted_interest = sum(lines[:3].mapped("interest"))
            expense_lines = interests.line_ids.filtered(lambda l: l.account_id == self.expense)
            self.assertAlmostEqual(sum(expense_lines.mapped("foreign_debit_adjustment")), posted_interest, 2)
            debt = loan.line_ids.generated_move_ids.line_ids.filtered(
                lambda l: l.account_id in (self.short_term | self.long_term) and l.move_id.state == "posted"
            )
            # foreign currency debt = amount disbursed + accrued interest, no exchange loss
            self.assertAlmostEqual(-sum(debt.mapped("amount_currency")), loan.amount_borrowed + posted_interest, 2)

    # ---------------------------------------------------------------- cases A to E
    def test_case_a_bs_to_usd_fixed_rate(self):
        loan, bank, foreign = self._run_case("QA-A", 1000000, self.vef, self.usd, "fixed")
        self._check_case(loan, bank, foreign)

    def test_case_b_usd_to_bs_fixed_rate(self):
        loan, bank, foreign = self._run_case("QA-B", 10000, self.usd, self.vef, "fixed")
        self._check_case(loan, bank, foreign)

    def test_case_c_bs_to_eur_fixed_rate(self):
        loan, bank, foreign = self._run_case("QA-C", 1000000, self.vef, self.eur, "fixed")
        self._check_case(loan, bank, foreign)

    def test_case_d_eur_to_bs_fixed_rate(self):
        loan, bank, foreign = self._run_case("QA-D", 10000, self.eur, self.vef, "fixed")
        self._check_case(loan, bank, foreign)

    def test_case_e_usd_to_bs_bcv_of_the_day(self):
        loan, bank, foreign = self._run_case("QA-E", 10000, self.usd, self.vef, "bcv")
        self._check_case(loan, bank, foreign)

    # --------------------------------------------- missing rates (remark 3)
    def test_two_due_installments_without_rate_block_the_confirmation_listing_both(self):
        """It used to be booked with the previous month's rate (1st and 2nd interest with the same)."""
        day = "2027-01-05"
        with freeze_time(day):
            loan = self._new_loan(name="dos cuotas sin tasa")
            self._compute_loan(loan, 10000, 12, 12, term_unit="months", currency=self.usd)
            rates = self.env["res.currency.rate"].search(
                [
                    ("currency_id", "=", self.usd.id),
                    ("company_id", "=", self.company.id),
                    ("name", "in", ("2026-11-30", "2026-12-31")),
                ]
            )
            self.assertEqual(len(rates), 2)
            rates.unlink()
            with self.assertRaises(UserError) as error:
                loan.action_confirm()
            message = str(error.exception)
            self.assertIn(format_date(self.env, date(2026, 11, 30)), message)
            self.assertIn(format_date(self.env, date(2026, 12, 31)), message)
            self.assertEqual(loan.state, "draft")
            self.assertFalse(loan.line_ids.generated_move_ids)
            for rate_day in ("2026-11-30", "2026-12-31"):
                set_rate(self.env, self.usd, rate_day, self.company, self.usd_rate(date.fromisoformat(rate_day)))
            loan.action_confirm()
        self.assertEqual(len(self._moves(loan, "interest", "posted")), 2)

    # -------------------------- wizard: full plan and visible plan (visual improvements)
    def test_wizard_dialog_is_extra_large_and_the_preview_lists_every_installment(self):
        loan = self._new_loan(name="visual")
        action = loan.action_open_compute_wizard()
        self.assertEqual(action["context"]["dialog_size"], "extra-large")
        wizard = self.env["account.loan.compute.wizard"].browse(action["res_id"])
        for months in (12, 24):
            with freeze_time(TODAY), Form(wizard) as form:
                form.loan_currency_id = self.usd
                form.loan_amount = 10000
                form.interest_rate = 12
                form.loan_term = months
                form.term_unit = "months"
            self.assertEqual(len(wizard._get_plan_rows()), months)
            self.assertNotIn("...", wizard.preview)

    # ------------------------------- installment payments (remark 2 and cases 19 and 21)
    def test_payment_entries_for_every_installment_and_assignment_in_the_bank_journal(self):
        for label, amount, currency, alternate, bank in (
            ("PAGO-A", 1000000, self.vef, self.usd, self.bank_bs),
            ("PAGO-B", 10000, self.usd, self.vef, self.bank_usd),
            ("PAGO-C", 1000000, self.vef, self.eur, self.bank_bs),
            ("PAGO-D", 10000, self.eur, self.vef, self.bank_usd),
        ):
            with self.subTest(label), self.env.cr.savepoint():
                journal = self._bank_journal(bank, "PG" + label[-1])
                loan, _wizard = self._full_flow(
                    amount,
                    12,
                    12,
                    term_unit="months",
                    currency=currency,
                    alternate=alternate,
                    mode="fixed",
                    disbursement_rate=FIXED_RATE,
                    loan_values={"name": label, "payment_journal_id": journal},
                )
                self._post_due("2026-12-31")
                self._post_due("2027-01-31")
                foreign = currency != self.vef
                lines = loan.line_ids.sorted("date")
                # allocation and payments go to the bank journal; interest, to the loan journal
                assign = self._moves(loan, "assign")
                payments = self._moves(loan, "payment", "posted")
                self.assertEqual(assign.journal_id, journal)
                self.assertEqual(payments.journal_id, journal)
                self.assertEqual(self._moves(loan, "interest").journal_id, self.journal)
                self.assertEqual(len(payments), 3)
                for move, line in zip(payments, lines):
                    rate = loan._get_table_rate(move.date, exact=True)
                    self.assertAlmostEqual(line.rate, rate, 4)
                    due = move.line_ids.filtered(lambda l: l.account_id == loan.short_term_account_id)
                    # the payment goes to the outstanding payments account; the statement reconciles it later
                    paid = move.line_ids.filtered(lambda l: l.account_id == self.pending_payments)
                    self.assertTrue(paid, "el pago debe acreditar la cuenta de pagos pendientes")
                    if foreign:
                        self.assertAlmostEqual(due.debit, round(line.payment * rate, 2), 2)
                        self.assertAlmostEqual(due.amount_currency, line.payment, 2)
                        self.assertAlmostEqual(paid.amount_currency, -line.payment, 2)
                    else:
                        self.assertAlmostEqual(due.debit, line.payment, 2)
                        self.assertAlmostEqual(paid.credit, line.payment, 2)
                        self.assertAlmostEqual(due.foreign_debit_adjustment, round(line.payment / rate, 2), 2)
                    self.assertEqual(due.debit, paid.credit)
                    self.assertTrue(line.is_payment_move_posted)
                # the pending balance goes down by the principal paid, not before
                self.assertFalse(lines[3].is_payment_move_posted)
                paid_principal = sum(lines[:3].mapped("principal"))
                self.assertAlmostEqual(loan.outstanding_balance, loan.amount_borrowed - paid_principal, 2)
                # debt on the short term account = pending principal (interest already paid)
                debt = self.env["account.move.line"].search(
                    [("account_id", "=", loan.short_term_account_id.id), ("parent_state", "=", "posted"),
                     ("move_id", "in", loan.line_ids.generated_move_ids.ids)]
                )
                if foreign:
                    self.assertAlmostEqual(-sum(debt.mapped("amount_currency")), loan.outstanding_balance, 2)

    def test_payment_entries_are_not_created_without_a_payment_journal(self):
        loan, _wizard = self._full_flow(
            10000, 12, 12, term_unit="months", currency=self.usd,
            loan_values={"name": "sin diario", "disbursement_account_id": self.bank_usd},
        )
        self.assertFalse(self._moves(loan, "payment"))

    def test_zero_interest_loan_with_payment_journal_pays_each_installment(self):
        journal = self._bank_journal(self.bank_bs, "PG0")
        loan, _wizard = self._full_flow(
            12000, 0, 12, term_unit="months", loan_values={"name": "cero", "payment_journal_id": journal}
        )
        self.assertFalse(self._moves(loan, "interest"))
        payments = self._moves(loan, "payment", "posted")
        self.assertEqual(len(payments), 1)
        self.assertAlmostEqual(payments.line_ids.filtered(lambda l: l.account_id == self.short_term).debit, 1000.0, 2)

    # ---------- exchange difference: generated by Odoo (standard reconciliation), not the module
    def test_standard_exchange_difference_appears_when_reconciling_a_payment_at_another_rate(self):
        """The USD loan leaves the debt in foreign currency (amount_currency) on the short term
        account; when reconciling a payment made at another rate, Odoo creates the standard exchange
        difference entry. The module generates no exchange difference of its own."""
        self.short_term.reconcile = True
        loan, _wizard = self._full_flow(
            10000, 12, 12, term_unit="months", currency=self.usd, loan_values={"name": "dif nativo"}
        )
        interest = self._moves(loan, "interest", "posted")[0]
        due = interest.line_ids.filtered(lambda l: l.account_id == self.short_term)
        usd_interest = due.amount_currency  # negative: credit in USD
        pay_rate = 950.0
        with freeze_time(TODAY):
            set_rate(self.env, self.usd, TODAY, self.company, pay_rate)
            move = self._pay_installment(loan, loan.line_ids.sorted("date")[0], -usd_interest, date.fromisoformat(TODAY), rate=pay_rate)
        payment = move.line_ids.filtered(lambda l: l.account_id == self.short_term)
        before = self.env["account.move"].search_count([("company_id", "=", self.company.id)])
        (due | payment).reconcile()
        exchange = self.env["account.move"].search([("journal_id", "=", self.company.currency_exchange_journal_id.id)])
        self.assertTrue(exchange, "Odoo debe crear el asiento de diferencia de cambio")
        # what is owed at the installment rate vs the payment rate: USD × (950 − installment rate)
        interest_rate = interest.loan_installment_rate
        expected = abs(round(-usd_interest * (pay_rate - interest_rate), 2))
        self.assertAlmostEqual(sum(exchange.line_ids.mapped("debit")), expected, 1)
        self.assertEqual(self.env["account.move"].search_count([("company_id", "=", self.company.id)]), before + 1)
        self.assertFalse(self._moves(loan, "exchange"))

    def test_publishing_an_installment_reconciles_its_payment_against_the_debt(self):
        """Posting the installment amortizes the debt: the payment is reconciled with the
        installment interest and with the allocation, and Odoo creates the realized difference. Then
        the bank statement reconciles against the outstanding payments account."""
        journal = self._bank_journal(self.bank_usd, "PGR")
        loan, _wizard = self._full_flow(
            10000, 12, 12, term_unit="months", currency=self.usd, mode="bcv",
            loan_values={"name": "amortiza", "payment_journal_id": journal},
        )
        self.assertTrue(self.short_term.reconcile)
        payment = self._moves(loan, "payment", "posted")[0]
        pay_line = payment.line_ids.filtered(lambda l: l.account_id == self.short_term)
        self.assertTrue(pay_line.reconciled, "el pago debe quedar conciliado contra la deuda")
        interest = self._moves(loan, "interest", "posted")[0].line_ids.filtered(lambda l: l.account_id == self.short_term)
        self.assertTrue(interest.reconciled, "el interés de la cuota se paga primero")
        assign = self._moves(loan, "assign")[0].line_ids.filtered(lambda l: l.account_id == self.short_term)
        # the allocation stays partially open for the principal not yet paid
        self.assertFalse(assign.reconciled)
        self.assertAlmostEqual(-assign.amount_residual_currency, loan.amount_borrowed - loan.line_ids.sorted("date")[0].principal, 2)
        # realized difference: principal paid × (payment rate − allocation rate)
        exchange = self.env["account.move"].search([("journal_id", "=", self.company.currency_exchange_journal_id.id)])
        line = loan.line_ids.sorted("date")[0]
        expected = round(line.principal * (line.rate - loan.disbursement_rate), 2)
        self.assertAlmostEqual(sum(exchange.line_ids.mapped("debit")), abs(expected), 1)
        self.assertFalse(self._moves(loan, "exchange"))
        # the payment stays on the outstanding payments account waiting for the statement
        pending = payment.line_ids.filtered(lambda l: l.account_id == self.pending_payments)
        self.assertFalse(pending.reconciled)

    def _loan_form(self):
        form = Form(self.env["account.loan"])
        form.name = "cuenta"
        form.journal_id = self.journal
        form.long_term_account_id = self.long_term
        form.short_term_account_id = self.short_term
        form.expense_account_id = self.expense
        return form

    def test_disbursement_account_follows_the_payment_journal(self):
        """UX-06: with a payment journal, the disbursement account is the bank account of that
        journal and cannot be changed; without a journal it remains free."""
        usd_journal = self._bank_journal(self.bank_usd, "UXA")
        bs_journal = self._bank_journal(self.bank_bs, "UXB")
        form = self._loan_form()
        form.disbursement_account_id = self.bank_bs  # without a journal it is chosen freely
        form.payment_journal_id = usd_journal
        self.assertEqual(form.disbursement_account_id, self.bank_usd)
        with self.assertRaises(AssertionError):
            form.disbursement_account_id = self.bank_bs  # read-only with a payment journal
        form.payment_journal_id = bs_journal
        self.assertEqual(form.disbursement_account_id, self.bank_bs)
        loan = form.save()
        self.assertEqual(loan.disbursement_account_id, self.bank_bs)
        self.assertEqual(loan.payment_journal_account_id, self.bank_bs)

    def _unrated_eur_wizard(self):
        """Loan of 24/11 with EUR alternate currency and no EUR rate on 30/11 (first installment)."""
        self.env["res.currency.rate"].search([("currency_id", "=", self.eur.id), ("name", "=", "2026-11-30")]).unlink()
        loan = self._new_loan(name="sin tasa")
        action = loan.action_open_compute_wizard()
        wizard = self.env["account.loan.compute.wizard"].browse(action["res_id"])
        with Form(wizard) as form:
            form.loan_currency_id = self.vef
            form.alternate_currency_id = self.eur
            form.loan_amount = 100000
            form.interest_rate = 1
            form.loan_term = 12
            form.term_unit = "months"
            form.start_date = date(2026, 11, 24)
            form.installment_rate_mode = "fixed"
            form.disbursement_rate = 989.719
        return wizard

    def test_preview_warns_about_missing_rates_before_applying(self):
        """UX-15: the preview shows the same warning with which Apply rejects the plan."""
        with freeze_time(TODAY):
            wizard = self._unrated_eur_wizard()
            missing = wizard._get_missing_rate_dates(wizard._get_plan_rows())
            self.assertEqual(missing, [date(2026, 11, 30)])
            message = wizard._get_missing_rates_message(missing)
            self.assertIn("30", message)
            self.assertTrue(wizard.preview.startswith("(!) " + message))
            with self.assertRaises(ValidationError) as caught:
                wizard.action_save()
            self.assertEqual(str(caught.exception), message)
            # with the rate loaded there is no warning anymore
            set_rate(self.env, self.eur, "2026-11-30", self.company, 1000.0)
            wizard.invalidate_recordset()
            self.assertNotIn("(!)", wizard.preview)

    def test_wizard_term_defaults_to_months(self):
        """UX-02: the duration is entered in months by default (12 = one year, not 144
        installments)."""
        loan = self._new_loan(name="plazo")
        action = loan.action_open_compute_wizard()
        wizard = self.env["account.loan.compute.wizard"].browse(action["res_id"])
        self.assertEqual(wizard.term_unit, "months")

    def test_scheduled_entries_count_the_future_drafts(self):
        """UX-05: the warning counts the scheduled drafts; 'Posted Entries' only the posted ones."""
        loan, _wizard = self._full_flow(10000, 12, 12, term_unit="months", currency=self.usd, mode="bcv")
        drafts = loan.line_ids.generated_move_ids.filtered(lambda m: m.state == "draft")
        posted = loan.line_ids.generated_move_ids.filtered(lambda m: m.state == "posted")
        self.assertTrue(drafts)
        self.assertEqual(loan.nb_scheduled_entries, len(drafts))
        self.assertEqual(loan.nb_posted_entries, len(posted))
        draft_loan = self._new_loan(name="borrador")
        self.assertEqual(draft_loan.nb_scheduled_entries, 0)

    def test_permissions_use_the_native_accounting_groups(self):
        """Only the Accounting Administrator creates and confirms loans; the other accounting groups
        read them (native account_loans permissions, the module defines no others)."""
        loan = self._new_loan(name="permisos")
        Group = self.env.ref
        manager = self.env["res.users"].create({
            "name": "Admin conta", "login": "loan_manager",
            "group_ids": [(6, 0, [Group("base.group_user").id, Group("account.group_account_manager").id])],
        })
        reader = self.env["res.users"].create({
            "name": "Contador", "login": "loan_reader",
            "group_ids": [(6, 0, [Group("base.group_user").id, Group("account.group_account_user").id])],
        })
        loan.with_user(manager).check_access("write")
        loan.with_user(manager).check_access("create")
        loan.with_user(reader).check_access("read")
        for operation in ("write", "create", "unlink"):
            with self.assertRaises(AccessError, msg=operation):
                loan.with_user(reader).check_access(operation)

    def test_scheduled_entries_button_lists_the_drafts(self):
        loan, _wizard = self._full_flow(
            10000, 12, 12, term_unit="months", currency=self.usd, mode="bcv",
            loan_values={"disbursement_account_id": self.bank_usd},
        )
        action = loan.action_open_scheduled_entries()
        moves = self.env["account.move"].search(action["domain"])
        self.assertEqual(set(moves.mapped("state")), {"draft"})
        self.assertEqual(len(moves), loan.nb_scheduled_entries)

    def test_payment_journal_requires_the_rate_of_today_with_a_clear_message(self):
        """PB-01: with a payment journal today's rate is missing -> clear warning before creating
        anything; without a payment journal it is confirmed anyway."""
        self.env["res.currency.rate"].search([("currency_id", "=", self.usd.id), ("name", "=", "2026-11-30")]).unlink()  # "today" in Caracas when freezing 01/12 UTC
        journal = self._bank_journal(self.bank_usd, "PB1")
        with self.assertRaises(UserError) as caught:
            self._full_flow(10000, 12, 12, term_unit="months", currency=self.usd, mode="bcv", payment="at_anniversary", loan_values={"payment_journal_id": journal})
        self.assertIn("11/30/2026", str(caught.exception))
        self.assertFalse(self.env["account.move"].search([("loan_entry_type", "=", "payment")]))
        loan, _wizard = self._full_flow(10000, 12, 12, term_unit="months", currency=self.usd, mode="bcv", payment="at_anniversary", loan_values={"disbursement_account_id": self.bank_usd})
        self.assertEqual(loan.state, "running")

    def test_foreign_loan_requires_accounts_with_the_loan_currency(self):
        """PB-02: the standard revaluation only includes accounts with a currency; the foreign
        currency loan requires short and long term accounts with its currency, the Bs one does not."""
        no_currency = self._new_loan(name="sin moneda", disbursement_account_id=self.bank_usd)
        self._compute_loan(no_currency, 10000, 12, 12, term_unit="months", currency=self.usd)
        (no_currency.short_term_account_id | no_currency.long_term_account_id).currency_id = False
        with self.assertRaises(UserError) as caught:
            with freeze_time(TODAY):
                no_currency.action_confirm()
        self.assertIn("USD", str(caught.exception))
        self.assertIn(self.short_term.display_name, str(caught.exception))
        # with the currency on the accounts it confirms and the standard revaluation includes the debt
        loan, _wizard = self._full_flow(
            10000, 12, 12, term_unit="months", currency=self.usd, mode="bcv",
            loan_values={"disbursement_account_id": self.bank_usd},
        )
        self.assertEqual(loan.short_term_account_id.currency_id, self.usd)
        report = self.env.ref("account_reports.multicurrency_revaluation_report")
        with freeze_time("2026-12-31 16:00:00"):
            options = report.get_options({"date": {"mode": "single", "date_to": "2026-12-31", "filter": "custom"}})
            lines = report._get_lines(options)
        self.assertIn(loan.short_term_account_id.display_name, " ".join(line["name"] for line in lines))
        # a Bs loan carries no currency on the accounts
        bs_loan, _wizard = self._full_flow(1000000, 12, 12, term_unit="months", currency=self.vef, alternate=self.usd, mode="fixed", disbursement_rate=FIXED_RATE, loan_values={"name": "bs"})
        self.assertFalse(bs_loan.short_term_account_id.currency_id)

    def test_term_is_shown_only_once_in_the_header(self):
        arch = etree.fromstring(self.env["account.loan"].get_view(view_type="form")["arch"])
        native_label = arch.xpath("//label[@for='duration']")[0]
        native_value = arch.xpath("//field[@name='duration']/..")[0]
        term = arch.xpath("//field[@name='duration_display']")[0]
        self.assertEqual(native_label.get("invisible"), "duration_difference == 0")
        self.assertEqual(native_value.get("invisible"), "duration_difference == 0")
        self.assertEqual(term.get("invisible"), "not duration")

