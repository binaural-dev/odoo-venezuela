from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "l10n_ve_stock_account")
class TestReturnQuantity(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        warehouse = cls.env.ref("stock.warehouse0")
        cls.picking_type_in = warehouse.in_type_id
        cls.picking_type_out = warehouse.out_type_id
        cls.stock_location = warehouse.lot_stock_id
        cls.supplier_location = cls.env.ref("stock.stock_location_suppliers")
        cls.customer_location = cls.env.ref("stock.stock_location_customers")
        cls.uom_unit = cls.env.ref("uom.product_uom_unit")
        cls.uom_dozen = cls.env.ref("uom.product_uom_dozen")
        cls.product = cls.env["product.product"].create(
            {"name": "Return qty product", "is_storable": True, "uom_id": cls.uom_unit.id}
        )
        cls.env["stock.quant"]._update_available_quantity(cls.product, cls.stock_location, 50)

    def _picking(self, picking_type, src, dest, qty, uom=None):
        picking = self.env["stock.picking"].create(
            {
                "picking_type_id": picking_type.id,
                "location_id": src.id,
                "location_dest_id": dest.id,
                "move_ids": [
                    (
                        0,
                        0,
                        {
                            "product_id": self.product.id,
                            "product_uom_qty": qty,
                            "uom_id": (uom or self.uom_unit).id,
                            "location_id": src.id,
                            "location_dest_id": dest.id,
                        },
                    )
                ],
            }
        )
        picking.action_confirm()
        picking.action_assign()
        picking.move_ids.write({"quantity": qty, "picked": True})
        picking.button_validate()
        return picking

    def _delivery(self, qty, uom=None):
        return self._picking(
            self.picking_type_out, self.stock_location, self.customer_location, qty, uom
        )

    def _return(self, picking, qty):
        return_picking = picking._create_return()
        return_picking.move_ids.product_uom_qty = qty
        return return_picking

    def _validate(self, picking, qty):
        picking.move_ids.write({"quantity": qty, "picked": True})
        picking.button_validate()

    def test_return_more_than_delivered_is_blocked(self):
        delivery = self._delivery(2)
        return_picking = self._return(delivery, 99)
        with self.assertRaises(UserError):
            return_picking.action_confirm()
        with self.assertRaises(UserError):
            self._validate(return_picking, 99)
        self.assertNotEqual(return_picking.state, "done")

    def test_return_up_to_delivered_is_allowed(self):
        delivery = self._delivery(2)
        return_picking = self._return(delivery, 2)
        self._validate(return_picking, 2)
        self.assertEqual(return_picking.state, "done")

    def test_quantity_done_above_demand_is_blocked(self):
        delivery = self._delivery(2)
        return_picking = self._return(delivery, 2)
        return_picking.action_confirm()
        with self.assertRaises(UserError):
            self._validate(return_picking, 5)

    def test_successive_partial_returns(self):
        delivery = self._delivery(5)
        first = self._return(delivery, 3)
        self._validate(first, 3)
        second = self._return(delivery, 3)
        with self.assertRaises(UserError):
            second.action_confirm()
        second.move_ids.product_uom_qty = 2
        self._validate(second, 2)
        self.assertEqual(second.state, "done")
        third = self._return(delivery, 1)
        with self.assertRaises(UserError):
            third.action_confirm()

    def test_pending_return_counts_against_the_delivery(self):
        delivery = self._delivery(5)
        first = self._return(delivery, 4)
        first.action_confirm()
        second = self._return(delivery, 2)
        with self.assertRaises(UserError):
            second.action_confirm()

    def test_receipt_return_is_blocked(self):
        receipt = self._picking(
            self.picking_type_in, self.supplier_location, self.stock_location, 4
        )
        return_picking = self._return(receipt, 9)
        with self.assertRaises(UserError):
            return_picking.action_confirm()
        return_picking.move_ids.product_uom_qty = 4
        self._validate(return_picking, 4)
        self.assertEqual(return_picking.state, "done")

    def test_unit_of_measure_conversion(self):
        delivery = self._delivery(1, uom=self.uom_dozen)
        return_picking = self._return(delivery, 12)
        return_picking.move_ids.uom_id = self.uom_unit
        return_picking.move_ids.product_uom_qty = 13
        with self.assertRaises(UserError):
            return_picking.action_confirm()
        return_picking.move_ids.product_uom_qty = 12
        self._validate(return_picking, 12)
        self.assertEqual(return_picking.state, "done")

    def test_exchange_and_returns_without_origin_are_not_blocked(self):
        delivery = self._delivery(2)
        return_picking = self._return(delivery, 2)
        exchange = return_picking.copy({"picking_type_id": return_picking.picking_type_id.id})
        exchange.move_ids.write({"origin_returned_move_id": False, "product_uom_qty": 99})
        exchange.action_confirm()
        self.assertIn(exchange.state, ("confirmed", "assigned"))
        scratch = self._picking(
            self.picking_type_in, self.customer_location, self.stock_location, 7
        )
        self.assertEqual(scratch.state, "done")
