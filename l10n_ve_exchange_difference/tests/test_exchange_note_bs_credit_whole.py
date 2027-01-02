from odoo.tests import Form, tagged

from odoo.addons.l10n_ve_accountant.tests.common_reconcile_from_journal_items import CHECK_VIEW, acknowledge, verify

from .test_exchange_mode_89944 import RECEIVABLE_PAYABLE, TestExchangeMode89944

INVOICE_DATE, PAYMENT_DATE = "2026-01-01", "2026-08-01"
# 3,001 Bs at 36 are 83.3611 USD, rounded to 83.36, which at 36 are only 3,000.96 Bs: core left 0.04 Bs of the
# payment as a second exchange difference. The announced one: 83.36 USD at 40 (the invoice) minus 3,001 Bs.
PAID_BS, EXPECTED_BS = 3001.0, 333.40
# Not indexed (invoice rate 40): 3,000.90 Bs are 75.0225 USD, rounded to 75.02 = 3,000.80 Bs.
NOT_INDEXED_BS = 3000.90


@tagged("l10n_ve_exchange_difference", "reconcile_journal_items", "-at_install", "post_install")
class TestExchangeNoteBsCreditWhole(TestExchangeMode89944):
    """A payment in Bs smaller than what a USD document owes is consumed whole, whatever the way it is applied
    («Pay», «Add», Journal Items), the partner (customer or vendor) and the way the difference is recorded (note or
    entry): the only exchange difference is the announced one, on the document side. Before, the cents that
    rounding the payment to USD lost were recorded as a second difference: a second note nobody announced."""

    def setUp(self):
        super().setUp()
        # «To be agreed»: the «Payment indexed» box shows in the wizard and each test chooses it.
        self.company.indexaxion_payment_mode = "to_agreed"

    # --- helpers ------------------------------------------------------------------------------
    def _document(self, partner):
        if partner == "customer":
            return self._post(self._create_invoice(INVOICE_DATE))
        return self._post(self._create_bill(INVOICE_DATE))

    def _last_id(self):
        return self.env["account.move"].search([], order="id desc", limit=1).id

    def _differences_since(self, last_id):
        """Native exchange difference documents created since `last_id`: notes, and entries that move Bs."""
        moves = self.env["account.move"].search([("id", ">", last_id)])
        notes = moves.filtered(lambda m: m.l10n_ve_exchange_diff_entry and m.move_type != "entry")
        entries = moves.filtered(
            lambda m: m.journal_id == self.company.currency_exchange_journal_id
            and any(not self.company.currency_id.is_zero(l.balance) for l in m.line_ids))
        return notes, entries

    def _bs_lines(self, entries):
        accounts = self.company.income_currency_exchange_account_id | self.company.expense_currency_exchange_account_id
        return entries.line_ids.filtered(
            lambda l: l.account_id in accounts and not self.company.currency_id.is_zero(l.balance))

    def _assert_only_announced_note(self, last_id, expected=EXPECTED_BS):
        notes, entries = self._differences_since(last_id)
        self.assertEqual(len(notes), 1, "Only the announced note: %s" % notes.mapped("display_name"))
        self.assertFalse(entries)
        self.assertAlmostEqual(abs(notes.amount_total_signed), expected, 2)

    def _assert_only_announced_entry(self, last_id, expected=EXPECTED_BS):
        notes, entries = self._differences_since(last_id)
        self.assertFalse(notes)
        lines = self._bs_lines(entries)
        self.assertEqual(len(lines), 1, "One exchange line, on the document side")
        self.assertAlmostEqual(abs(lines.balance), expected, 2)

    def _assert_payment_consumed(self, document, payment_lines):
        self.assertTrue(all(payment_lines.mapped("reconciled")), "The payment in Bs is consumed whole")
        self.assertEqual(document.payment_state, "partial")

    def _pay_in_bs(self, document, amount, mode=None, indexed=True):
        with Form.from_action(self.env, document.action_register_payment()) as pay_form:
            pay_form.journal_id = self.vef_bank_journal
            pay_form.currency_id = self.company.currency_id
            pay_form.payment_date = PAYMENT_DATE
            pay_form.indexed_default = indexed
            pay_form.amount = amount
        self._create_payments_reviewed(pay_form.record, mode)
        self.env.invalidate_all()
        return self._payment_lines(document)

    def _payment_lines(self, document):
        line = self._rp_line(document)
        partials = line.matched_debit_ids | line.matched_credit_ids
        counterparts = (partials.debit_move_id | partials.credit_move_id) - line
        return counterparts.filtered(lambda l: l.move_id.origin_payment_id)

    def _outstanding_bs(self, partner):
        payment = self.env["account.payment"].create({
            "payment_type": "inbound" if partner == "customer" else "outbound",
            "partner_type": partner,
            "partner_id": self.partner.id,
            "amount": PAID_BS,
            "currency_id": self.company.currency_id.id,
            "journal_id": self.vef_bank_journal.id,
            "date": PAYMENT_DATE,
        })
        payment.action_post()
        return payment.move_id.line_ids.filtered(lambda l: l.account_type in RECEIVABLE_PAYABLE)

    def _from_journal_items(self, document, line, mode="note"):
        action = (self._rp_line(document) | line).action_reconcile()
        wizard = self.env["l10n_ve.reconcile.wizard"].browse(action["res_id"])
        verify(wizard)
        with Form(wizard, view=CHECK_VIEW) as form:
            with form.plan_ids.edit(0) as row:
                row.exchange_mode = mode
        verify(wizard)
        self.assertAlmostEqual(abs(wizard.plan_ids.exchange_native), EXPECTED_BS, 2, "What the check announces")
        acknowledge(wizard)
        wizard.action_reconcile()
        self.env.invalidate_all()

    # --- «Pay» ---------------------------------------------------------------------------------
    def _check_pay(self, partner, mode):
        document = self._document(partner)
        last_id = self._last_id()
        payment_lines = self._pay_in_bs(document, PAID_BS, mode)
        if mode == "note":
            self._assert_only_announced_note(last_id)
        else:
            self._assert_only_announced_entry(last_id)
        self._assert_payment_consumed(document, payment_lines)

    def test_pay_customer_note(self):
        self._check_pay("customer", "note")

    def test_pay_vendor_note(self):
        self._check_pay("supplier", "note")

    def test_pay_customer_entry(self):
        self._check_pay("customer", "entry")

    def test_pay_vendor_entry(self):
        self._check_pay("supplier", "entry")

    def _check_pay_not_indexed(self, partner):
        document = self._document(partner)
        last_id = self._last_id()
        payment_lines = self._pay_in_bs(document, NOT_INDEXED_BS, indexed=False)
        notes, entries = self._differences_since(last_id)
        self.assertFalse(notes | entries, "Not indexed: no exchange difference in Bs, not even the rounding cents")
        self._assert_payment_consumed(document, payment_lines)

    def test_pay_not_indexed_customer(self):
        self._check_pay_not_indexed("customer")

    def test_pay_not_indexed_vendor(self):
        self._check_pay_not_indexed("supplier")

    # --- «Add» an outstanding payment -------------------------------------------------------------
    def _check_add(self, partner):
        document = self._document(partner)
        line = self._outstanding_bs(partner)
        last_id = self._last_id()
        self._add_reviewed(document, line, "note")
        self._assert_only_announced_note(last_id)
        self._assert_payment_consumed(document, line)

    def test_add_customer(self):
        self._check_add("customer")

    def test_add_vendor(self):
        self._check_add("supplier")

    # --- Journal Items --------------------------------------------------------------------------
    def _check_journal_items(self, partner, mode):
        document = self._document(partner)
        line = self._outstanding_bs(partner)
        last_id = self._last_id()
        self._from_journal_items(document, line, mode)
        if mode == "note":
            self._assert_only_announced_note(last_id)
        else:
            self._assert_only_announced_entry(last_id)
        self._assert_payment_consumed(document, line)

    def test_journal_items_customer_note(self):
        self._check_journal_items("customer", "note")

    def test_journal_items_vendor_note(self):
        self._check_journal_items("supplier", "note")

    def test_journal_items_customer_entry(self):
        self._check_journal_items("customer", "entry")
