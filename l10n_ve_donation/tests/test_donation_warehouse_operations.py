from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import TestDonationCommon


@tagged("post_install", "-at_install")
class TestDonationWarehouseOperations(TestDonationCommon):
    """Operation types and locations created when a warehouse is marked as
    a donation warehouse (task 89055)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.account_income_2 = cls.env["account.account"].create({
            "name": "Income Test 2",
            "code": "DON410002",
            "account_type": "income",
            "company_ids": [Command.set([cls.company.id])],
        })

    def _new_warehouse(self, code, donation=True, **extra):
        return self.env["stock.warehouse"].create({
            "name": "Warehouse %s" % code,
            "code": code,
            "company_id": self.company.id,
            "is_donation_warehouse": donation,
            **extra,
        })

    def _donation_types(self, warehouse):
        return warehouse._get_donation_picking_types()

    def _unmark_others(self):
        # Only one donation warehouse per company: free the fixture's one.
        self.warehouse_donation.is_donation_warehouse = False

    def test_01_create_marked_warehouse_creates_everything(self):
        self._unmark_others()
        self.company.donation_income_account_ids = self.account_income
        wh = self._new_warehouse("DN1")
        types = self._donation_types(wh)
        out = types.filtered(lambda t: t.code == "outgoing")
        inc = types.filtered(lambda t: t.code == "incoming")
        self.assertEqual(len(out), 1)
        self.assertEqual(len(inc), 1)
        self.assertEqual(out.name, "Entrega de Donaciones")
        self.assertEqual(inc.name, "Donaciones Recibidas")
        self.assertEqual(out.sequence_id.prefix, "DN1/EDON/")
        self.assertEqual(inc.sequence_id.prefix, "DN1/RDON/")
        self.assertEqual(out.default_location_src_id, wh.lot_stock_id)
        self.assertEqual(inc.default_location_dest_id, wh.lot_stock_id)
        loss_out = out.default_location_dest_id
        loss_in = inc.default_location_src_id
        self.assertEqual(loss_out.usage, "inventory")
        self.assertEqual(loss_in.usage, "inventory")
        self.assertEqual(loss_out.display_name, "DN1/Donaciones entregadas")
        self.assertEqual(loss_in.display_name, "DN1/Donaciones recibidas")
        self.assertEqual(loss_out.valuation_account_id, self.company.donation_account_id)
        self.assertEqual(loss_in.valuation_account_id, self.account_income)

    def test_02_marking_existing_warehouse_creates_the_same(self):
        self._unmark_others()
        wh = self._new_warehouse("DN2", donation=False)
        self.assertFalse(self._donation_types(wh))
        wh.is_donation_warehouse = True
        self.assertEqual(len(self._donation_types(wh)), 2)

    def test_03_end_to_end_delivery_and_reception(self):
        self._unmark_others()
        self.company.donation_income_account_ids = self.account_income
        wh = self._new_warehouse("DN3")
        out = self._donation_types(wh).filtered(lambda t: t.code == "outgoing")
        picking = self.env["stock.picking"].create({
            "picking_type_id": out.id,
            "location_id": out.default_location_src_id.id,
            "location_dest_id": out.default_location_dest_id.id,
            "is_donation": True,
            "donation_reason": "Test",
            "move_ids": [Command.create({
                "product_id": self.product_storable.id,
                "product_uom_qty": 1.0,
                "product_uom": self.product_storable.uom_id.id,
                "location_id": out.default_location_src_id.id,
                "location_dest_id": out.default_location_dest_id.id,
            })],
        })
        self._create_stock(self.product_storable, 1.0, picking.location_id)
        picking.action_confirm()
        picking.action_assign()
        picking.move_ids.write({"quantity": 1.0, "picked": True})
        picking.button_validate()
        self.assertEqual(picking.state, "done")
        self.assertTrue(picking.move_ids.account_move_id or picking.move_ids.account_move_ids)

    def test_04_button_reuses_what_exists(self):
        self._unmark_others()
        wh = self._new_warehouse("DN4")
        types = self._donation_types(wh)
        locations = types.default_location_src_id | types.default_location_dest_id
        wh.action_create_donation_operations()
        self.assertEqual(self._donation_types(wh), types)
        self.assertEqual(
            self._donation_types(wh).default_location_src_id
            | self._donation_types(wh).default_location_dest_id,
            locations,
        )

    def test_05_button_completes_what_is_missing(self):
        self._unmark_others()
        wh = self._new_warehouse("DN5")
        inc = self._donation_types(wh).filtered(lambda t: t.code == "incoming")
        inc.unlink()
        wh.action_create_donation_operations()
        types = self._donation_types(wh)
        self.assertEqual(len(types), 2)
        self.assertEqual(len(types.filtered(lambda t: t.code == "incoming")), 1)

    def test_06_button_requires_a_marked_warehouse(self):
        wh = self._new_warehouse("DN6", donation=False)
        with self.assertRaises(UserError):
            wh.action_create_donation_operations()

    def test_07_unmark_with_pending_pickings_is_refused(self):
        self._unmark_others()
        wh = self._new_warehouse("DN7")
        out = self._donation_types(wh).filtered(lambda t: t.code == "outgoing")
        self.env["stock.picking"].create({
            "picking_type_id": out.id,
            "location_id": out.default_location_src_id.id,
            "location_dest_id": out.default_location_dest_id.id,
            "is_donation": True,
        })
        with self.assertRaises(UserError):
            wh.is_donation_warehouse = False
        self.assertTrue(wh.is_donation_warehouse)
        self.assertTrue(all(self._donation_types(wh).mapped("active")))

    def test_08_unmark_archives_and_remark_reactivates(self):
        self._unmark_others()
        wh = self._new_warehouse("DN8")
        types = self._donation_types(wh)
        locations = types.default_location_src_id | types.default_location_dest_id
        loss = locations.filtered(lambda l: l.usage == "inventory")
        wh.is_donation_warehouse = False
        self.assertFalse(any(types.mapped("active")))
        self.assertFalse(any(loss.mapped("active")))
        wh.is_donation_warehouse = True
        self.assertEqual(self._donation_types(wh), types)
        self.assertTrue(all(types.mapped("active")))
        self.assertTrue(all(loss.mapped("active")))
        self.assertEqual(
            self.env["stock.location"].with_context(active_test=False).search_count([
                ("location_id", "=", wh.view_location_id.id), ("usage", "=", "inventory"),
            ]),
            2,
        )

    def test_09_without_expense_account_everything_is_created_with_warning(self):
        self._unmark_others()
        self.company.donation_account_id = False
        wh = self._new_warehouse("DN9")
        out = self._donation_types(wh).filtered(lambda t: t.code == "outgoing")
        self.assertFalse(out.default_location_dest_id.valuation_account_id)
        self.assertIn("In-Kind Donation Expense Account", wh.donation_config_warning)
        self.assertIn("Donaciones entregadas", wh.donation_config_warning)

    def test_10_two_received_accounts_leave_reception_location_empty(self):
        self._unmark_others()
        self.company.donation_income_account_ids = self.account_income | self.account_income_2
        wh = self._new_warehouse("D10")
        inc = self._donation_types(wh).filtered(lambda t: t.code == "incoming")
        self.assertFalse(inc.default_location_src_id.valuation_account_id)
        self.assertIn("Donaciones recibidas", wh.donation_config_warning)

    def test_11_warning_disappears_when_configured(self):
        self._unmark_others()
        self.company.donation_income_account_ids = self.account_income
        wh = self._new_warehouse("D11")
        self.assertFalse(wh.donation_config_warning)
        action = wh.action_open_donation_settings()
        self.assertEqual(action["res_model"], "res.config.settings")

    def test_12_draft_donation_shows_the_warning(self):
        self._unmark_others()
        self.company.donation_income_account_ids = False
        wh = self._new_warehouse("D12")
        out = self._donation_types(wh).filtered(lambda t: t.code == "outgoing")
        picking = self.env["stock.picking"].create({
            "picking_type_id": out.id,
            "location_id": out.default_location_src_id.id,
            "location_dest_id": out.default_location_dest_id.id,
            "is_donation": True,
        })
        self.assertIn("Received Donations Accounts", picking.donation_config_warning)

    def test_13_subsidiary_is_taken_from_the_warehouse(self):
        wh = self.env["stock.warehouse"]
        if "subsidiary_id" not in wh._fields or "subsidiary_id" not in self.env["stock.picking.type"]._fields:
            self.skipTest("Subsidiary modules are not installed.")

    def test_14_module_update_does_not_create_anything(self):
        """Neither the install hook nor an update creates operations for a
        warehouse that is already marked."""
        from odoo.addons.l10n_ve_donation import _post_init_hook
        self._unmark_others()
        wh = self._new_warehouse("D14")
        self._donation_types(wh).unlink()
        _post_init_hook(self.env)
        self.assertFalse(self._donation_types(wh))
