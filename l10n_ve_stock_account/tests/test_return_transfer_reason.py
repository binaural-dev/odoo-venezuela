# -*- coding: utf-8 -*-
from odoo.tests import tagged

from .common import StockAccountTestCommon


@tagged("post_install", "-at_install", "test_return_transfer_reason")
class TestReturnTransferReason(StockAccountTestCommon):
    """Las devoluciones nacen con is_return, motivo «Otras causas» y texto
    «Devolución» (tarea 87711)."""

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
        # Fuerza el recalculo de los motivos permitidos.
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

    def test_06_dispatch_guide_rules(self):
        # Devolucion de cliente (entrada): no es guia ni consume numero.
        delivery = self._delivery_from_sale(self.product, 10)
        customer_return = self._make_return(delivery, {self.product: 5})
        self.assertFalse(customer_return.is_dispatch_guide)
        self._validate_picking(customer_return)
        self.assertFalse(customer_return.guide_number)

        # Devolucion a proveedor (salida): es guia.
        supplier_return = self._supplier_return()
        self.assertTrue(supplier_return.is_dispatch_guide)

        # Con datos de transporte obligatorios exige conductor y vehiculo.
        self.company.transport_data_required = True
        self.assertTrue(supplier_return._must_check_transport_data())
        self.assertFalse(customer_return._must_check_transport_data())

    def test_07_exchange_does_not_get_wizard_defaults(self):
        receipt = self._make_receipt(self.product, 10)
        wizard = self.env["stock.return.picking"].with_context(
            active_id=receipt.id, active_model="stock.picking"
        ).create({})
        # El cambio usa _prepare_picking_default_values_based_on: no lleva
        # los valores por defecto de la devolucion del asistente.
        vals = wizard._prepare_picking_default_values_based_on(receipt)
        self.assertNotIn("is_return", vals)
        self.assertNotIn("transfer_reason_id", vals)
        self.assertNotIn("other_causes_transfer_reason", vals)
        # La devolucion si los lleva.
        vals = wizard._prepare_picking_default_values()
        self.assertTrue(vals["is_return"])
        self.assertEqual(vals["transfer_reason_id"], self.other_causes.id)
        self.assertEqual(vals["other_causes_transfer_reason"], "Devolución")
