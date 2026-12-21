from datetime import datetime

from odoo import fields
from odoo.tests import tagged

from .test_withholding_common_VEF import RetentionTestCommon


@tagged("post_install", "-at_install", "retention_confirmation_time")
class TestRetentionConfirmationTime(RetentionTestCommon):
    """Retention vouchers print the confirmation time (ticket #17117, INC-46)."""

    def _create_iva_retention(self):
        inv = self._create_invoice_reten_iva(
            200, self.partner_pnr_75, "in_invoice", self.purchase_journal,
        )
        return self.env["account.retention"].create({
            "type_retention": "iva",
            "type": "in_invoice",
            "company_id": self.company.id,
            "partner_id": self.partner_pnr_75.id,
            "date": fields.Date.today(),
            "date_accounting": fields.Date.today(),
            "retention_line_ids": [(0, 0, {
                "move_id": inv.id,
                "invoice_amount": 200.0,
                "retention_amount": 10.0,
            })],
        })

    def test_time_is_shown_in_caracas_timezone(self):
        retention = self._create_iva_retention()
        retention.write({
            "state": "emitted",
            "confirmation_datetime": datetime(2026, 10, 21, 15, 30, 5),
        })
        caracas = retention.with_context(tz="America/Caracas")
        self.assertEqual(caracas._get_confirmation_time_display(), "11:30:05")
        # Another timezone must give another time: it follows the context tz.
        madrid = retention.with_context(tz="Europe/Madrid")
        self.assertEqual(madrid._get_confirmation_time_display(), "17:30:05")

    def test_draft_does_not_show_time(self):
        retention = self._create_iva_retention()
        retention.write({
            "confirmation_datetime": datetime(2026, 10, 21, 15, 30, 5),
        })
        self.assertEqual(retention.state, "draft")
        self.assertEqual(retention._get_confirmation_time_display(), "")

    def test_draft_and_legacy_have_no_time(self):
        retention = self._create_iva_retention()
        self.assertFalse(retention.confirmation_datetime)
        self.assertEqual(retention._get_confirmation_time_display(), "")

    def test_confirmation_sets_datetime_and_copy_resets_it(self):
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
        self.assertFalse(retention.confirmation_datetime)
        for line in retention.retention_line_ids:
            line.retention_amount = line.iva_amount * 0.75
            line.foreign_retention_amount = line.foreign_iva_amount * 0.75
        retention.number = "20261100001234"
        retention.action_post()
        self.assertEqual(retention.state, "emitted")
        self.assertTrue(retention.confirmation_datetime)
        self.assertTrue(retention._get_confirmation_time_display())
        self.assertFalse(retention.copy().confirmation_datetime)

        # Back to draft clears the time; confirming again stamps a new one.
        retention.action_cancel()
        self.assertEqual(retention._get_confirmation_time_display(), "")
        retention.action_draft()
        self.assertEqual(retention.state, "draft")
        self.assertFalse(retention.confirmation_datetime)
        self.assertEqual(retention._get_confirmation_time_display(), "")
        retention.action_post()
        self.assertEqual(retention.state, "emitted")
        self.assertTrue(retention.confirmation_datetime)

    def _render_voucher(self, retention):
        html = self.env["ir.actions.report"].with_context(
            tz=retention.env.context.get("tz")
        )._render_qweb_html(
            "l10n_ve_payment_extension.retention_voucher_template", retention.ids
        )[0]
        return html.decode() if isinstance(html, bytes) else html

    def test_vouchers_print_confirmation_time(self):
        for type_retention in ("iva", "islr", "municipal"):
            with self.subTest(type_retention=type_retention):
                move = self._create_invoice_reten_iva(
                    200, self.partner_pnr_75, "in_invoice", self.purchase_journal,
                )
                retention = self.env["account.retention"].create({
                    "type_retention": type_retention,
                    "type": "in_invoice",
                    "company_id": self.company.id,
                    "partner_id": self.partner_pnr_75.id,
                    "date": fields.Date.today(),
                    "date_accounting": fields.Date.today(),
                    "retention_line_ids": [(0, 0, {
                        "move_id": move.id,
                        "invoice_amount": 200.0,
                        "retention_amount": 10.0,
                    })],
                })
                retention.write({"state": "emitted"})
                self.assertNotIn("11:30:05", self._render_voucher(retention))
                retention.confirmation_datetime = datetime(2026, 10, 21, 15, 30, 5)
                self.assertIn(
                    "11:30:05", self._render_voucher(retention.with_context(tz="America/Caracas"))
                )
