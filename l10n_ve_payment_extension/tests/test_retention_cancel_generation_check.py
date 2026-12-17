from lxml import etree

from odoo.tests import tagged

from .test_withholding_common_VEF import RetentionTestCommon


@tagged("post_install", "-at_install", "retention_cancel_generation_check")
class TestRetentionCancelGenerationCheck(RetentionTestCommon):
    """Cancelling a retention unchecks the invoice box that generated it, and the invoice warns
    about IVA retentions still to approve."""

    def _post_supplier_invoice_with_iva(self):
        invoice = self._create_invoice_reten_iva(
            amount=200, partner=self.partner_pnr_75,
            out_invoice="in_invoice", journal=self.purchase_journal,
        )
        self._prepare_invoice_for_retention(invoice)
        invoice.generate_iva_retention = True
        invoice.action_post()
        return invoice

    def _post_customer_invoice_with_iva(self):
        invoice = self._create_invoice_reten_iva(
            amount=1000.0, partner=self.partner_pnr_100,
            out_invoice="out_invoice", journal=self.sale_journal,
        )
        invoice.generate_iva_retention = True
        invoice.with_context(move_action_post_alert=True).action_post()
        return invoice

    def test_cancel_supplier_iva_retention_unchecks_invoice(self):
        invoice = self._post_supplier_invoice_with_iva()
        retention = invoice.retention_iva_line_ids.retention_id
        self.assertEqual(retention.state, "emitted")

        retention.action_cancel()

        self.assertEqual(retention.state, "cancel")
        self.assertFalse(invoice.generate_iva_retention)
        self.assertFalse(invoice.iva_voucher_number)

    def test_cancel_customer_draft_iva_retention_unchecks_invoice(self):
        invoice = self._post_customer_invoice_with_iva()
        retention = invoice.retention_iva_line_ids.retention_id
        self.assertEqual(retention.state, "draft")

        retention.action_cancel()

        self.assertFalse(invoice.generate_iva_retention)

    def test_cancel_islr_retention_unchecks_invoice(self):
        invoice = self._create_invoice_islr(
            amount=500, partner=self.partner_pnr_75,
            out_invoice="in_invoice", journal=self.purchase_journal,
        )
        self._prepare_invoice_for_retention(invoice)
        invoice.generate_islr_retention = True
        invoice.action_post()
        retention = invoice.retention_islr_line_ids.retention_id
        self.assertTrue(retention)

        retention.action_cancel()

        self.assertFalse(invoice.generate_islr_retention)
        self.assertFalse(invoice.islr_voucher_number)

    def test_cancel_iva_retention_keeps_islr_check(self):
        invoice = self._create_invoice_islr_iva(
            amount=500, partner=self.partner_pnr_75,
            out_invoice="in_invoice", journal=self.purchase_journal,
        )
        self._prepare_invoice_for_retention(invoice)
        invoice.write({"generate_iva_retention": True, "generate_islr_retention": True})
        invoice.action_post()

        invoice.retention_iva_line_ids.retention_id.action_cancel()

        self.assertFalse(invoice.generate_iva_retention)
        self.assertTrue(invoice.generate_islr_retention)

    def test_other_active_retention_keeps_check(self):
        invoice = self._post_supplier_invoice_with_iva()
        retention = invoice.retention_iva_line_ids.retention_id
        other = retention.copy({"retention_line_ids": False})
        self.env["account.retention.line"].create({
            "retention_id": other.id,
            "move_id": invoice.id,
            "name": "IVA Retention Line",
        })
        self.assertNotEqual(other.state, "cancel")

        retention._uncheck_invoice_retention_generation()
        self.assertTrue(invoice.generate_iva_retention)

        other.state = "cancel"
        retention._uncheck_invoice_retention_generation()
        self.assertFalse(invoice.generate_iva_retention)

    def test_iva_to_approve_warning(self):
        invoice = self._post_customer_invoice_with_iva()
        self.assertEqual(invoice.count_iva_retention, 1)
        self.assertFalse(invoice.has_emited_iva_retention)

        arch = self.env["account.move"].get_views([(False, "form")])["views"]["form"]["arch"]
        warning = etree.fromstring(arch).xpath("//div[@name='iva_retention_to_approve_warning']")
        self.assertEqual(len(warning), 1)
        self.assertEqual(
            warning[0].get("invisible"), "count_iva_retention == 0 or has_emited_iva_retention"
        )
        self.assertIn("IVA retentions to approve", warning[0].text)
