from odoo.tests import freeze_time, Form, tagged

from .test_non_indexed_bs_payment import TestNonIndexedBsPayment


@tagged("post_install", "-at_install", "l10n_ve_accountant_cash_payment_posting")
@freeze_time("2026-11-09 12:00:00")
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

    def _assert_cash_payment_posted(self, move_type, currency, in_bank=False):
        """`in_bank`: the payment goes to a reconcilable account other than the journal's own;
        with the accounting app it then waits for the bank statement, otherwise it is closed.
        A closed payment is `reconciled`, except on a cash account, where it stays `paid`."""
        invoice = self._create_document(currency, amount=100000.0, move_type=move_type)
        pay_form = Form.from_action(self.env, invoice.action_register_payment())
        pay_form.journal_id = self.cash_journal
        pay_form.payment_date = self.payment_date
        payment = pay_form.save()._create_payments()

        waits = in_bank and self.env["account.move"]._get_invoice_in_payment_state() == "in_payment"
        stays_paid = waits or payment.outstanding_account_type == "asset_cash"
        self.assertEqual(payment.state, "paid" if stays_paid else "reconciled")
        self.assertEqual(payment.move_id.state, "posted")
        self.assertEqual(invoice.payment_state, "in_payment" if waits else "paid")
        partner_lines = (invoice.line_ids | payment.move_id.line_ids).filtered(
            lambda line: line.account_id == payment.destination_account_id)
        self.assertEqual(len(partner_lines), 2, "One invoice line and one payment line")
        self.assertEqual(partner_lines.mapped("reconciled"), [True, True], "Left unreconciled")
        self.assertEqual(partner_lines.mapped("amount_residual"), [0.0, 0.0])
        self.assertAlmostEqual(sum(payment.move_id.line_ids.mapped("balance")), 0.0, 2)

    def test_customer_invoice_dated_before_payment(self):
        for currency in (self.company.currency_id, self.currency_usd):
            with self.subTest(currency=currency.name):
                self._assert_cash_payment_posted("out_invoice", currency)

    def test_vendor_bill_dated_before_payment(self):
        for currency in (self.company.currency_id, self.currency_usd):
            with self.subTest(currency=currency.name):
                self._assert_cash_payment_posted("in_invoice", currency)

    def test_every_liquidity_account(self):
        """Cash, transit (reconcilable or not) and credit card accounts, for customers and
        suppliers, in the company currency and in foreign currency: the entry is posted
        and the invoice is applied in full. `in_bank` cases keep the journal's own account
        apart from the one of its payment methods."""
        cases = (
            ("asset_cash", "cash", False, False),
            ("asset_cash", "bank", False, False),
            ("asset_current", "bank", False, False),
            ("asset_current", "bank", True, False),
            ("asset_current", "bank", True, True),
            ("asset_current", "cash", False, False),
            ("liability_credit_card", "credit", False, False),
        )
        cash_journal = self.cash_journal
        for number, (account_type, journal_type, reconcile, in_bank) in enumerate(cases):
            account = self.env["account.account"].create({
                "name": "Liquidity %s" % number, "code": "10078%s" % number,
                "account_type": account_type, "reconcile": reconcile,
                "company_ids": [(6, 0, [self.company.id])],
            })
            self.cash_journal = self.env["account.journal"].create({
                "name": "Liquidity %s" % number, "type": journal_type, "code": "LIQ%s" % number,
                "currency_id": self.currency_eur.id, "company_id": self.company.id,
                "default_account_id": (cash_journal.default_account_id if in_bank else account).id,
            })
            lines = (self.cash_journal.inbound_payment_method_line_ids
                     | self.cash_journal.outbound_payment_method_line_ids)
            lines.payment_account_id = account
            for move_type in ("out_invoice", "in_invoice"):
                for currency in (self.company.currency_id, self.currency_usd):
                    with self.subTest(account=account_type, journal=journal_type, reconcile=reconcile,
                                      in_bank=in_bank, move_type=move_type, currency=currency.name):
                        self._assert_cash_payment_posted(move_type, currency, in_bank=in_bank)
        self.cash_journal = cash_journal

    def test_invoice_dated_on_payment_date(self):
        self.invoice_date = self.payment_date
        self._assert_cash_payment_posted("out_invoice", self.company.currency_id)
