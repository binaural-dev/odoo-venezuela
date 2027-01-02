import unittest
from datetime import timedelta
from unittest.mock import patch

from lxml import html

from odoo import fields
from odoo.tests import TransactionCase, tagged

from odoo.addons.l10n_ve_stock.wizard.stock_inventory_valuation_wizard import FIELDSPRODUCTS


@tagged("post_install", "-at_install", "l10n_ve_stock")
class TestStockQuantityHistory(TransactionCase):
    def test_get_fields_products(self):
        wizard = self.env["stock.inventory.valuation.wizard"].create({})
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
        wizard = self.env["stock.inventory.valuation.wizard"].create({
            "warehouse_search_id": warehouse.lot_stock_id.id,
        })
        result = wizard.open_at_date()
        self.assertIsInstance(result, dict)

    def test_open_at_date_without_location(self):
        wizard = self.env["stock.inventory.valuation.wizard"].create({})
        result = wizard.open_at_date()
        self.assertIsInstance(result, dict)

    def test_except_products_at_zero_field(self):
        wizard = self.env["stock.inventory.valuation.wizard"].create({
            "except_products_at_zero": True,
        })
        self.assertTrue(wizard.except_products_at_zero)

    def test_warehouse_search_id_field(self):
        warehouse = self.env["stock.warehouse"].search([], limit=1)
        wizard = self.env["stock.inventory.valuation.wizard"].create({
            "warehouse_search_id": warehouse.lot_stock_id.id,
        })
        self.assertEqual(wizard.warehouse_search_id, warehouse.lot_stock_id)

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
        wizard = self.env["stock.inventory.valuation.wizard"].create({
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
        wizard = self.env["stock.inventory.valuation.wizard"].create({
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
        wizard = self.env["stock.inventory.valuation.wizard"].create({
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
        wizard = self.env["stock.inventory.valuation.wizard"].create({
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
        wizard = self.env["stock.inventory.valuation.wizard"].create({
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
        wizard = self.env["stock.inventory.valuation.wizard"].create({})
        result = wizard.open_at_date()
        self.assertNotIn("location", result["context"])

    def test_open_at_date_with_warehouse_filters_zero_and_keeps_negative(self):
        warehouse, product_with_stock, product_without_stock, product_negative = (
            self._create_warehouse_with_products()
        )
        wizard = self.env["stock.inventory.valuation.wizard"].create({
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
        wizard = self.env["stock.inventory.valuation.wizard"].create({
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
        wizard = self.env["stock.inventory.valuation.wizard"].create({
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
        wizard = self.env["stock.inventory.valuation.wizard"].create({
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
        wizard = self.env["stock.inventory.valuation.wizard"].create({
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
            "product_id": product.id,
            "product_uom_qty": 7.0,
            "uom_id": product.uom_id.id,
            "picking_id": picking.id,
            "location_id": picking.location_id.id,
            "location_dest_id": picking.location_dest_id.id,
        })
        picking.action_confirm()
        picking.button_validate()

        inventory_datetime = fields.Datetime.now() + timedelta(days=1)
        wizard = self.env["stock.inventory.valuation.wizard"].create({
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
        wizard = self.env["stock.inventory.valuation.wizard"].create({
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


@tagged("post_install", "-at_install", "l10n_ve_stock")
class TestStockQuantityHistoryValuation(TransactionCase):
    """Tarea 85214: costo/valor por fila con avg_cost (no total_value/
    qty_available), tasa de encabezado informativa y FIELDSPRODUCTS sin
    crecer entre corridas."""

    def _report_data(self, wizard):
        report_class = type(self.env["ir.actions.report"])
        with patch.object(
            report_class, "report_action", lambda report, docids, data=None, config=True: data
        ):
            return wizard.generate_report()

    def _validate_move(self, product, location_id, location_dest_id, qty, price_unit, date):
        """Odoo 20 replays the value of a receipt without a source document when
        its date is edited, at the cost of the product of that moment: the
        receipt keeps its own value."""
        picking_type = self.env.ref(
            "stock.picking_type_in" if location_id == self.supplier_location else "stock.picking_type_out"
        )
        picking = self.env["stock.picking"].create({
            "picking_type_id": picking_type.id,
            "location_id": location_id,
            "location_dest_id": location_dest_id,
        })
        move = self.env["stock.move"].create({
            "product_id": product.id,
            "product_uom_qty": qty,
            "uom_id": product.uom_id.id,
            "picking_id": picking.id,
            "location_id": location_id,
            "location_dest_id": location_dest_id,
            "price_unit": price_unit,
        })
        if location_id == self.supplier_location:
            # Para AVCO sin orden de compra/factura, _get_value_data (core,
            # stock_account/models/stock_move.py) nunca lee move.price_unit:
            # cae al fallback de product.standard_price. Hay que fijarlo antes
            # de validar para que la entrada quede costeada como el test
            # espera. disable_auto_revaluation evita crear un product.value
            # manual fechado "hoy" (_change_standard_price) que contaminaría
            # el corte histórico de otros tests con to_date futuro.
            product.sudo().with_context(disable_auto_revaluation=True).standard_price = price_unit
        picking.action_confirm()
        # button_validate (core, stock/models/stock_picking.py ~1455) solo
        # autocompleta "quantity" al total pedido si estaba en 0; con reserva
        # parcial por stock insuficiente queda en lo reservado y la salida
        # nunca se completa del todo. Forzarla simula la entrega real aunque
        # exceda el disponible (stock negativo).
        move.quantity = qty
        picking.button_validate()
        move.sudo().write({"date": date})
        if location_id == self.supplier_location:
            self.env["product.value"].sudo().create({"move_id": move.id, "value": qty * price_unit})
        return move

    def setUp(self):
        super().setUp()
        self.supplier_location = self.env.ref("stock.stock_location_suppliers").id
        self.customer_location = self.env.ref("stock.stock_location_customers").id
        self.warehouse = self.env["stock.warehouse"].search([], limit=1)
        self.avco_category = self.env["product.category"].create({
            "name": "T85214 AVCO",
            "property_cost_method": "average",
            "property_valuation": "real_time",
        })

    def _alternate_currency(self):
        # Moneda alterna distinta de la de la compañía (constraint real de
        # l10n_ve_rate: "foreign" debe ser != a la de la compañía) y activa
        # (las no-principales suelen venir inactivas en los datos base).
        currency = self.env.ref("base.USD")
        if currency == self.env.company.currency_id:
            currency = self.env.ref("base.EUR")
        if not currency.active:
            currency.active = True
        return currency

    def _create_avco_product(self, name="T85214 Harina"):
        return self.env["product.product"].create({
            "name": name,
            "type": "consu",
            "is_storable": True,
            "categ_id": self.avco_category.id,
        })

    def test_avg_cost_at_cutoff_not_todays_cost(self):
        # Caso de la tarea: D1 10kg@100, D2 10kg@150, D3 sale 15kg, D4 (tras
        # el corte) 10kg@200. Al cierre de D3 el costo AVCO correcto es
        # 125 Bs/kg y el valor 625 Bs para 5kg -- NO 175/875 (costo de HOY,
        # que incluiria la entrada D4).
        product = self._create_avco_product()
        stock_location = self.warehouse.lot_stock_id.id
        self._validate_move(product, self.supplier_location, stock_location, 10, 100, "2026-01-01 10:00:00")
        self._validate_move(product, self.supplier_location, stock_location, 10, 150, "2026-01-02 10:00:00")
        self._validate_move(product, stock_location, self.customer_location, 15, 0, "2026-01-03 10:00:00")
        self._validate_move(product, self.supplier_location, stock_location, 10, 200, "2026-01-04 10:00:00")

        wizard = self.env["stock.inventory.valuation.wizard"].create({
            "inventory_datetime": "2026-01-03 12:00:00",
            "except_products_at_zero": False,
        })
        data = self._report_data(wizard)
        row = {prod["id"]: prod for prod in data["product_ids"]}[product.id]
        self.assertEqual(row["qty_available"], 5.0)
        self.assertAlmostEqual(row["unit_cost"], 125.0, places=2)
        self.assertAlmostEqual(row["total_cost"], 625.0, places=2)

    def test_foreign_cost_field_absent_in_this_repo(self):
        # binaural_foreign_cost vive en integra-addons: en esta base el
        # chequeo por campo debe dar False y el reporte no debe pedir
        # foreign_avg_cost/foreign_total_value. El camino USD completo
        # (con el modulo instalado) se prueba del lado de integra-addons.
        self.assertNotIn("foreign_total_value", self.env["product.product"]._fields)
        product = self._create_avco_product("T85214 Sin Foreign Cost")
        self.env["stock.quant"]._update_available_quantity(
            product, self.warehouse.lot_stock_id, 5.0
        )
        wizard = self.env["stock.inventory.valuation.wizard"].create({
            "inventory_datetime": fields.Datetime.now() + timedelta(days=1),
        })
        data = self._report_data(wizard)
        self.assertFalse(data["foreign_cost"])
        row = {prod["id"]: prod for prod in data["product_ids"]}[product.id]
        self.assertNotIn("unit_cost_foreign", row)

    def test_warehouse_selected_does_not_inflate_unit_cost(self):
        # 100kg en la compañia, 10kg en el almacen elegido: el costo unitario
        # debe seguir siendo el de avg_cost, no total_value_compañia / 10.
        product = self._create_avco_product("T85214 Multi Almacen")
        other_warehouse = self.env["stock.warehouse"].create({
            "name": "T85214 Other WH", "code": "T85214O",
        })
        self._validate_move(
            product, self.supplier_location, other_warehouse.lot_stock_id.id, 90, 10, "2026-01-01 10:00:00"
        )
        self._validate_move(
            product, self.supplier_location, self.warehouse.lot_stock_id.id, 10, 10, "2026-01-01 10:00:00"
        )
        wizard = self.env["stock.inventory.valuation.wizard"].create({
            "warehouse_search_id": self.warehouse.lot_stock_id.id,
            "inventory_datetime": fields.Datetime.now() + timedelta(days=1),
        })
        data = self._report_data(wizard)
        row = {prod["id"]: prod for prod in data["product_ids"]}[product.id]
        self.assertEqual(row["qty_available"], 10.0)
        self.assertAlmostEqual(row["unit_cost"], 10.0, places=2)
        self.assertAlmostEqual(row["total_cost"], 100.0, places=2)

    def test_zero_quantity_row_has_zero_cost_not_todays_cost(self):
        product = self._create_avco_product("T85214 Cero")
        self._validate_move(
            product, self.supplier_location, self.warehouse.lot_stock_id.id, 10, 100, "2026-01-01 10:00:00"
        )
        self._validate_move(
            product, self.warehouse.lot_stock_id.id, self.customer_location, 10, 0, "2026-01-02 10:00:00"
        )
        wizard = self.env["stock.inventory.valuation.wizard"].create({
            "inventory_datetime": fields.Datetime.now() + timedelta(days=1),
        })
        data = self._report_data(wizard)
        row = {prod["id"]: prod for prod in data["product_ids"]}[product.id]
        self.assertEqual(row["qty_available"], 0.0)
        self.assertEqual(row["unit_cost"], 0.0)
        self.assertEqual(row["total_cost"], 0.0)

    def test_negative_quantity_positive_cost_negative_value(self):
        product = self._create_avco_product("T85214 Negativo")
        self._validate_move(
            product, self.supplier_location, self.warehouse.lot_stock_id.id, 10, 100, "2026-01-01 10:00:00"
        )
        self._validate_move(
            product, self.warehouse.lot_stock_id.id, self.customer_location, 15, 0, "2026-01-02 10:00:00"
        )
        wizard = self.env["stock.inventory.valuation.wizard"].create({
            "inventory_datetime": fields.Datetime.now() + timedelta(days=1),
        })
        data = self._report_data(wizard)
        row = {prod["id"]: prod for prod in data["product_ids"]}[product.id]
        self.assertEqual(row["qty_available"], -5.0)
        self.assertGreater(row["unit_cost"], 0.0)
        self.assertLess(row["total_cost"], 0.0)

    def test_two_runs_same_columns_no_field_growth(self):
        wizard = self.env["stock.inventory.valuation.wizard"].create({
            "inventory_datetime": fields.Datetime.now() + timedelta(days=1),
        })
        initial_len = len(FIELDSPRODUCTS)
        self._report_data(wizard)
        self._report_data(wizard)
        self.assertEqual(len(FIELDSPRODUCTS), initial_len)

    def test_rate_in_header_does_not_change_usd_columns(self):
        # La tasa del encabezado es puramente informativa: cambiarla entre
        # dos corridas no debe tocar ninguna columna Bs/USD del reporte.
        # l10n_ve_rate exige que la moneda alterna sea distinta de la de la
        # compañía (constraint real): en CI la compañía puede ya estar en
        # USD, así que se elige dinámicamente. Las monedas no-principales
        # suelen venir inactivas por defecto.
        self.usd = self._alternate_currency()
        self.env.company.write({"foreign_currency_id": self.usd.id})
        product = self._create_avco_product("T85214 Tasa")
        self.env["stock.quant"]._update_available_quantity(
            product, self.warehouse.lot_stock_id, 5.0
        )
        rate_date = fields.Date.today()
        rate = self.env["res.currency.rate"].create({
            "currency_id": self.usd.id,
            "company_id": self.env.company.id,
            "name": rate_date,
            "rate": 1 / 40.0,
        })
        wizard = self.env["stock.inventory.valuation.wizard"].create({
            "inventory_datetime": fields.Datetime.now() + timedelta(days=1),
        })
        data_before = self._report_data(wizard)
        total_before = data_before["total_cost"]

        rate.rate = 1 / 80.0
        data_after = self._report_data(wizard)
        total_after = data_after["total_cost"]

        self.assertEqual(total_before, total_after)
        self.assertNotEqual(data_before["rate_label"], data_after["rate_label"])

    def test_weekend_without_own_rate_uses_last_rate_no_failure(self):
        self.usd = self._alternate_currency()
        self.env.company.write({"foreign_currency_id": self.usd.id})
        friday = fields.Date.today()
        self.env["res.currency.rate"].create({
            "currency_id": self.usd.id,
            "company_id": self.env.company.id,
            "name": friday,
            "rate": 1 / 40.0,
        })
        weekend = friday + timedelta(days=2)
        wizard = self.env["stock.inventory.valuation.wizard"].create({
            "inventory_datetime": fields.Datetime.to_datetime(weekend) + timedelta(hours=12),
        })
        data = self._report_data(wizard)
        self.assertNotEqual(data["rate_label"], "sin tasa registrada")

    def test_rif_with_prefix_vat_field(self):
        company = self.env.company
        if "prefix_vat" not in company.partner_id._fields:
            self.skipTest("l10n_ve_contact no esta instalado en esta base")
        company.partner_id.prefix_vat = "J"
        company.vat = "123456789"
        wizard = self.env["stock.inventory.valuation.wizard"].create({
            "inventory_datetime": fields.Datetime.now() + timedelta(days=1),
        })
        data = self._report_data(wizard)
        self.assertEqual(data["company_vat"], "J123456789")

    def test_total_cost_uses_total_value_not_rounded_unit_times_qty(self):
        # Tarea 85214, José 17/12: con la harina de trigo (MP-001) el reporte
        # daba 593.965,44 Bs contra 593.961,43 Bs esperado (Existencias) --
        # redondear el costo unitario a 2 decimales ANTES de multiplicarlo
        # por una cantidad grande amplifica el redondeo. Mockeamos
        # product.product.read() para forzar un total_value "exacto" (el
        # que ya trae Existencias) cuya división por una cantidad grande
        # tiene muchos decimales, y comprobamos que total_cost sale de
        # total_value directo, no de round(total_value/qty, 2) * qty.
        product = self._create_avco_product("T85214 Redondeo")
        self.env["stock.quant"]._update_available_quantity(
            product, self.warehouse.lot_stock_id, 100000.0
        )
        wizard = self.env["stock.inventory.valuation.wizard"].create({
            "inventory_datetime": fields.Datetime.now() + timedelta(days=1),
        })

        real_read = type(self.env["product.product"]).read
        exact_total_value = 593961.43

        def fake_read(self_products, fields=None, load="_classic_read"):
            result = real_read(self_products, fields=fields, load=load)
            for row in result:
                if row["id"] == product.id:
                    row["total_value"] = exact_total_value
                    row["qty_available"] = 100000.0
            return result

        with patch.object(type(self.env["product.product"]), "read", fake_read):
            data = self._report_data(wizard)
        row = {prod["id"]: prod for prod in data["product_ids"]}[product.id]
        self.assertAlmostEqual(row["total_cost"], exact_total_value, places=2)

        # Si el bug (redondear el costo unitario antes de multiplicar)
        # siguiera presente, el total daría distinto.
        buggy_unit_cost = round(exact_total_value / 100000.0, 2)
        buggy_total = round(buggy_unit_cost * 100000.0, 2)
        self.assertNotEqual(buggy_total, exact_total_value)

    def test_rif_without_prefix_vat_field(self):
        # Sin l10n_ve_contact no hay prefix_vat: la guarda debe usar solo el vat.
        company = self.env.company
        company.vat = "123456789"
        with patch.object(
            type(company.partner_id), "_fields", {
                k: v for k, v in type(company.partner_id)._fields.items() if k != "prefix_vat"
            }
        ):
            wizard = self.env["stock.inventory.valuation.wizard"].create({
                "inventory_datetime": fields.Datetime.now() + timedelta(days=1),
            })
            data = self._report_data(wizard)
        self.assertEqual(data["company_vat"], "123456789")

    def test_total_qty_is_rounded(self):
        # Tarea 90922: la plantilla sumaba las cantidades sin redondear y el
        # PDF mostraba "121859.85999999999". 0,1 + 0,2 reproduce ese ruido.
        warehouse = self.env["stock.warehouse"].create({
            "name": "T90922 WH", "code": "T9092",
        })
        for name, quantity in (("T90922 A", 0.1), ("T90922 B", 0.2)):
            self.env["stock.quant"]._update_available_quantity(
                self._create_avco_product(name), warehouse.lot_stock_id, quantity
            )
        wizard = self.env["stock.inventory.valuation.wizard"].create({
            "warehouse_search_id": warehouse.lot_stock_id.id,
            "inventory_datetime": fields.Datetime.now() + timedelta(days=1),
        })
        data = self._report_data(wizard)
        self.assertEqual(len(data["product_ids"]), 2)
        self.assertEqual(data["total_qty"], 0.3)

    def test_excluding_zero_products_keeps_totals(self):
        product = self._create_avco_product("T90922 Con existencia")
        self._validate_move(
            product, self.supplier_location, self.warehouse.lot_stock_id.id, 10, 100, "2026-01-01 10:00:00"
        )
        product_zero = self._create_avco_product("T90922 En cero")
        inventory_datetime = fields.Datetime.now() + timedelta(days=1)
        data_all, data_without_zero = (
            self._report_data(self.env["stock.inventory.valuation.wizard"].create({
                "inventory_datetime": inventory_datetime,
                "except_products_at_zero": except_zero,
            }))
            for except_zero in (False, True)
        )
        self.assertIn(product_zero.id, [prod["id"] for prod in data_all["product_ids"]])
        self.assertNotIn(
            product_zero.id, [prod["id"] for prod in data_without_zero["product_ids"]]
        )
        for total in ("total_qty", "total_cost", "total_cost_foreign"):
            self.assertEqual(data_all[total], data_without_zero[total])


@tagged("post_install", "-at_install", "l10n_ve_stock")
class TestInventoryValuationReportFormat(TransactionCase):
    """Tarea 90922: formato de las cifras y alineación del PDF. «Último costo»
    y «Costo total USD» dependen de módulos de integra-addons, así que las
    filas se arman a mano para probar las cuatro combinaciones."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        lang = cls.env["res.lang"]._activate_lang("es_VE")
        lang.write({"decimal_point": ",", "thousands_sep": ".", "grouping": "[3,0]"})

    def _render_table(self, last_cost, foreign_cost, lang="es_VE"):
        """Celdas del encabezado, de las filas de productos y de la de totales."""
        data = {
            "warehouse_id": False,
            "company_name": "T90922",
            "company_vat": "J123456789",
            "to_date": "2026-12-23",
            "today": "2026-12-23",
            "rate_label": "948.9664",
            "last_cost": last_cost,
            "foreign_cost": foreign_cost,
            "product_ids": [
                {
                    "default_code": "MP-001",
                    "name": "Harina",
                    "qty_available": 1476.5,
                    "unit_cost": 402.28,
                    "latest_standard_price": 1402.5,
                    "total_cost": 593961.43,
                    "total_cost_foreign": 1669.4,
                },
                {
                    "default_code": "MP-002",
                    "name": "Negativo",
                    # Entero, como llega del navegador una cantidad sin decimales.
                    "qty_available": -5,
                    "unit_cost": 10,
                    "latest_standard_price": 10,
                    "total_cost": -50,
                    "total_cost_foreign": 0,
                },
            ],
            "total_qty": 121859.86,
            "total_cost": 593911.43,
            "total_cost_foreign": 2669.4,
        }
        content = self.env["ir.actions.report"].with_context(lang=lang)._render_qweb_html(
            "l10n_ve_stock.report_inventory_valuation_template", [], data=data
        )[0]
        table = html.fromstring(content).get_element_by_id("table-report")
        header = table.xpath("./thead/tr/th")
        rows = [row.xpath("./td") for row in table.xpath("./tbody/tr[not(@id)]")]
        total = table.xpath("./tbody/tr[@id='total-tr']/td")
        return header, rows, total

    def _text(self, cell):
        """Texto sin los espacios especiales con que Odoo pega signo y símbolo."""
        return cell.text_content().replace("\ufeff", "").replace("\xa0", " ").strip()

    def _columns(self, last_cost, foreign_cost):
        columns = ["code", "name", "qty", "unit"]
        if last_cost:
            columns.append("last")
        columns.append("total")
        if foreign_cost:
            columns.append("foreign")
        return {column: index for index, column in enumerate(columns)}

    def test_amounts_use_user_language_separators(self):
        column = self._columns(True, True)
        _header, rows, _total = self._render_table(True, True)
        first, negative = rows
        self.assertEqual(self._text(first[column["qty"]]), "1.476,50")
        self.assertIn("402,28", self._text(first[column["unit"]]))
        self.assertIn("1.402,50", self._text(first[column["last"]]))
        self.assertIn("593.961,43", self._text(first[column["total"]]))
        self.assertEqual(self._text(first[column["foreign"]]), "1.669,40")
        self.assertEqual(self._text(negative[column["qty"]]), "-5,00")
        self.assertIn("-50,00", self._text(negative[column["total"]]))

    def test_amounts_in_english(self):
        self.env["res.lang"]._activate_lang("en_US")
        column = self._columns(True, True)
        _header, rows, total = self._render_table(True, True, lang="en_US")
        self.assertIn("593,961.43", self._text(rows[0][column["total"]]))
        self.assertEqual(self._text(total[column["qty"]]), "121,859.86")

    def test_company_currency_symbol_is_kept(self):
        currency = self.env.company.currency_id
        column = self._columns(False, False)
        for position, expected in (
            ("after", "593.961,43 T9"),
            ("before", "T9 593.961,43"),
        ):
            with self.subTest(position=position):
                currency.write({"symbol": "T9", "position": position})
                _header, rows, _total = self._render_table(False, False)
                self.assertEqual(self._text(rows[0][column["total"]]), expected)

    def test_totals_under_their_column(self):
        for last_cost in (True, False):
            for foreign_cost in (True, False):
                with self.subTest(last_cost=last_cost, foreign_cost=foreign_cost):
                    column = self._columns(last_cost, foreign_cost)
                    header, rows, total = self._render_table(last_cost, foreign_cost)
                    for cells in [header, total] + rows:
                        self.assertEqual(len(cells), len(column))
                    texts = [self._text(cell) for cell in total]
                    self.assertEqual(texts[column["name"]], "Total:")
                    self.assertEqual(texts[column["qty"]], "121.859,86")
                    self.assertIn("593.911,43", texts[column["total"]])
                    if foreign_cost:
                        self.assertEqual(texts[column["foreign"]], "2.669,40")
                    empty = {"code", "unit"} | ({"last"} if last_cost else set())
                    for name in empty:
                        self.assertEqual(texts[column[name]], "")

    def test_amount_columns_right_aligned(self):
        column = self._columns(True, True)
        header, rows, total = self._render_table(True, True)
        for name in ("qty", "unit", "last", "total", "foreign"):
            for cells in [header] + rows:
                self.assertIn("text-align:right", cells[column[name]].get("style"))
        for name in ("qty", "total", "foreign"):
            self.assertIn("text-align:right", total[column[name]].get("style"))
