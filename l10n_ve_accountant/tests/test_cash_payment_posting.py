from odoo.tests import Form, tagged

from .test_non_indexed_bs_payment import TestNonIndexedBsPayment


@tagged("post_install", "-at_install", "l10n_ve_accountant_cash_payment_posting")
class TestCashPaymentPosting(TestNonIndexedBsPayment):
    """A payment from a foreign currency cash journal must post its entry, also
    when the invoice is dated before the payment (ticket 17238)."""

    def setUp(self):
        super().setUp()
        self.currency_eur.active = True
        cash = self.env["account.account"].create({
            "name": "Cash EUR",
            "code": "100777",
            "account_type": "asset_cash",
            "company_ids": [(6, 0, [self.company.id])],
        })
        self.cash_journal = self.env["account.journal"].create({
            "name": "Cash EUR",
            "type": "cash",
            "code": "CEUR7",
            "currency_id": self.currency_eur.id,
            "company_id": self.company.id,
            "default_account_id": cash.id,
        })
        lines = (self.cash_journal.inbound_payment_method_line_ids
                 | self.cash_journal.outbound_payment_method_line_ids)
        lines.payment_account_id = cash

    def _assert_cash_payment_posted(self, move_type, currency):
        invoice = self._create_document(currency, amount=100000.0, move_type=move_type)
        pay_form = Form.from_action(self.env, invoice.action_register_payment())
        pay_form.journal_id = self.cash_journal
        pay_form.payment_date = self.payment_date
        payment = pay_form.save()._create_payments()

        self.assertEqual(payment.state, "paid")
        self.assertEqual(payment.move_id.state, "posted")
        self.assertEqual(invoice.payment_state, "paid")

    def test_customer_invoice_dated_before_payment(self):
        for currency in (self.company.currency_id, self.currency_usd):
            with self.subTest(currency=currency.name):
                self._assert_cash_payment_posted("out_invoice", currency)

    def test_vendor_bill_dated_before_payment(self):
        for currency in (self.company.currency_id, self.currency_usd):
            with self.subTest(currency=currency.name):
                self._assert_cash_payment_posted("in_invoice", currency)

    def test_invoice_dated_on_payment_date(self):
        self.invoice_date = self.payment_date
        self._assert_cash_payment_posted("out_invoice", self.company.currency_id)
