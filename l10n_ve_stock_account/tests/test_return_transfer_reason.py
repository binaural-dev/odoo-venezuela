# -*- coding: utf-8 -*-
from odoo.tests import tagged

from .common import StockAccountTestCommon


@tagged("post_install", "-at_install", "test_return_transfer_reason")
class TestReturnTransferReason(StockAccountTestCommon):
    """Returns are created with is_return, the 'Other causes' reason and the
    text «Devolución»."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.other_causes = cls.env.ref("l10n_ve_stock_account.transfer_reason_other_causes")
        cls.self_consumption = cls.env.ref("l10n_ve_stock_account.transfer_reason_self_consumption")
        cls.product = cls._return_product()

    def _assert_return_defaults(self, picking):
        self.assertTrue(picking.is_return)
        self.assertEqual(picking.transfer_reason_id, self.other_causes)
        self.assertEqual(picking.other_causes_transfer_reason, "Devolución")

    def _supplier_return(self):
        receipt = self._make_receipt(self.product, 10)
        return self._make_return(receipt, {self.product: 4})

    def test_01_return_to_supplier(self):
        returned = self._supplier_return()
        self.assertEqual(returned.operation_code, "outgoing")
        self._assert_return_defaults(returned)
        self.assertIn(self.other_causes, returned.allowed_reason_ids)
        self.assertNotEqual(returned.transfer_reason_id, self.self_consumption)

    def test_02_return_from_customer(self):
        delivery = self._delivery_from_sale(self.product, 10)
        returned = self._make_return(delivery, {self.product: 5})
        self.assertEqual(returned.operation_code, "incoming")
        self._assert_return_defaults(returned)

    def test_03_reason_is_editable(self):
        returned = self._supplier_return()
        returned.transfer_reason_id = self.self_consumption
        returned.write({"location_dest_id": returned.location_dest_id.id})
        self._validate_picking(returned)
        self.assertEqual(returned.transfer_reason_id, self.self_consumption)

    def test_04_return_of_a_customer_return_keeps_other_causes(self):
        delivery = self._delivery_from_sale(self.product, 10)
        customer_return = self._make_return(delivery, {self.product: 5})
        self._validate_picking(customer_return)
        second = self._make_return(customer_return, {self.product: 2})
        self.assertEqual(second.operation_code, "outgoing")
        self.assertEqual(second.transfer_reason_id, self.other_causes)
        self.assertTrue(second.is_return)

    def test_05_printed_guide_shows_other_causes_text(self):
        report = self.env.ref("l10n_ve_stock_account.action_dispatch_guide")
        returned = self._supplier_return()
        html, _ = report._render_qweb_html(report.report_name, returned.ids)
        self.assertIn("Otras causas: Devolución", html.decode())

        returned.transfer_reason_id = self.self_consumption
        html, _ = report._render_qweb_html(report.report_name, returned.ids)
        self.assertNotIn("Otras causas: Devolución", html.decode())
        self.assertNotIn("Autoconsumo:", html.decode())

    def test_06_returns_are_not_dispatch_guides(self):
        delivery = self._delivery_from_sale(self.product, 10)
        customer_return = self._make_return(delivery, {self.product: 5})
        self.assertFalse(customer_return.is_dispatch_guide)
        self._validate_picking(customer_return)
        self.assertFalse(customer_return.guide_number)

        supplier_return = self._supplier_return()
        self.assertFalse(supplier_return.is_dispatch_guide)
        self._validate_picking(supplier_return)
        self.assertFalse(supplier_return.guide_number)
        self.assertFalse(supplier_return.match_guide_dispatch_domain)
        self.assertFalse(supplier_return.dispatch_guide_controls)

        self.company.transport_data_required = True
        self.assertFalse(supplier_return._must_check_transport_data())
        self.assertFalse(customer_return._must_check_transport_data())

    def test_06b_other_causes_outside_a_return_still_is_a_guide(self):
        picking = self._supplier_return()
        self.assertFalse(picking.is_dispatch_guide)
        picking.is_return = False
        self.assertEqual(picking.transfer_reason_id, self.other_causes)
        self.assertTrue(picking.is_dispatch_guide)

    def test_06c_guide_labels_the_supplier_of_a_supplier_return(self):
        report = self.env.ref("l10n_ve_stock_account.action_dispatch_guide")
        supplier_return = self._supplier_return()
        html, _ = report._render_qweb_html(report.report_name, supplier_return.ids)
        self.assertIn("Proveedor:", html.decode())
        self.assertNotIn("Cliente:", html.decode())

    def test_06d_notice_only_for_dispatch_guides(self):
        """The notice is a banner of the dispatch guides, not a fixed `confirm`
        of the validate buttons."""
        arch = self.env["stock.picking"].get_view(
            self.env.ref("stock.view_picking_form").id, "form"
        )["arch"]
        validate_buttons = [chunk for chunk in arch.split("<button") if 'name="button_validate"' in chunk]
        self.assertTrue(validate_buttons)
        self.assertFalse([chunk for chunk in validate_buttons if "confirm=" in chunk.split(">")[0]])
        self.assertIn("dispatch_guide_number_notice", arch)
        self.assertIn("not is_dispatch_guide", arch.split("dispatch_guide_number_notice")[1].split(">")[0])

    def test_07_exchange_does_not_get_wizard_defaults(self):
        receipt = self._make_receipt(self.product, 10)
        returned = self._make_return(receipt, {self.product: 4})
        vals = returned.with_context(
            l10n_ve_is_exchange=True
        )._prepare_return_picking_default_values()
        self.assertNotIn("is_return", vals)
        self.assertNotIn("transfer_reason_id", vals)
        self.assertNotIn("other_causes_transfer_reason", vals)

        vals = receipt._prepare_return_picking_default_values()
        self.assertTrue(vals["is_return"])
        self.assertEqual(vals["transfer_reason_id"], self.other_causes.id)
        self.assertEqual(vals["other_causes_transfer_reason"], "Devolución")

    def test_08_exchange_of_a_receipt(self):
        returned = self._supplier_return()
        self._validate_picking(returned)
        action = returned.action_exchange()
        self.assertNotIn("l10n_ve_is_exchange", action["context"])
        exchange = self.env["stock.picking"].browse(action["res_id"])
        self.assertEqual(exchange.operation_code, "incoming")
        self.assertEqual(exchange.return_id, returned)
        self.assertTrue(exchange.is_return)
        self.assertFalse(exchange.other_causes_transfer_reason)

    def test_09_exchange_of_a_delivery_is_a_regular_delivery(self):
        """The reason is assigned by the compute of the allowed reasons, which
        stays pending until the flush at the end of the request."""
        delivery = self._delivery_from_sale(self.product, 10)
        delivery.sale_id.document = "dispatch_guide"
        returned = self._make_return(delivery, {self.product: 5})
        self._validate_picking(returned)
        action = returned.action_exchange()
        self.env.flush_all()
        exchange = self.env["stock.picking"].browse(action["res_id"])
        self.assertEqual(exchange.operation_code, "outgoing")
        self.assertFalse(exchange.is_return)
        self.assertEqual(
            exchange.transfer_reason_id,
            self.env.ref("l10n_ve_stock_account.transfer_reason_sale"),
        )
        self.assertFalse(exchange.other_causes_transfer_reason)
        self.assertTrue(exchange.is_dispatch_guide)
