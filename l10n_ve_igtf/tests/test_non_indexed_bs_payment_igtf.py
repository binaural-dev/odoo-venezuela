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

        pay_form = self._open_payment_form(invoices, self.currency_vef)
        pay_form.group_payment = False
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

    def _payment_residual_of(self, payment):
        lines = payment.move_id.line_ids.filtered(
            lambda l: l.account_id.account_type in ("asset_receivable", "liability_payable")
        )
        return sum(lines.mapped("amount_residual"))
