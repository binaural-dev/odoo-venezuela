from unittest.mock import patch

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from .test_withholding_common_VEF import RetentionTestCommon

VOUCHER_NUMBER = "20261200000001"


@tagged("post_install", "-at_install", "retention_skip_payments_hook")
class TestRetentionSkipPaymentsHook(RetentionTestCommon):
    """``_skip_retention_payments`` lets another module (for example, the
    Point of Sale) post a customer IVA retention that was already charged as a
    payment: no residual check against the invoice, no new payments and no
    reconciliation of them. Retentions that do not use it keep the native
    flow."""

    def _customer_retention(self, paid=False):
        invoice = self._create_invoice_reten_iva(
            amount=200, partner=self.partner_pnr_75,
            out_invoice="out_invoice", journal=self.sale_journal,
        )
        self._prepare_invoice_for_retention(invoice)
        invoice.generate_iva_retention = True
        invoice.action_post()
        retention = invoice.retention_iva_line_ids.retention_id.filtered(
            lambda r: r.state != "cancel"
        )
        for line in retention.retention_line_ids:
            line.retention_amount = line.iva_amount * 0.75
            line.foreign_retention_amount = line.foreign_iva_amount * 0.75
        retention.number = VOUCHER_NUMBER if paid else "20261200000002"
        if paid:
            # The invoice is fully paid elsewhere, as the POS does.
            self.env["account.payment.register"].with_context(
                active_ids=invoice.ids, active_model="account.move",
            ).create({
                "amount": invoice.amount_total,
                "payment_date": fields.Date.today(),
                "journal_id": self.bank_journal_sub.id,
            }).action_create_payments()
            self.assertIn(invoice.payment_state, ("paid", "in_payment"))
        return invoice, retention

    def _skip_for(self, retentions):
        Retention = type(self.env["account.retention"])
        return patch.object(
            Retention,
            "_skip_retention_payments",
            lambda retention: retention in retentions,
        )

    def test_01_default_is_false(self):
        _invoice, retention = self._customer_retention()
        self.assertFalse(retention._skip_retention_payments())

    def test_02_paid_invoice_is_rejected_without_the_hook(self):
        _invoice, retention = self._customer_retention(paid=True)
        result = retention.action_post()
        self.assertIsInstance(result, dict)
        self.assertEqual(result.get("tag"), "display_notification")
        self.assertEqual(retention.state, "draft")

    def test_03_skipped_retention_posts_without_payments(self):
        invoice, retention = self._customer_retention(paid=True)
        payments_before = self.env["account.payment"].search_count([])
        with self._skip_for(retention):
            retention.action_post()
        self.assertEqual(retention.state, "emitted")
        self.assertFalse(retention.payment_ids)
        self.assertEqual(self.env["account.payment"].search_count([]), payments_before)
        self.assertEqual(invoice.iva_voucher_number, VOUCHER_NUMBER)

    def test_04_skipped_retention_keeps_the_other_checks(self):
        """Skipping payments does not skip the voucher number check."""
        _invoice, retention = self._customer_retention(paid=True)
        retention.number = False
        with self._skip_for(retention), self.assertRaises(UserError):
            retention.action_post()
        self.assertEqual(retention.state, "draft")

    def test_05_mixed_batch(self):
        """In one batch, the skipped retention gets no payment and the other
        one keeps the native flow (payment created and reconciled)."""
        _paid_invoice, skipped = self._customer_retention(paid=True)
        invoice, native = self._customer_retention()
        with self._skip_for(skipped):
            (skipped | native).action_post()
        self.assertEqual(skipped.state, "emitted")
        self.assertEqual(native.state, "emitted")
        self.assertFalse(skipped.payment_ids)
        self.assertTrue(native.payment_ids)
        self.assertEqual(native.payment_ids.state, "paid")
        self.assertTrue(
            invoice.currency_id.compare_amounts(
                invoice.amount_residual,
                invoice.amount_total - sum(native.retention_line_ids.mapped("retention_amount")),
            )
            == 0
        )
