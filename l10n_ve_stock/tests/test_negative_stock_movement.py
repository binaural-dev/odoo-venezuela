from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestNegativeStockMovement(TransactionCase):
    """'Prevent internal movement with negative stock' blocks only the transfers that leave a lot
    in negative, and lets through those that the stock covers."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.not_allow_negative_stock_movement = True
        cls.warehouse = cls.env["stock.warehouse"].search([("company_id", "=", cls.company.id)], limit=1)
        cls.stock = cls.warehouse.lot_stock_id
        cls.shelf = cls.env["stock.location"].create({
            "name": "Shelf", "usage": "internal", "location_id": cls.stock.id,
        })
        cls.dest = cls.env["stock.location"].create({
            "name": "Dest", "usage": "internal", "location_id": cls.warehouse.view_location_id.id,
        })
        cls.product = cls.env["product.product"].create({
            "name": "Lot product", "type": "product", "tracking": "lot",
        })
        cls.lot = cls.env["stock.lot"].create({
            "name": "LOT-1", "product_id": cls.product.id, "company_id": cls.company.id,
        })
        cls.env["stock.quant"]._update_available_quantity(cls.product, cls.shelf, 100.0, lot_id=cls.lot)

    def _transfer(self, qty):
        picking = self.env["stock.picking"].create({
            "picking_type_id": self.warehouse.int_type_id.id,
            "location_id": self.shelf.id,
            "location_dest_id": self.dest.id,
        })
        move = self.env["stock.move"].create({
            "name": self.product.name,
            "product_id": self.product.id,
            "product_uom_qty": qty,
            "product_uom": self.product.uom_id.id,
            "location_id": self.shelf.id,
            "location_dest_id": self.dest.id,
            "picking_id": picking.id,
        })
        picking.action_confirm()
        # Set the lot and quantity by hand, like the users do, regardless of the reservation.
        move.move_line_ids.unlink()
        self.env["stock.move.line"].create({
            "move_id": move.id,
            "picking_id": picking.id,
            "product_id": self.product.id,
            "product_uom_id": self.product.uom_id.id,
            "lot_id": self.lot.id,
            "quantity": qty,
            "location_id": self.shelf.id,
            "location_dest_id": self.dest.id,
        })
        move.picked = True
        return picking

    def _lot_qty(self, location):
        return self.product.with_context(location=location.id, lot_id=self.lot.id).qty_available

    def test_move_most_of_the_lot(self):
        """Moving 70% of the lot was blocked because the stock was discounted twice."""
        picking = self._transfer(70.0)
        picking.button_validate()
        self.assertEqual(picking.state, "done")
        self.assertEqual(self._lot_qty(self.shelf), 30.0)

    def test_move_the_whole_lot(self):
        picking = self._transfer(100.0)
        picking.button_validate()
        self.assertEqual(picking.state, "done")
        self.assertEqual(self._lot_qty(self.shelf), 0.0)

    def test_move_more_than_the_lot(self):
        picking = self._transfer(150.0)
        with self.assertRaises(ValidationError):
            picking.button_validate()
        self.assertNotEqual(picking.state, "done")
        self.assertEqual(self._lot_qty(self.shelf), 100.0)

    def test_two_transfers_together_over_the_lot(self):
        """Two transfers validated together are checked against the lot as a whole."""
        pickings = self._transfer(60.0) | self._transfer(60.0)
        with self.assertRaises(ValidationError):
            pickings.button_validate()
        self.assertEqual(self._lot_qty(self.shelf), 100.0)

    def test_disabled_allows_negative(self):
        self.company.not_allow_negative_stock_movement = False
        picking = self._transfer(150.0)
        picking.button_validate()
        self.assertEqual(picking.state, "done")
        self.assertEqual(self._lot_qty(self.shelf), -50.0)
