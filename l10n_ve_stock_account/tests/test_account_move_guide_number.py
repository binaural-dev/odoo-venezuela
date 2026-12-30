from odoo import Command
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestAccountMoveGuideNumber(TransactionCase):
    """`guide_number` of the invoice joins the guide numbers of its transfers
    that have one (a donation delivery has none)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        warehouse = cls.env["stock.warehouse"].search([("company_id", "=", cls.env.company.id)], limit=1)
        picking_type = warehouse.out_type_id
        vals = {
            "picking_type_id": picking_type.id,
            "location_id": picking_type.default_location_src_id.id,
            "location_dest_id": picking_type.default_location_dest_id.id or cls.env.ref("stock.stock_location_customers").id,
        }
        cls.picking_with_guide = cls.env["stock.picking"].create(vals)
        cls.picking_with_guide.guide_number = "G-1"
        cls.picking_without_guide = cls.env["stock.picking"].create(vals)
        cls.picking_without_guide.guide_number = False

    def _guide_number(self, pickings):
        move = self.env["account.move"].new({"picking_ids": [Command.set(pickings.ids)]})
        move._compute_guide_number()
        return move.guide_number

    def test_transfer_without_guide(self):
        self.assertFalse(self._guide_number(self.picking_without_guide))

    def test_transfers_with_and_without_guide(self):
        self.assertEqual(
            self._guide_number(self.picking_with_guide | self.picking_without_guide), "G-1")
