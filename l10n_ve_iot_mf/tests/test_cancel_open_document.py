# -*- coding: utf-8 -*-
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install", "l10n_ve_iot_mf")
class TestCancelOpenDocument(TransactionCase):
    """Ticket 16908: when the printer is left with a fiscal document open,
    "Cancel Open Document" sends "7" through the IoT. The cancellation
    consumes a fiscal number that Odoo does not register by itself, so
    log_cancelled_document must leave on the device chatter everything needed
    to register it manually."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        box = cls.env["iot.box"].create({"name": "SFCAJA2", "identifier": "00:11:22:33:44:55"})
        cls.device = cls.env["iot.device"].create(
            {
                "iot_id": box.id,
                "name": "Z7C7012844 - Fiscal Printer HKA",
                "identifier": "COM4",
                "type": "fiscal_data_module",
                "serial_machine": "Z7C7012844",
            }
        )

    def _last_note(self):
        return self.device.message_ids.sorted("id")[-1]

    def test_01_note_keeps_numbers_and_manual_registration_warning(self):
        response = {
            "valid": True,
            "cancelled": True,
            "message": "Documento fiscal anulado.",
            "data": {
                "status_before": {"code": "5", "msg": "En modo fiscal y emisión de documentos fiscales."},
                "status_after": {"code": "4", "msg": "En modo fiscal y en espera."},
                "serial_machine": "Z7C7012844",
                "report_z": 1600,
                "last_invoice_number_before": 14005,
                "last_invoice_number": 14006,
                "last_credit_note_number_before": 120,
                "last_credit_note_number": 120,
            },
        }
        self.assertTrue(self.device.log_cancelled_document(response))

        body = str(self._last_note().body)
        self.assertIn("Z7C7012844", body)
        self.assertIn("1600", body)
        self.assertIn("14005 → 14006", body, "The consumed invoice number must be traceable")
        self.assertIn("120", body)
        self.assertNotIn("120 → 120", body, "An unchanged counter is shown once")
        self.assertIn("NOT registered in Odoo", body)

    def test_02_values_from_the_printer_are_escaped(self):
        # The status text comes from the IoT box: it must not inject HTML.
        self.device.log_cancelled_document(
            {
                "cancelled": True,
                "data": {"status_before": {"msg": "<script>alert(1)</script>"}},
            }
        )
        body = str(self._last_note().body)
        self.assertNotIn("<script>", body)
        self.assertIn("&lt;script&gt;", body)

    def test_03_missing_data_falls_back_to_device_serial(self):
        self.device.log_cancelled_document({"cancelled": True})
        body = str(self._last_note().body)
        self.assertIn("Z7C7012844", body)
