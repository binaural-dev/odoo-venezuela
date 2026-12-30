import re
from datetime import datetime, time, timedelta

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

    def _emit(self, retention, moment=datetime(2026, 10, 21, 15, 30, 5)):
        retention.write({"state": "emitted", "confirmation_datetime": moment})
        return retention

    def test_datetime_uses_caracas_when_company_has_no_timezone(self):
        self.company.partner_id.tz = False
        retention = self._emit(self._create_iva_retention())
        self.assertEqual(
            retention._get_confirmation_datetime_display(), "21/10/2026 11:30:05"
        )

    def test_datetime_ignores_the_timezone_of_the_user_who_prints(self):
        self.company.partner_id.tz = "America/Caracas"
        retention = self._emit(self._create_iva_retention())
        for user_tz in ("Europe/Madrid", "Asia/Tokyo", "America/New_York"):
            with self.subTest(user_tz=user_tz):
                self.assertEqual(
                    retention.with_context(tz=user_tz)._get_confirmation_datetime_display(),
                    "21/10/2026 11:30:05",
                )

    def test_datetime_follows_the_company_timezone(self):
        self.company.partner_id.tz = "Europe/Madrid"
        retention = self._emit(self._create_iva_retention())
        self.assertEqual(
            retention._get_confirmation_datetime_display(), "21/10/2026 17:30:05"
        )

    def test_datetime_keeps_the_confirmation_day(self):
        # 02:30 UTC on the 22nd is still the 21st at night in Caracas.
        self.company.partner_id.tz = False
        retention = self._emit(
            self._create_iva_retention(), datetime(2026, 12, 22, 2, 30, 5)
        )
        self.assertEqual(
            retention._get_confirmation_datetime_display(), "21/12/2026 22:30:05"
        )

    def test_draft_does_not_show_time(self):
        retention = self._create_iva_retention()
        retention.write({
            "confirmation_datetime": datetime(2026, 10, 21, 15, 30, 5),
        })
        self.assertEqual(retention.state, "draft")
        self.assertEqual(retention._get_confirmation_datetime_display(), "")

    def test_draft_and_legacy_have_no_time(self):
        retention = self._create_iva_retention()
        self.assertFalse(retention.confirmation_datetime)
        self.assertEqual(retention._get_confirmation_datetime_display(), "")

    def test_confirmation_sets_datetime_and_copy_resets_it(self):
        invoice = self._create_invoice_reten_iva(
            amount=200, partner=self.partner_pnr_75,
            out_invoice="out_invoice", journal=self.sale_journal,
        )
        self._prepare_invoice_for_retention(invoice)
        invoice.generate_iva_retention = True
        invoice.with_context(move_action_post_alert=True).action_post()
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
        self.assertTrue(retention._get_confirmation_datetime_display())
        self.assertFalse(retention.copy().confirmation_datetime)

        # Back to draft clears the time; confirming again stamps a new one.
        retention.action_cancel()
        self.assertEqual(retention._get_confirmation_datetime_display(), "")
        retention.action_draft()
        self.assertEqual(retention.state, "draft")
        self.assertFalse(retention.confirmation_datetime)
        self.assertEqual(retention._get_confirmation_datetime_display(), "")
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

    def _create_retention(self, type_retention, date):
        move = self._create_invoice_reten_iva(
            200, self.partner_pnr_75, "in_invoice", self.purchase_journal,
        )
        return self.env["account.retention"].create({
            "type_retention": type_retention,
            "type": "in_invoice",
            "company_id": self.company.id,
            "partner_id": self.partner_pnr_75.id,
            "date": date,
            "date_accounting": date,
            "retention_line_ids": [(0, 0, {
                "move_id": move.id,
                "invoice_amount": 200.0,
                "retention_amount": 10.0,
            })],
        })

    def test_vouchers_print_confirmation_datetime_on_its_own_line(self):
        """Printed date and confirmation moment are different things: a
        retention dated today and confirmed days later must not print
        "<date> <time>" together."""
        self.company.partner_id.tz = False
        today = fields.Date.today()
        moment = datetime.combine(today + timedelta(days=6), time(15, 30, 5))
        expected = (moment - timedelta(hours=4)).strftime("%d/%m/%Y 11:30:05")
        printed_date = today.strftime("%d/%m/%Y")
        for type_retention in ("iva", "islr", "municipal"):
            with self.subTest(type_retention=type_retention):
                retention = self._create_retention(type_retention, today)
                retention.write({"state": "emitted"})
                self.assertNotRegex(
                    self._render_voucher(retention).upper(),
                    r"FECHA Y HORA DE CONFIRMACI.N",
                )
                retention.confirmation_datetime = moment
                # Another user timezone must not change what is printed.
                html = self._render_voucher(retention.with_context(tz="Asia/Tokyo"))
                self.assertIn(expected, html)
                self.assertRegex(html.upper(), r"FECHA Y HORA DE CONFIRMACI.N")
                # The value never breaks across lines (date above, time below).
                self.assertRegex(
                    html,
                    r'white-space:\s*nowrap;?"[^>]*>\s*' + re.escape(expected),
                )
                self.assertNotIn(f"{printed_date} 11:30:05", html)
                self.assertNotIn(f"{printed_date}&#160;11:30:05", html)
