from datetime import timedelta
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import Form, TransactionCase, tagged

from .common_rates import set_rate
from .common_reconcile_from_journal_items import acknowledge, shows_check, verify
from .test_foreign_exchange_diff import ForeignExchangeDiffMixin


@tagged("post_install", "-at_install", "reconcile_journal_items")
class TestReconcileFromJournalItems(ForeignExchangeDiffMixin, TransactionCase):
    """«Conciliar» desde Contabilidad > Apuntes contables con las reglas de la factura.

    Factura en USD a tasa 40 y pagos a tasa 50 (compañía en «No indexado»: hay diferencial en Bs),
    salvo que la prueba diga otra cosa. Todo se hace con `Form`, como el usuario."""

    def setUp(self):
        super().setUp()
        self._set_usd_rate(self.booking_date, 40.0)
        self._set_usd_rate(self.settlement_date, 50.0)
        self._ensure_usd_rate(self.booking_date + timedelta(days=1), self.settlement_date, self.today)
        self.product.taxes_id = [Command.set(self.zero_tax.ids)]
        self.other_partner = self.env["res.partner"].create({"name": "Other Contact"})
        self.receivable = self.partner.with_company(self.company).property_account_receivable_id
        self.misc_journal = self.env["account.journal"].search([
            ("type", "=", "general"), ("company_id", "=", self.company.id)], limit=1)

    # -- fixtures -----------------------------------------------------------------

    def _invoice(self, amount=100.0, partner=None, date=None):
        with Form(self.env["account.move"].with_context(default_move_type="out_invoice")) as form:
            form.partner_id = partner or self.partner
            form.invoice_date = date or self.booking_date
            form.currency_id = self.currency_usd
            with form.invoice_line_ids.new() as line:
                line.product_id = self.product
                line.price_unit = amount
        invoice = form.save()
        invoice.with_context(move_action_post_alert=True).action_post()
        return invoice

    def _payment(self, amount=100.0, partner=None, date=None):
        payment = self.env["account.payment"].create({
            "amount": amount,
            "date": date or self.settlement_date,
            "currency_id": self.currency_usd.id,
            "payment_type": "inbound",
            "partner_type": "customer",
            "partner_id": (partner or self.partner).id,
            "journal_id": self.bank_journal_usd.id,
            "payment_method_line_id": self.bank_journal_usd.inbound_payment_method_line_ids[:1].id,
        })
        payment.action_post()
        return payment

    def _entry(self, account, amount_bs, partner=None, journal=None, company=None):
        """Asiento manual en Bs: `amount_bs` > 0 al debe de `account`, < 0 al haber."""
        company = company or self.company
        journal = journal or self.misc_journal
        counterpart = self.env["account.account"].search([
            ("account_type", "=", "income"), ("company_ids", "in", company.root_id.id)], limit=1)
        entry = self.env["account.move"].with_company(company).create({
            "move_type": "entry",
            "journal_id": journal.id,
            "date": self.settlement_date,
            "line_ids": [
                Command.create({
                    "account_id": account.id, "partner_id": (partner or self.partner).id,
                    "debit": max(amount_bs, 0.0), "credit": max(-amount_bs, 0.0),
                }),
                Command.create({
                    "account_id": counterpart.id,
                    "debit": max(-amount_bs, 0.0), "credit": max(amount_bs, 0.0),
                }),
            ],
        })
        entry.action_post()
        return entry

    @staticmethod
    def _line(record):
        """The line the user selects: receivable/payable of a document or payment, or the partner's
        line of a manual entry."""
        if record._name == "account.move.line":
            return record
        move = record.move_id if record._name == "account.payment" else record
        if move.move_type == "entry" and not move.origin_payment_id:
            return move.line_ids.filtered("partner_id")
        return move.line_ids.filtered(lambda l: l.account_type in ("asset_receivable", "liability_payable"))

    def _open(self, *records):
        lines = self.env["account.move.line"].concat(*[self._line(r) for r in records])
        action = lines.action_reconcile()
        self.assertEqual(action.get("res_model"), "l10n_ve.reconcile.wizard")
        wizard = self.env["l10n_ve.reconcile.wizard"].browse(action["res_id"])
        if wizard._l10n_ve_plan_to_apply():
            verify(wizard)
        return wizard

    def _confirm(self, wizard):
        acknowledge(wizard)
        result = wizard.action_reconcile()
        self.assertFalse(shows_check(result), "The result changed between the verification and the reconciliation.")
        return result

    def _exchange_bs(self, invoice):
        partials = self._line(invoice).matched_credit_ids
        return sum(partials.exchange_move_id.line_ids.mapped("debit"))

    # -- tests --------------------------------------------------------------------

    def test_payment_gives_the_same_result_as_the_invoice_widget(self):
        invoice, payment = self._invoice(), self._payment()
        control, control_payment = self._invoice(), self._payment()
        control.js_assign_outstanding_line(self._line(control_payment).id)

        wizard = self._open(invoice, payment)
        self.assertEqual(wizard.document_ids, invoice)
        self.assertEqual(wizard.plan_ids.line_id, self._line(payment))
        self.assertTrue(wizard.plan_ids.apply)
        self.assertFalse(wizard.rejected_ids)
        # The preview shows the exchange difference before anything is saved.
        self.assertTrue(wizard.message)
        self.assertAlmostEqual(wizard.native, self._exchange_bs(control), places=2)
        self.assertEqual(invoice.payment_state, "not_paid")
        with self.assertRaises(UserError):
            wizard.action_reconcile()

        self._confirm(wizard)
        self.assertEqual(invoice.payment_state, control.payment_state)
        self.assertAlmostEqual(invoice.amount_residual, control.amount_residual, places=2)
        self.assertAlmostEqual(self._exchange_bs(invoice), self._exchange_bs(control), places=2)
        self.assertGreater(self._exchange_bs(invoice), 0.0)

    def test_a_payment_posted_after_the_invoice_was_read_is_offered(self):
        invoice = self._invoice()
        self.assertFalse(invoice.invoice_outstanding_credits_debits_widget)  # read and cached before paying
        payment = self._payment()
        wizard = self._open(invoice, payment)
        self.assertEqual(wizard.plan_ids.line_id, self._line(payment))
        self.assertFalse(wizard.rejected_ids)

    def test_lines_that_cannot_cross_are_left_out_with_their_reason(self):
        invoice, payment = self._invoice(), self._payment()
        other_contact = self._payment(partner=self.other_partner)
        same_side = self._entry(self.receivable, 500.0)
        other_account = self.env["account.account"].create({
            "name": "Other reconcilable", "code": "130099", "account_type": "asset_current", "reconcile": True,
            "company_ids": [Command.set(self.company.ids)],
        })
        wrong_account = self._entry(other_account, -500.0)
        reconciled = self._payment()
        reconciled_invoice = self._invoice()
        reconciled_invoice.js_assign_outstanding_line(self._line(reconciled).id)

        wizard = self._open(invoice, payment, other_contact, same_side, wrong_account, reconciled)
        self.assertEqual(wizard.plan_ids.line_id, self._line(payment))
        reasons = {row.line_id.move_id: row.reason for row in wizard.rejected_ids}
        self.assertEqual(set(reasons), {
            other_contact.move_id, same_side, wrong_account, reconciled.move_id})
        self.assertIn("Another contact", reasons[other_contact.move_id])
        self.assertIn("Same side", reasons[same_side])
        self.assertIn("Another account", reasons[wrong_account])
        self.assertIn("Already reconciled", reasons[reconciled.move_id])

        self._confirm(wizard)
        self.assertEqual(invoice.payment_state, "paid")
        for record in (other_contact.move_id, same_side, wrong_account):
            self.assertFalse(record.line_ids.matched_debit_ids | record.line_ids.matched_credit_ids)

    def test_only_the_invoice_lists_what_it_offers(self):
        invoice = self._invoice()
        first, second = self._payment(60.0), self._payment(40.0)
        self._payment(50.0, partner=self.other_partner)

        wizard = self._open(invoice)
        self.assertFalse(wizard.credits_selected)
        self.assertEqual(set(wizard.plan_ids.line_id.ids), {
            entry["id"] for entry in invoice.invoice_outstanding_credits_debits_widget["content"]})
        self.assertEqual(wizard.plan_ids.line_id, self._line(first) | self._line(second))
        self.assertFalse(any(wizard.plan_ids.mapped("apply")))
        with self.assertRaises(UserError):
            wizard.action_reconcile()

        with Form(wizard) as form:
            for index in range(len(form.plan_ids)):
                with form.plan_ids.edit(index) as row:
                    row.apply = row.line_id == self._line(second)
        verify(wizard)
        self._confirm(wizard)
        self.assertTrue(self._line(second).reconciled)
        self.assertFalse(self._line(first).reconciled)
        self.assertEqual(invoice.payment_state, "partial")

    def test_several_invoices_and_payments_go_oldest_first(self):
        older = self._invoice(100.0, date=self.booking_date)
        newer = self._invoice(100.0, date=self.booking_date + timedelta(days=1))
        big, small = self._payment(120.0), self._payment(80.0)

        wizard = self._open(newer, small, older, big)
        self.assertEqual(wizard.document_ids, older | newer)
        self.assertEqual(wizard.plan_ids.sorted("sequence")[0].document_id, older)
        self._confirm(wizard)
        self.assertEqual(older.payment_state, "paid")
        self.assertEqual(newer.payment_state, "paid")
        self.assertTrue(self._line(big).reconciled)
        self.assertTrue(self._line(small).reconciled)
        # The older invoice took the first payment it offers, as applying it from the invoice.
        older_payments = self._line(older).matched_credit_ids.credit_move_id
        self.assertIn(self._line(big), older_payments)

    def test_a_credit_note_selected_with_its_invoice_is_a_credit(self):
        invoice = self._invoice(100.0)
        with Form(self.env["account.move"].with_context(default_move_type="out_refund")) as form:
            form.partner_id = self.partner
            form.invoice_date = self.booking_date
            form.currency_id = self.currency_usd
            with form.invoice_line_ids.new() as line:
                line.product_id = self.product
                line.price_unit = 30.0
        refund = form.save()
        refund.with_context(move_action_post_alert=True).action_post()

        wizard = self._open(invoice, refund)
        self.assertEqual(wizard.document_ids, invoice)
        self.assertEqual(wizard.plan_ids.line_id, self._line(refund))
        self._confirm(wizard)
        self.assertEqual(refund.payment_state, "paid")
        self.assertEqual(invoice.payment_state, "partial")

    def test_without_an_invoice_the_native_wizard_is_used(self):
        payment = self._payment()
        entry = self._entry(self.receivable, 4000.0)
        action = (self._line(payment) | entry.line_ids.filtered(
            lambda l: l.account_id == self.receivable)).action_reconcile()
        self.assertNotEqual(isinstance(action, dict) and action.get("res_model"), "l10n_ve.reconcile.wizard")

    def test_branch_credit_follows_the_invoice_and_independent_company_is_rejected(self):
        branch = self.env["res.company"].create({
            "name": "Branch", "parent_id": self.company.id, "foreign_currency_id": self.currency_usd.id})
        independent = self.env["res.company"].create({
            "name": "Independent", "currency_id": self.currency_vef.id,
            "foreign_currency_id": self.currency_usd.id})
        self.env.user.write({"company_ids": [Command.link(branch.id), Command.link(independent.id)]})
        # Rates belong to the root company: the branch uses its parent's.
        for company in (independent,):
            for day, rate in ((self.booking_date, 40.0), (self.settlement_date, 50.0), (self.today, 50.0)):
                set_rate(self.env, self.currency_usd, day, company, rate)
        branch_journal = self.env["account.journal"].create({
            "name": "Branch misc", "code": "BRMSC", "type": "general", "company_id": branch.id})
        independent_journal = self.env["account.journal"].create({
            "name": "Independent misc", "code": "INMSC", "type": "general", "company_id": independent.id})
        independent_receivable = self.env["account.account"].create({
            "name": "Receivable independent", "code": "121099", "account_type": "asset_receivable",
            "reconcile": True, "company_ids": [Command.set(independent.ids)]})
        self.env["account.account"].create({
            "name": "Income independent", "code": "400099", "account_type": "income",
            "company_ids": [Command.set(independent.ids)]})

        invoice = self._invoice()
        branch_credit = self._entry(self.receivable, -1000.0, journal=branch_journal, company=branch)
        independent_credit = self._entry(
            independent_receivable, -1000.0, journal=independent_journal, company=independent)

        env = self.env(context=dict(self.env.context, allowed_company_ids=(self.company | branch | independent).ids))
        lines = (self._line(invoice) | self._line(branch_credit) | self._line(independent_credit)).with_env(env)
        action = lines.action_reconcile()
        wizard = env["l10n_ve.reconcile.wizard"].browse(action["res_id"])

        offered = {entry["id"] for entry in invoice.with_env(env).invoice_outstanding_credits_debits_widget["content"]}
        branch_line = self._line(branch_credit)
        # The branch shares the root company: the same rule as the invoice's widget.
        self.assertEqual(branch_line.id in offered, branch_line in wizard.plan_ids.line_id)
        rejected = {row.line_id.move_id: row.reason for row in wizard.rejected_ids}
        self.assertIn("another company", rejected[independent_credit])

    def test_only_verify_rehearses(self):
        """Opening the window and ticking credits rehearse nothing: only «Verify» does, once, and it shows the
        result in the verification window on top of the plan."""
        invoice = self._invoice(100.0)
        first, second = self._payment(40.0), self._payment(60.0)
        Move = self.registry["account.move"]
        original = Move._l10n_ve_exchange_attempt
        calls = []

        def counted(records, *args, **kwargs):
            calls.append(records)
            return original(records, *args, **kwargs)

        with patch.object(Move, "_l10n_ve_exchange_attempt", counted):
            action = (self._line(invoice) | self._line(first) | self._line(second)).action_reconcile()
            wizard = self.env["l10n_ve.reconcile.wizard"].browse(action["res_id"])
            with Form(wizard) as form:
                for index in range(len(form.plan_ids)):
                    with form.plan_ids.edit(index) as row:
                        row.apply = row.line_id == self._line(second)
            self.assertFalse(calls, "Opening and choosing credits rehearse nothing")
            self.assertFalse(wizard.summary_ids)
            result = wizard.action_verify()
            self.assertEqual(len(calls), 1)
        self.assertTrue(shows_check(result))
        self.assertEqual(result["params"]["res_id"], wizard.id)
        self.assertEqual(result["params"]["view_id"],
                         self.env.ref("l10n_ve_accountant.view_l10n_ve_reconcile_wizard_check_form").id)
        self.assertEqual(wizard.summary_ids.document_id, invoice)
        self.assertEqual(wizard.plan_ids.filtered("apply").applied, 60.0)
        # «Back» closes only the verification: nothing is saved and the plan stays as it was.
        self.assertEqual(wizard.action_back(), {"type": "ir.actions.client", "tag": "l10n_ve_reconcile_back"})
        self.assertFalse(self._line(second).reconciled)
        self.assertEqual(wizard.plan_ids.filtered("apply").line_id, self._line(second))
        result = self._confirm(wizard)
        self.assertEqual(result, {"type": "ir.actions.client", "tag": "l10n_ve_reconcile_done",
                                  "params": {"next": {"type": "ir.actions.act_window_close"}}},
                         "Reconciled: the verification closes, then the plan")
        self.assertTrue(self._line(second).reconciled)
        self.assertFalse(self._line(first).reconciled)
        self.assertEqual(invoice.payment_state, "partial")

    def test_choosing_the_invoice_in_the_form_recomputes_the_plan(self):
        older = self._invoice(100.0, date=self.booking_date)
        newer = self._invoice(100.0, date=self.booking_date + timedelta(days=1))
        payment = self._payment(100.0)

        wizard = self._open(older, newer, payment)
        self.assertEqual(wizard.plan_ids.sorted("sequence")[0].document_id, older)
        with Form(wizard) as form:
            form.document_ids.clear()
            form.document_ids.add(newer)
            self.assertEqual(len(form.plan_ids), 1)
        self.assertEqual(wizard.plan_ids.document_id, newer)
        self.assertEqual(wizard.plan_ids.line_id, self._line(payment))
        verify(wizard)
        self._confirm(wizard)
        self.assertEqual(newer.payment_state, "paid")
        self.assertEqual(older.payment_state, "not_paid")

    # -- how each invoice ends up: partial payments and credits above the total ----------------

    def _assert_summary_is_the_result(self, wizard, invoices):
        """What the window showed before saving is what the invoices ended up with."""
        shown = {row.document_id: (row.residual_after, row.payment_state, row.residual_before)
                 for row in wizard.summary_ids}
        self.assertEqual(set(shown), set(invoices))
        before = {invoice: invoice.amount_residual for invoice in invoices}
        for invoice in invoices:
            self.assertAlmostEqual(shown[invoice][2], before[invoice], places=2)
        self._confirm(wizard)
        for invoice in invoices:
            self.assertAlmostEqual(invoice.amount_residual, shown[invoice][0], places=2, msg=invoice.name)
            self.assertEqual(invoice.payment_state, shown[invoice][1], invoice.name)

    def test_partial_payments_in_usd_and_bs_on_several_invoices(self):
        older = self._invoice(100.0, date=self.booking_date)
        newer = self._invoice(100.0, date=self.booking_date + timedelta(days=1))
        usd = self._payment(60.0)
        bs = self._entry(self.receivable, -2500.0)  # 2.500 Bs: a credit in the company currency
        wizard = self._open(older, newer, usd, bs)
        self.assertEqual(wizard.plan_ids.filtered("apply").line_id, self._line(usd) | self._line(bs))
        self.assertEqual(len(wizard.summary_ids), 2)
        rows = {row.document_id: row for row in wizard.summary_ids}
        self.assertEqual(rows[older].payment_state, "paid", "The oldest invoice is paid first")
        self.assertEqual(rows[newer].payment_state, "partial")
        self.assertGreater(rows[newer].residual_after, 0.0)
        self.assertLess(rows[newer].residual_after, 100.0)
        last_rows = {}
        for plan in wizard.plan_ids.sorted("sequence"):
            last_rows[plan.line_id] = plan
        for plan in last_rows.values():
            self.assertAlmostEqual(plan.credit_left, 0.0, places=2, msg="Both credits are used up")
        self._assert_summary_is_the_result(wizard, older | newer)

    def test_credits_above_the_invoices_leave_the_rest_available(self):
        older = self._invoice(100.0, date=self.booking_date)
        newer = self._invoice(100.0, date=self.booking_date + timedelta(days=1))
        big, small = self._payment(150.0), self._payment(80.0)
        wizard = self._open(older, newer, big, small)
        for row in wizard.summary_ids:
            self.assertEqual(row.payment_state, "paid")
            self.assertAlmostEqual(row.residual_after, 0.0, places=2)
        # 230 USD against 200 USD: 30 USD stay on the last row of a credit, as on the invoice.
        last_rows = {}
        for plan in wizard.plan_ids.sorted("sequence"):
            last_rows[plan.line_id] = plan
        self.assertAlmostEqual(sum(plan.credit_left for plan in last_rows.values()), 30.0, places=2)
        # Each row shows what the invoice offers at that point: what is left of the credit after the rows before.
        for plan in wizard.plan_ids:
            self.assertAlmostEqual(plan.available - plan.applied, plan.credit_left, places=2, msg=plan.line_id.name)
        seen = {}
        for plan in wizard.plan_ids.sorted("sequence"):
            if plan.line_id in seen:
                self.assertAlmostEqual(plan.available, seen[plan.line_id].credit_left, places=2)
            seen[plan.line_id] = plan
        shown = {line: plan.credit_left for line, plan in last_rows.items()}
        self._assert_summary_is_the_result(wizard, older | newer)
        for line, left in shown.items():
            self.assertAlmostEqual(abs(line.amount_residual_currency), left, places=2)

    def test_one_payment_above_the_invoice_is_the_same_as_from_the_invoice(self):
        invoice, payment = self._invoice(100.0), self._payment(150.0)
        control, control_payment = self._invoice(100.0), self._payment(150.0)
        control.js_assign_outstanding_line(self._line(control_payment).id)
        wizard = self._open(invoice, payment)
        self.assertAlmostEqual(wizard.plan_ids.credit_left, abs(self._line(control_payment).amount_residual_currency),
                               places=2)
        self.assertAlmostEqual(wizard.plan_ids.credit_left, 50.0, places=2)
        self.assertEqual(wizard.summary_ids.payment_state, "paid")
        self.assertEqual(wizard.summary_ids.payment_state_label, dict(
            self.env["account.move"]._fields["payment_state"]._description_selection(self.env))["paid"])
        self._assert_summary_is_the_result(wizard, invoice)
        self.assertEqual(invoice.payment_state, control.payment_state)
        self.assertAlmostEqual(abs(self._line(payment).amount_residual_currency), 50.0, places=2)

    def test_each_payment_shows_its_own_exchange_difference(self):
        """Two invoices at rate 40 against three credits from different rates: one exchange difference per
        credit, each the one the invoice records applying that credit, and their sum is the total shown."""
        middle_date = self.booking_date + timedelta(days=4)
        self._set_usd_rate(middle_date, 45.0)

        def scenario():
            older = self._invoice(100.0, date=self.booking_date)
            newer = self._invoice(100.0, date=self.booking_date + timedelta(days=1))
            credits = (self._payment(60.0), self._payment(80.0, date=middle_date),
                       self._entry(self.receivable, -2500.0))  # 2.500 Bs at rate 50: 50 USD
            return older, newer, credits

        older, newer, credits = scenario()
        wizard = self._open(older, newer, *credits)
        rows = wizard.plan_ids.filtered("apply").sorted("sequence")
        self.assertTrue(wizard.message)
        with_exchange = rows.filtered(lambda plan: not self.company.currency_id.is_zero(plan.exchange_native))
        self.assertGreaterEqual(len(with_exchange.line_id), 3, "Every credit records its own exchange difference")
        self.assertEqual(set(with_exchange.mapped("exchange_document")), {"Journal entry"})
        # Rate 50 and rate 45 against rate 40: 10 Bs and 5 Bs per USD.
        per_usd = {plan.line_id: abs(plan.exchange_native) / plan.applied for plan in with_exchange if plan.applied}
        self.assertAlmostEqual(per_usd[self._line(credits[0])], 10.0, places=2)
        self.assertAlmostEqual(per_usd[self._line(credits[1])], 5.0, places=2)
        self.assertAlmostEqual(sum(rows.mapped("exchange_native")), wizard.native, places=2,
                               msg="The rows add up to the total shown")

        # The same credits applied one by one from each invoice, in the same order.
        c_older, c_newer, c_credits = scenario()
        to_control = {older: c_older, newer: c_newer}
        to_control.update({self._line(credit): self._line(control) for credit, control in zip(credits, c_credits)})
        for plan in rows:
            control, line = to_control[plan.document_id], to_control[plan.line_id]
            if line.reconciled or control.payment_state not in ("not_paid", "partial"):
                continue  # Used up by an earlier row, as the invoice would no longer offer it.
            control.js_assign_outstanding_line(line.id)
        shown = {invoice: abs(sum(rows.filtered(lambda p: p.document_id == invoice).mapped("exchange_native")))
                 for invoice in (older, newer)}
        for invoice, control in ((older, c_older), (newer, c_newer)):
            self.assertAlmostEqual(shown[invoice], self._exchange_bs(control), places=2, msg=invoice.name)

        self._assert_summary_is_the_result(wizard, older | newer)
        for invoice in (older, newer):
            self.assertAlmostEqual(self._exchange_bs(invoice), shown[invoice], places=2, msg=invoice.name)

    def test_gain_and_loss_shown_per_payment(self):
        """A payment at a higher rate (gain) and one at a lower rate (loss) on the same invoice: each row shows
        its own amount with its effect, and the total adds both."""
        low_date = self.booking_date + timedelta(days=2)
        self._set_usd_rate(low_date, 35.0)
        invoice = self._invoice(100.0)
        high, low = self._payment(50.0), self._payment(50.0, date=low_date)
        wizard = self._open(invoice, high, low)
        rows = {plan.line_id: plan for plan in wizard.plan_ids if plan.applied}
        gain, loss = rows[self._line(high)], rows[self._line(low)]
        # Rate 50 and rate 35 against rate 40: +10 Bs and -5 Bs per USD.
        self.assertAlmostEqual(gain.exchange_native, 500.0, places=2)
        self.assertAlmostEqual(loss.exchange_native, -250.0, places=2)
        self.assertIn("gain", gain.exchange_native_text)
        self.assertIn("loss", loss.exchange_native_text)
        self.assertFalse(gain.exchange_foreign_text, "No alternate difference: nothing shown for it")
        self.assertAlmostEqual(wizard.native, 250.0, places=2, msg="The total adds the gain and the loss")
        self.assertTrue(wizard.exchange_native_shown)
        shown = {plan.line_id: (plan.exchange_date, plan.exchange_native) for plan in (gain, loss)}
        self._confirm(wizard)
        for line, (date, amount) in shown.items():
            exchange = line.matched_debit_ids.exchange_move_id
            self.assertEqual(exchange.date, date, line.name)
            self.assertAlmostEqual(sum(exchange.line_ids.mapped("debit")), abs(amount), places=2)
