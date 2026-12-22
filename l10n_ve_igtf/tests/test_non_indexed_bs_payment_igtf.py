from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.l10n_ve_accountant.tests.test_non_indexed_bs_payment import TestNonIndexedBsPayment


@tagged("post_install", "-at_install", "l10n_ve_igtf_non_indexed")
class TestNonIndexedBsPaymentWithIgtf(TestNonIndexedBsPayment):
    """Non-indexed Bs. payment with l10n_ve_igtf installed.

    When the payments are not grouped, IGTF builds each one (`_create_payment_vals_from_batch`):
    this case only goes through that override."""

    def test_several_invoices_in_separate_payments(self):
        """Two USD invoices paid in Bs. without grouping: one payment per invoice, each for
        its own Bs. of issue (not converted at the payment date), both paid with no
        difference in Bs. and no excess left open."""
        self.company.indexed_default = False
        invoices = self._create_document(self.currency_usd, 100.0) | self._create_document(self.currency_usd, 50.0)

        pay_form = self._open_payment_form(invoices, self.currency_vef, group_payment=False)
        self.assertAlmostEqual(
            pay_form.amount, sum(self._invoice_bs_residual(invoice) for invoice in invoices), places=2,
        )
        invoices_bs = {invoice: self._invoice_bs_residual(invoice) for invoice in invoices}
        self._pay(pay_form)

        for invoice in invoices:
            self._assert_settled_without_bs_difference(invoice)
            payment = invoice.matched_payment_ids or self.env["account.payment"].search([
                ("invoices_origin_ids", "in", invoice.ids),
            ])
            self.assertEqual(len(payment), 1)
            self.assertAlmostEqual(payment.amount, invoices_bs[invoice], places=2)
            self.assertTrue(self.currency_vef.is_zero(self._payment_residual_of(payment)))

    def test_early_payment_discount_in_separate_bs_payments(self):
        """One payment per invoice (the IGTF override): no early payment discount when paying
        in Bs., each payment is the Bs. of issue of its invoice."""
        self.company.indexed_default = False
        term = self._early_discount_term()
        invoices = (
            self._create_document(self.currency_usd, 100.0, payment_term=term)
            | self._create_document(self.currency_usd, 50.0, payment_term=term)
        )
        invoices_bs = {invoice: self._invoice_bs_residual(invoice) for invoice in invoices}

        pay_form = self._open_payment_form(invoices, self.currency_vef, group_payment=False)
        self.assertAlmostEqual(pay_form.amount, sum(invoices_bs.values()), places=2)
        self._pay(pay_form)

        for invoice in invoices:
            self._assert_settled_without_bs_difference(invoice)
            payment = self.env["account.payment"].search([("invoices_origin_ids", "in", invoice.ids)])
            self.assertAlmostEqual(payment.amount, invoices_bs[invoice], places=2)

    def test_both_pay_buttons_apply_the_same_checks(self):
        """The invoice form button and the "Pay" button of the list refuse the same mixes:
        different rates, different currencies and different partners."""
        other_date = fields.Date.subtract(self.invoice_date, days=2)
        self._set_rate(self.currency_usd, other_date, 60.0)
        usd_invoice = self._create_document(self.currency_usd, 100.0)
        eur_invoice = self._create_document(self.currency_eur, 100.0)
        self.assertEqual(usd_invoice.foreign_rate, eur_invoice.foreign_rate)
        issue_date, self.invoice_date = self.invoice_date, other_date
        other_rate_invoice = self._create_document(self.currency_usd, 100.0)
        self.invoice_date = issue_date
        partner, self.partner = self.partner, self.partner.copy({"name": "Other partner"})
        other_partner_invoice = self._create_document(self.currency_usd, 100.0)
        self.partner = partner

        for other_invoice, message in (
            (other_rate_invoice, "one foreign rate at a time"),
            (eur_invoice, "multiple currencies"),
            (other_partner_invoice, "different partners"),
        ):
            for button in ("action_register_payment", "action_force_register_payment"):
                with self.subTest(message=message, button=button):
                    with self.assertRaisesRegex(UserError, message):
                        getattr(usd_invoice | other_invoice, button)()

    def test_igtf_is_always_indexed(self):
        """The IGTF never uses the invoice rate: with the company not indexed, the IGTF of
        paying a USD invoice in EUR is converted at the payment date."""
        self.company.indexed_default = False
        self.company.igtf_percentage = 3.0
        self._set_rate(self.currency_eur, self.payment_date, 60.0)
        invoice = self._create_document(self.currency_usd, 100.0)
        utils = self.env["l10n_ve_igtf.utils"]
        due_eur = self.currency_usd._convert(
            invoice.amount_residual, self.currency_eur, self.company, self.payment_date,
        )
        cap, charged = invoice._igtf_cap_state()
        self.assertGreater(cap - charged, 0.0)

        igtf = utils.igtf_for_principal(
            invoice, due_eur, self.currency_eur, self.payment_date, company=self.company,
        )
        at_payment_date = self.currency_usd._convert(cap - charged, self.currency_eur, self.company, self.payment_date)
        at_invoice_date = self.currency_usd._convert(cap - charged, self.currency_eur, self.company, self.invoice_date)
        self.assertNotAlmostEqual(at_payment_date, at_invoice_date, places=2)
        self.assertAlmostEqual(igtf, at_payment_date, places=2)

    def _payment_residual_of(self, payment):
        lines = payment.move_id.line_ids.filtered(
            lambda l: l.account_id.account_type in ("asset_receivable", "liability_payable")
        )
        return sum(lines.mapped("amount_residual"))
