import importlib.util
import os

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "l10n_ve_stock")
class TestStockPickingTypeSteps(TransactionCase):
    def setUp(self):
        super().setUp()
        self.warehouse = self.env["stock.warehouse"].search([], limit=1)

    def test_type_steps_in(self):
        self.assertEqual(self.warehouse.in_type_id.type_steps, "in")

    def test_type_steps_out(self):
        self.assertEqual(self.warehouse.out_type_id.type_steps, "out")

    def test_type_steps_int(self):
        int_type = self.warehouse.int_type_id
        if int_type:
            self.assertEqual(int_type.type_steps, "int")

    def test_type_steps_pick(self):
        self.warehouse.delivery_steps = "pick_ship"
        self.assertEqual(self.warehouse.pick_type_id.type_steps, "pick")

    def test_type_steps_pack(self):
        self.warehouse.delivery_steps = "pick_pack_ship"
        self.assertEqual(self.warehouse.pack_type_id.type_steps, "pack")

    def test_get_type_steps_returns_false_for_unmatched(self):
        custom_type = self.env["stock.picking.type"].create({
            "name": "Custom Type",
            "code": "internal",
            "sequence_code": "CUSTOM",
            "warehouse_id": self.warehouse.id,
        })
        result = custom_type._get_type_steps()
        self.assertFalse(result)

    def test_compute_type_steps_in(self):
        self.warehouse.in_type_id._compute_type_steps()
        self.assertEqual(self.warehouse.in_type_id.type_steps, "in")

    def test_compute_type_steps_out(self):
        self.warehouse.out_type_id._compute_type_steps()
        self.assertEqual(self.warehouse.out_type_id.type_steps, "out")

    def test_compute_type_steps_int(self):
        int_type = self.warehouse.int_type_id
        if int_type:
            int_type._compute_type_steps()
            self.assertEqual(int_type.type_steps, "int")

    def test_compute_type_steps_pick(self):
        self.warehouse.delivery_steps = "pick_ship"
        self.warehouse.pick_type_id._compute_type_steps()
        self.assertEqual(self.warehouse.pick_type_id.type_steps, "pick")

    def test_compute_type_steps_pack(self):
        self.warehouse.delivery_steps = "pick_pack_ship"
        self.warehouse.pack_type_id._compute_type_steps()
        self.assertEqual(self.warehouse.pack_type_id.type_steps, "pack")

    def test_get_type_steps_in(self):
        self.assertEqual(self.warehouse.in_type_id._get_type_steps(), "in")

    def test_get_type_steps_out(self):
        self.assertEqual(self.warehouse.out_type_id._get_type_steps(), "out")

    def test_get_type_steps_int(self):
        int_type = self.warehouse.int_type_id
        if int_type:
            self.assertEqual(int_type._get_type_steps(), "int")

    def test_get_type_steps_pick(self):
        self.warehouse.delivery_steps = "pick_ship"
        self.assertEqual(self.warehouse.pick_type_id._get_type_steps(), "pick")

    def test_get_type_steps_pack(self):
        self.warehouse.delivery_steps = "pick_pack_ship"
        self.assertEqual(self.warehouse.pack_type_id._get_type_steps(), "pack")


@tagged("post_install", "-at_install", "l10n_ve_stock")
class TestStockPickingTypeStepsNewWarehouse(TransactionCase):
    def setUp(self):
        super().setUp()
        self.warehouse = self.env["stock.warehouse"].create({
            "name": "Almacen Nuevo Steps",
            "code": "NST",
            "delivery_steps": "pick_pack_ship",
        })

    def test_type_steps_new_warehouse(self):
        wh = self.warehouse
        self.assertEqual(wh.in_type_id.type_steps, "in")
        self.assertEqual(wh.out_type_id.type_steps, "out")
        self.assertEqual(wh.int_type_id.type_steps, "int")
        self.assertEqual(wh.pick_type_id.type_steps, "pick")
        self.assertEqual(wh.pack_type_id.type_steps, "pack")

    def test_type_steps_false_for_other_types(self):
        wh = self.warehouse
        others = wh.qc_type_id | wh.store_type_id | wh.xdock_type_id
        if "pos_type_id" in wh._fields:
            others |= wh.pos_type_id
        self.assertTrue(others)
        for picking_type in others:
            self.assertFalse(picking_type.type_steps, picking_type.name)

    def test_migration_recomputes_null_type_steps(self):
        wh = self.warehouse
        picking_type = wh.out_type_id
        picking = self.env["stock.picking"].create({
            "picking_type_id": picking_type.id,
            "location_id": picking_type.default_location_src_id.id,
            "location_dest_id": picking_type.default_location_dest_id.id,
        })
        step_before = picking.type_delivery_step
        types = self.env["stock.picking.type"].with_context(
            active_test=False
        ).search([("warehouse_id", "=", wh.id)])
        self.env.cr.execute("UPDATE stock_picking_type SET type_steps = NULL WHERE id IN %s", (tuple(types.ids),))
        types.invalidate_recordset(["type_steps"])
        self.assertFalse(wh.out_type_id.type_steps)

        path = os.path.join(os.path.dirname(__file__), "..", "migrations", "19.0.1.0.14", "post-migrate.py")
        spec = importlib.util.spec_from_file_location("post_migrate_10014", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.migrate(self.env.cr, "19.0.1.0.13")

        self.assertEqual(wh.out_type_id.type_steps, "out")
        self.assertEqual(wh.pick_type_id.type_steps, "pick")
        self.assertFalse(wh.qc_type_id.type_steps)
        picking.invalidate_recordset(["type_delivery_step"])
        self.assertEqual(picking.type_delivery_step, step_before)
