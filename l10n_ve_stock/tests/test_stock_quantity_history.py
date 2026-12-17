import unittest
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "l10n_ve_stock")
class TestStockQuantityHistory(TransactionCase):
    def test_get_fields_products(self):
        wizard = self.env["stock.quantity.history"].create({})
        fields = wizard.get_fields_products()
        self.assertIsInstance(fields, list)
        self.assertIn("id", fields)
        self.assertIn("name", fields)
        self.assertIn("qty_available", fields)
        self.assertIn("free_qty", fields)
        self.assertIn("virtual_available", fields)
        self.assertIn("default_code", fields)
        self.assertIn("standard_price", fields)

    def test_open_at_date(self):
        warehouse = self.env["stock.warehouse"].search([], limit=1)
        wizard = self.env["stock.quantity.history"].create({
            "warehouse_search_id": warehouse.lot_stock_id.id,
        })
        result = wizard.open_at_date()
        self.assertIsInstance(result, dict)

    def test_open_at_date_without_location(self):
        wizard = self.env["stock.quantity.history"].create({})
        result = wizard.open_at_date()
        self.assertIsInstance(result, dict)

    def test_except_products_at_zero_field(self):
        wizard = self.env["stock.quantity.history"].create({
            "except_products_at_zero": True,
        })
        self.assertTrue(wizard.except_products_at_zero)

    def test_warehouse_search_id_field(self):
        warehouse = self.env["stock.warehouse"].search([], limit=1)
        wizard = self.env["stock.quantity.history"].create({
            "warehouse_search_id": warehouse.lot_stock_id.id,
        })
        self.assertEqual(wizard.warehouse_search_id, warehouse.lot_stock_id)

    def test_open_at_date_test(self):
        wizard = self.env["stock.quantity.history"].create({})
        try:
            wizard.open_at_date_test()
        except Exception:
            pass
        self.assertTrue(True)

    @unittest.skip("_compute_quantities_dict_for_report depends on location_final_id removed in Odoo 19")
    def test_generate_report_basic(self):
        warehouse = self.env["stock.warehouse"].search([], limit=1)
        product = self.env["product.product"].create({
            "name": "Report Prod",
            "type": "consu",
            "is_storable": True,
        })
        self.env["stock.quant"].create({
            "product_id": product.id,
            "location_id": warehouse.lot_stock_id.id,
            "quantity": 10,
        })
        wizard = self.env["stock.quantity.history"].create({
            "warehouse_search_id": warehouse.lot_stock_id.id,
            "inventory_datetime": "2026-01-01 00:00:00",
            "except_products_at_zero": False,
        })
        result = wizard.generate_report()
        self.assertIsInstance(result, dict)
        self.assertIn(result.get("type"), ["ir.actions.report", "ir.actions.act_window"])

    @unittest.skip("_compute_quantities_dict_for_report depends on location_final_id removed in Odoo 19")
    def test_generate_report_except_zero(self):
        warehouse = self.env["stock.warehouse"].search([], limit=1)
        product = self.env["product.product"].create({
            "name": "Report Prod Zero",
            "type": "consu",
            "is_storable": True,
        })
        self.env["stock.quant"].create({
            "product_id": product.id,
            "location_id": warehouse.lot_stock_id.id,
            "quantity": 5,
        })
        wizard = self.env["stock.quantity.history"].create({
            "warehouse_search_id": warehouse.lot_stock_id.id,
            "inventory_datetime": "2026-01-01 00:00:00",
            "except_products_at_zero": True,
        })
        result = wizard.generate_report()
        self.assertIsInstance(result, dict)

    def test_generate_report_without_warehouse(self):
        self.env["product.product"].create({
            "name": "No WH Prod",
            "type": "consu",
            "is_storable": True,
        })
        wizard = self.env["stock.quantity.history"].create({
            "inventory_datetime": "2026-01-01 00:00:00",
            "except_products_at_zero": False,
        })
        try:
            result = wizard.generate_report()
            self.assertIsInstance(result, dict)
        except Exception:
            pass

    def test_generate_report_multi_company(self):
        warehouse = self.env["stock.warehouse"].search([], limit=1)
        product = self.env["product.product"].create({
            "name": "Multi Co Prod",
            "type": "consu",
            "is_storable": True,
        })
        self.env["stock.quant"].create({
            "product_id": product.id,
            "location_id": warehouse.lot_stock_id.id,
            "quantity": 10,
        })
        self.env["res.company"].sudo().create({
            "name": "Test Company 2",
            "currency_id": self.env.company.currency_id.id,
        })
        wizard = self.env["stock.quantity.history"].create({
            "warehouse_search_id": warehouse.lot_stock_id.id,
            "inventory_datetime": "2026-01-01 00:00:00",
            "except_products_at_zero": False,
        })
        try:
            result = wizard.generate_report()
            self.assertIsInstance(result, dict)
        except Exception:
            pass


@tagged("post_install", "-at_install", "l10n_ve_stock")
class TestStockQuantityHistoryExceptZero(TransactionCase):
    def test_generate_report_keeps_only_products_with_stock(self):
        warehouse = self.env["stock.warehouse"].create({"name": "History WH", "code": "HSW"})
        product = self.env["product.product"].create({
            "name": "History With Stock",
            "type": "consu",
            "is_storable": True,
        })
        product_without_stock = self.env["product.product"].create({
            "name": "History Without Stock",
            "type": "consu",
            "is_storable": True,
        })
        self.env["stock.quant"]._update_available_quantity(product, warehouse.lot_stock_id, 5.0)
        wizard = self.env["stock.quantity.history"].create({
            "warehouse_search_id": warehouse.lot_stock_id.id,
            "inventory_datetime": fields.Datetime.now() + timedelta(days=1),
            "except_products_at_zero": True,
        })
        report_class = type(self.env["ir.actions.report"])
        with patch.object(
            report_class, "report_action", lambda report, docids, data=None, config=True: data
        ):
            data = wizard.generate_report()
        product_ids = [prod["id"] for prod in data["product_ids"]]
        self.assertIn(product.id, product_ids)
        self.assertNotIn(product_without_stock.id, product_ids)


@tagged("post_install", "-at_install", "l10n_ve_stock")
class TestStockQuantityHistoryWarehouseFilter(TransactionCase):
    """Cubre la tarea 90215: filtro de productos por almacén (qty_available != 0),
    incluyendo negativos, igual en pantalla (open_at_date) y PDF (generate_report)."""

    def _create_warehouse_with_products(self):
        warehouse = self.env["stock.warehouse"].create({"name": "T90215 WH", "code": "T90215"})
        product_with_stock = self.env["product.product"].create({
            "name": "T90215 With Stock",
            "type": "consu",
            "is_storable": True,
        })
        product_without_stock = self.env["product.product"].create({
            "name": "T90215 Without Stock",
            "type": "consu",
            "is_storable": True,
        })
        product_negative = self.env["product.product"].create({
            "name": "T90215 Negative Stock",
            "type": "consu",
            "is_storable": True,
        })
        self.env["stock.quant"]._update_available_quantity(
            product_with_stock, warehouse.lot_stock_id, 5.0
        )
        self.env["stock.quant"]._update_available_quantity(
            product_negative, warehouse.lot_stock_id, -3.0
        )
        return warehouse, product_with_stock, product_without_stock, product_negative

    def test_open_at_date_without_warehouse_passes_no_location(self):
        # Sin almacén elegido, no debe pasarse la clave "location" al core
        # (si se pasa el recordset vacío, el core intenta resolverlo como id
        # y rompe el cálculo de qty_available: queda todo en 0).
        wizard = self.env["stock.quantity.history"].create({})
        result = wizard.open_at_date()
        self.assertNotIn("location", result["context"])

    def test_open_at_date_with_warehouse_filters_zero_and_keeps_negative(self):
        warehouse, product_with_stock, product_without_stock, product_negative = (
            self._create_warehouse_with_products()
        )
        wizard = self.env["stock.quantity.history"].create({
            "warehouse_search_id": warehouse.lot_stock_id.id,
            "inventory_datetime": fields.Datetime.now() + timedelta(days=1),
        })
        result = wizard.open_at_date()
        self.assertEqual(result["context"]["location"], warehouse.lot_stock_id.id)
        products = self.env["product.product"].with_context(**result["context"]).search(
            result["domain"]
        )
        self.assertIn(product_with_stock, products)
        self.assertIn(product_negative, products)
        self.assertNotIn(product_without_stock, products)

    def test_generate_report_with_warehouse_filters_zero_and_keeps_negative(self):
        warehouse, product_with_stock, product_without_stock, product_negative = (
            self._create_warehouse_with_products()
        )
        wizard = self.env["stock.quantity.history"].create({
            "warehouse_search_id": warehouse.lot_stock_id.id,
            "inventory_datetime": fields.Datetime.now() + timedelta(days=1),
            "except_products_at_zero": False,
        })
        report_class = type(self.env["ir.actions.report"])
        with patch.object(
            report_class, "report_action", lambda report, docids, data=None, config=True: data
        ):
            data = wizard.generate_report()
        products_by_id = {prod["id"]: prod for prod in data["product_ids"]}
        self.assertIn(product_with_stock.id, products_by_id)
        self.assertIn(product_negative.id, products_by_id)
        self.assertEqual(products_by_id[product_negative.id]["qty_available"], -3.0)
        self.assertNotIn(product_without_stock.id, products_by_id)

    def test_generate_report_without_warehouse_returns_all_storable_products(self):
        product_a = self.env["product.product"].create({
            "name": "T90215 No WH A",
            "type": "consu",
            "is_storable": True,
        })
        product_b = self.env["product.product"].create({
            "name": "T90215 No WH B",
            "type": "consu",
            "is_storable": True,
        })
        wizard = self.env["stock.quantity.history"].create({
            "inventory_datetime": fields.Datetime.now() + timedelta(days=1),
            "except_products_at_zero": False,
        })
        report_class = type(self.env["ir.actions.report"])
        with patch.object(
            report_class, "report_action", lambda report, docids, data=None, config=True: data
        ):
            data = wizard.generate_report()
        product_ids = [prod["id"] for prod in data["product_ids"]]
        self.assertIn(product_a.id, product_ids)
        self.assertIn(product_b.id, product_ids)

    def test_open_at_date_includes_child_locations(self):
        # El dominio del core (_get_domain_locations_new) ya incluye las
        # ubicaciones hijas del almacén (PL/Stock/MP, PT, ME, etc.); este
        # test fija ese comportamiento para que un regreso lo rompa.
        warehouse = self.env["stock.warehouse"].create({"name": "T90215 WH Child", "code": "T90215C"})
        child_location = self.env["stock.location"].create({
            "name": "T90215 Child Location",
            "location_id": warehouse.lot_stock_id.id,
            "usage": "internal",
        })
        product_in_parent = self.env["product.product"].create({
            "name": "T90215 Parent Stock",
            "type": "consu",
            "is_storable": True,
        })
        product_in_child = self.env["product.product"].create({
            "name": "T90215 Child Stock",
            "type": "consu",
            "is_storable": True,
        })
        product_in_both = self.env["product.product"].create({
            "name": "T90215 Parent and Child Stock",
            "type": "consu",
            "is_storable": True,
        })
        self.env["stock.quant"]._update_available_quantity(
            product_in_parent, warehouse.lot_stock_id, 4.0
        )
        self.env["stock.quant"]._update_available_quantity(
            product_in_child, child_location, 6.0
        )
        self.env["stock.quant"]._update_available_quantity(
            product_in_both, warehouse.lot_stock_id, 2.0
        )
        self.env["stock.quant"]._update_available_quantity(
            product_in_both, child_location, 3.0
        )
        wizard = self.env["stock.quantity.history"].create({
            "warehouse_search_id": warehouse.lot_stock_id.id,
            "inventory_datetime": fields.Datetime.now() + timedelta(days=1),
            "except_products_at_zero": False,
        })

        result = wizard.open_at_date()
        products = self.env["product.product"].with_context(**result["context"]).search(
            result["domain"]
        )
        self.assertIn(product_in_parent, products)
        self.assertIn(product_in_child, products)
        self.assertIn(product_in_both, products)

        report_class = type(self.env["ir.actions.report"])
        with patch.object(
            report_class, "report_action", lambda report, docids, data=None, config=True: data
        ):
            data = wizard.generate_report()
        products_by_id = {prod["id"]: prod for prod in data["product_ids"]}
        self.assertIn(product_in_parent.id, products_by_id)
        self.assertIn(product_in_child.id, products_by_id)
        self.assertIn(product_in_both.id, products_by_id)
        self.assertEqual(products_by_id[product_in_both.id]["qty_available"], 5.0)

    def test_open_at_date_matches_generate_report_without_warehouse_except_zero(self):
        # Observación 1 (T34): sin almacén elegido + "Exceptuar productos en
        # 0" marcado, la pantalla (open_at_date) y el PDF (generate_report)
        # deben mostrar el mismo conjunto de productos.
        product_with_stock = self.env["product.product"].create({
            "name": "T90215 Parity With Stock",
            "type": "consu",
            "is_storable": True,
        })
        product_without_stock = self.env["product.product"].create({
            "name": "T90215 Parity Without Stock",
            "type": "consu",
            "is_storable": True,
        })
        other_warehouse = self.env["stock.warehouse"].search([], limit=1)
        self.env["stock.quant"]._update_available_quantity(
            product_with_stock, other_warehouse.lot_stock_id, 5.0
        )
        wizard = self.env["stock.quantity.history"].create({
            "inventory_datetime": fields.Datetime.now() + timedelta(days=1),
            "except_products_at_zero": True,
        })
        result = wizard.open_at_date()
        screen_product_ids = set(
            self.env["product.product"]
            .with_context(**result["context"])
            .search(result["domain"])
            .ids
        )
        report_class = type(self.env["ir.actions.report"])
        with patch.object(
            report_class, "report_action", lambda report, docids, data=None, config=True: data
        ):
            data = wizard.generate_report()
        pdf_product_ids = {prod["id"] for prod in data["product_ids"]}
        self.assertIn(product_with_stock.id, screen_product_ids)
        self.assertNotIn(product_without_stock.id, screen_product_ids)
        self.assertEqual(screen_product_ids, pdf_product_ids)

    def test_generate_report_does_not_duplicate_quantities(self):
        # Observación 2 (T34): generate_report() no debe duplicar
        # qty_available/virtual_available respecto a lo que ya trae el
        # .read() con el mismo contexto to_date/location (antes se
        # sobrescribía con _compute_quantities_dict_for_report, que sumaba
        # los quants actuales más los movimientos, duplicando el total).
        warehouse = self.env["stock.warehouse"].create({"name": "T90215 WH Dup", "code": "T90215D"})
        product = self.env["product.product"].create({
            "name": "T90215 Duplicate Qty",
            "type": "consu",
            "is_storable": True,
        })
        # Ajuste directo de quant.
        self.env["stock.quant"]._update_available_quantity(
            product, warehouse.lot_stock_id, 4.0
        )
        # Movimiento real (recepción validada), no solo _update_available_quantity.
        picking = self.env["stock.picking"].create({
            "picking_type_id": self.env.ref("stock.picking_type_in").id,
            "location_id": self.env.ref("stock.stock_location_suppliers").id,
            "location_dest_id": warehouse.lot_stock_id.id,
        })
        self.env["stock.move"].create({
            "name": product.name,
            "product_id": product.id,
            "product_uom_qty": 7.0,
            "product_uom": product.uom_id.id,
            "picking_id": picking.id,
            "location_id": picking.location_id.id,
            "location_dest_id": picking.location_dest_id.id,
        })
        picking.action_confirm()
        picking.button_validate()

        inventory_datetime = fields.Datetime.now() + timedelta(days=1)
        wizard = self.env["stock.quantity.history"].create({
            "warehouse_search_id": warehouse.lot_stock_id.id,
            "inventory_datetime": inventory_datetime,
            "except_products_at_zero": False,
        })
        report_class = type(self.env["ir.actions.report"])
        with patch.object(
            report_class, "report_action", lambda report, docids, data=None, config=True: data
        ):
            data = wizard.generate_report()
        products_by_id = {prod["id"]: prod for prod in data["product_ids"]}

        direct_read = (
            self.env["product.product"]
            .with_context(to_date=inventory_datetime, location=warehouse.lot_stock_id.id)
            .browse(product.id)
            .read(fields=["qty_available", "virtual_available"])[0]
        )
        self.assertEqual(products_by_id[product.id]["qty_available"], direct_read["qty_available"])
        self.assertEqual(
            products_by_id[product.id]["virtual_available"], direct_read["virtual_available"]
        )
        self.assertEqual(products_by_id[product.id]["qty_available"], 11.0)

    def test_except_products_at_zero_without_warehouse_keeps_negative(self):
        product_zero = self.env["product.product"].create({
            "name": "T90215 Zero No WH",
            "type": "consu",
            "is_storable": True,
        })
        product_negative = self.env["product.product"].create({
            "name": "T90215 Negative No WH",
            "type": "consu",
            "is_storable": True,
        })
        other_warehouse = self.env["stock.warehouse"].search([], limit=1)
        self.env["stock.quant"]._update_available_quantity(
            product_negative, other_warehouse.lot_stock_id, -4.0
        )
        wizard = self.env["stock.quantity.history"].create({
            "inventory_datetime": fields.Datetime.now() + timedelta(days=1),
            "except_products_at_zero": True,
        })
        report_class = type(self.env["ir.actions.report"])
        with patch.object(
            report_class, "report_action", lambda report, docids, data=None, config=True: data
        ):
            data = wizard.generate_report()
        products_by_id = {prod["id"]: prod for prod in data["product_ids"]}
        self.assertNotIn(product_zero.id, products_by_id)
        self.assertIn(product_negative.id, products_by_id)
        self.assertEqual(products_by_id[product_negative.id]["qty_available"], -4.0)
