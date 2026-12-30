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
        # Outside the warehouse, under Inventory adjustment, named with the code.
        adjustment = wh._get_inventory_adjustment_location()
        self.assertEqual(loss_out.location_id, adjustment)
        self.assertEqual(loss_in.location_id, adjustment)
        self.assertEqual(loss_out.name, "DN1 - Donaciones entregadas")
        self.assertEqual(loss_in.name, "DN1 - Donaciones recibidas")
        self.assertFalse(wh._is_inside_warehouse(loss_out))
        self.assertFalse(wh._is_inside_warehouse(loss_in))
        self.assertEqual(loss_out.valuation_account_id, self.company.donation_account_id)
        self.assertEqual(loss_in.valuation_account_id, self.account_income)

    def test_02_marking_existing_warehouse_creates_the_same(self):
        self._unmark_others()
        wh = self._new_warehouse("DN2", donation=False)
        self.assertFalse(self._donation_types(wh))
        wh.is_donation_warehouse = True
        self.assertEqual(len(self._donation_types(wh)), 2)

    def _validate_picking(self, picking, quantity=1.0):
        picking.action_confirm()
        picking.action_assign()
        for move in picking.move_ids:
            move.quantity = quantity
            move.picked = True
        picking.button_validate()
        return picking

    def _delivery(self, warehouse, quantity=1.0, create_stock=True):
        out = self._donation_types(warehouse).filtered(lambda t: t.code == "outgoing")
        picking = self.env["stock.picking"].create({
            "picking_type_id": out.id,
            "location_id": out.default_location_src_id.id,
            "location_dest_id": out.default_location_dest_id.id,
            "is_donation": True,
            "donation_reason": "Test",
            "move_ids": [Command.create({
                "product_id": self.product_storable.id,
                "product_uom_qty": quantity,
                "product_uom": self.product_storable.uom_id.id,
                "location_id": out.default_location_src_id.id,
                "location_dest_id": out.default_location_dest_id.id,
            })],
        })
        if create_stock:
            self._create_stock(self.product_storable, quantity, picking.location_id)
        return picking

    def _reception_to(self, warehouse, quantity=1.0):
        inc = self._donation_types(warehouse).filtered(lambda t: t.code == "incoming")
        picking = self.env["stock.picking"].create({
            "picking_type_id": inc.id,
            "location_id": inc.default_location_src_id.id,
            "location_dest_id": inc.default_location_dest_id.id,
            "partner_id": self.partner.id,
            "is_donation": True,
            "move_ids": [Command.create({
                "product_id": self.product_storable.id,
                "product_uom_qty": quantity,
                "product_uom": self.product_storable.uom_id.id,
                "location_id": inc.default_location_src_id.id,
                "location_dest_id": inc.default_location_dest_id.id,
            })],
        })
        return self._document_donation_reception(picking)

    def _assert_entry(self, entry, debit_account, credit_account, amount):
        """The entry has one debit line on `debit_account` and one credit
        line on `credit_account`, both for `amount`, and it is balanced."""
        self.assertTrue(entry, "The validation must create a journal entry.")
        debit = entry.line_ids.filtered(lambda line: line.account_id == debit_account)
        credit = entry.line_ids.filtered(lambda line: line.account_id == credit_account)
        self.assertAlmostEqual(sum(debit.mapped("debit")), amount, places=2)
        self.assertAlmostEqual(sum(credit.mapped("credit")), amount, places=2)
        self.assertAlmostEqual(sum(entry.line_ids.mapped("debit")), amount, places=2)
        self.assertAlmostEqual(sum(entry.line_ids.mapped("credit")), amount, places=2)
        # Alternate currency: with the foreign cost module the entry is also
        # balanced in the alternate currency, line by line of the same accounts.
        if "foreign_debit" in entry.line_ids._fields:
            self.assertAlmostEqual(
                sum(entry.line_ids.mapped("foreign_debit")),
                sum(entry.line_ids.mapped("foreign_credit")),
                places=2,
            )

    def test_03_delivery_entry_uses_the_donation_accounts(self):
        self._unmark_others()
        self.company.donation_income_account_ids = self.account_income
        wh = self._new_warehouse("DN3")
        picking = self._validate_picking(self._delivery(wh))
        self.assertEqual(picking.state, "done")
        out_location = self._donation_types(wh).filtered(
            lambda t: t.code == "outgoing").default_location_dest_id
        self.assertEqual(out_location.valuation_account_id, self.account_expense)
        # 1 unit at the standard cost of 15: expense of the donation against
        # the stock valuation account of the product.
        self._assert_entry(
            picking.move_ids.account_move_id, self.account_expense, self.account_stock, 15.0,
        )

    def test_03b_reception_entry_uses_the_donation_accounts(self):
        self._unmark_others()
        self.company.donation_income_account_ids = self.account_income
        wh = self._new_warehouse("D3B")
        picking = self._validate_picking(self._reception_to(wh))
        self.assertEqual(picking.state, "done")
        in_location = self._donation_types(wh).filtered(
            lambda t: t.code == "incoming").default_location_src_id
        self.assertEqual(in_location.valuation_account_id, self.account_income)
        # 1 unit declared at 15: stock valuation account against the income
        # of the donations received.
        self._assert_entry(
            picking.move_ids.account_move_id, self.account_stock, self.account_income, 15.0,
        )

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
        with self.assertRaises(UserError) as singular:
            wh.is_donation_warehouse = False
        self.assertIn("1 pending transfer ", singular.exception.args[0])
        self.assertTrue(wh.is_donation_warehouse)
        self.assertTrue(all(self._donation_types(wh).mapped("active")))
        self.env["stock.picking"].create({
            "picking_type_id": out.id,
            "location_id": out.default_location_src_id.id,
            "location_dest_id": out.default_location_dest_id.id,
            "is_donation": True,
        })
        with self.assertRaises(UserError) as plural:
            wh.is_donation_warehouse = False
        self.assertIn("2 pending transfers", plural.exception.args[0])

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
                ("location_id", "=", wh._get_inventory_adjustment_location().id),
                ("name", "=like", "D%s - %%" % "N8"),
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
        """The subsidiary of the entries of a donation comes from the warehouse
        of the locations of the movement: the locations and the operation types
        created here carry no subsidiary of their own."""
        Warehouse = self.env["stock.warehouse"]
        Move = self.env["stock.move"]
        if "subsidiary_id" not in Warehouse._fields or "subsidiary_origin_id" not in Move._fields:
            self.skipTest("The subsidiary stock module is not installed.")
        self._unmark_others()
        plan = self.env["account.analytic.plan"].create({"name": "Donation Subsidiary Plan"})
        subsidiary = self.env["account.analytic.account"].create({
            "name": "Donation Subsidiary Test",
            "plan_id": plan.id,
            "is_subsidiary": True,
            "company_id": self.company.id,
        })
        wh = self._new_warehouse("D13", subsidiary_id=subsidiary.id)
        self.assertNotIn("subsidiary_id", self.env["stock.location"]._fields)
        picking = self._validate_picking(self._delivery(wh))
        self.assertEqual(picking.move_ids.subsidiary_origin_id, subsidiary)

    # ------------------------------------------------------------------
    # Review of the PR: what the first version left open
    # ------------------------------------------------------------------
    def test_15_unmark_keeps_active_the_locations_with_movements(self):
        """The periodic inventory closing of the core searches the locations
        without archived ones: the location of a donation already made must
        stay active, so the donation is still in the next closing."""
        self._unmark_others()
        wh = self._new_warehouse("D15")
        types = self._donation_types(wh)
        out_location = types.filtered(lambda t: t.code == "outgoing").default_location_dest_id
        in_location = types.filtered(lambda t: t.code == "incoming").default_location_src_id
        self._validate_picking(self._delivery(wh))
        wh.is_donation_warehouse = False
        self.assertFalse(any(self._donation_types(wh).mapped("active")))
        found = self.env["stock.location"].search([("id", "in", (out_location | in_location).ids)])
        self.assertEqual(found, out_location, "Only the location with movements stays active.")
        wh.is_donation_warehouse = True
        self.assertEqual(self._donation_types(wh), types)
        self.assertTrue(all((out_location | in_location).mapped("active")))

    def test_16_button_replaces_the_locations_that_are_not_donation_ones(self):
        """A donation operation type that points to Partners/Vendors or to
        Inventory adjustment (shared by the whole company) is never reused nor
        given a donation account: the button gives it the own location."""
        self._unmark_others()
        self.company.donation_income_account_ids = self.account_income
        wh = self._new_warehouse("D16")
        types = self._donation_types(wh)
        out = types.filtered(lambda t: t.code == "outgoing")
        inc = types.filtered(lambda t: t.code == "incoming")
        vendors = self.env.ref("stock.stock_location_suppliers")
        adjustment = self.env["stock.location"].search([
            ("usage", "=", "inventory"), ("company_id", "=", False),
        ], limit=1) or self.env["stock.location"].create({
            "name": "Inventory adjustment (test)", "usage": "inventory",
        })
        vendors_account = vendors.valuation_account_id
        adjustment_account = adjustment.valuation_account_id
        inc.default_location_src_id = vendors
        out.default_location_dest_id = adjustment
        self.assertIn("Create Donation Operations", wh.donation_config_warning)
        self.assertNotIn("account of the location", wh.donation_config_warning)
        wh.action_create_donation_operations()
        # The notice is not stored: it is evaluated on each read (in the form,
        # on each request); here the cache of the transaction is dropped.
        wh.invalidate_recordset(["donation_config_warning"])
        self.assertFalse(wh.donation_config_warning)
        self.assertTrue(wh._is_donation_location(inc.default_location_src_id, False))
        self.assertTrue(wh._is_donation_location(out.default_location_dest_id, True))
        self.assertEqual(inc.default_location_src_id.valuation_account_id, self.account_income)
        self.assertEqual(out.default_location_dest_id.valuation_account_id, self.account_expense)
        self.assertEqual(vendors.valuation_account_id, vendors_account)
        self.assertEqual(adjustment.valuation_account_id, adjustment_account)

    def test_20_shared_inventory_loss_locations_with_donation_account_are_accepted(self):
        """An Inventory Loss location outside the warehouse is accepted when
        its account is the configured one (expense for the delivery, income
        for the reception): no notice, the button keeps it and it is not
        archived on unmark. Without account or with another one it is rejected
        and the notice names it."""
        self._unmark_others()
        self.company.donation_income_account_ids = self.account_income
        wh = self._new_warehouse("D20")
        types = self._donation_types(wh)
        out = types.filtered(lambda t: t.code == "outgoing")
        inc = types.filtered(lambda t: t.code == "incoming")
        Location = self.env["stock.location"]
        shared_out = Location.create({
            "name": "Shared delivered", "usage": "inventory",
            "valuation_account_id": self.account_expense.id,
        })
        shared_in = Location.create({
            "name": "Shared received", "usage": "inventory",
            "valuation_account_id": self.account_income.id,
        })
        out.default_location_dest_id = shared_out
        inc.default_location_src_id = shared_in
        wh.invalidate_recordset(["donation_config_warning"])
        self.assertFalse(wh.donation_config_warning)
        wh.action_create_donation_operations()
        self.assertEqual(out.default_location_dest_id, shared_out)
        self.assertEqual(inc.default_location_src_id, shared_in)
        # Same accounts swapped, no account and a Vendors one: rejected.
        bad_out = Location.create({
            "name": "No account", "usage": "inventory",
        })
        out.default_location_dest_id = bad_out
        inc.default_location_src_id = self.env.ref("stock.stock_location_suppliers")
        wh.invalidate_recordset(["donation_config_warning"])
        self.assertIn("the location %s is not one" % bad_out.display_name, wh.donation_config_warning)
        self.assertIn("the location Vendors is not one", wh.donation_config_warning)
        shared_in.valuation_account_id = self.account_expense
        inc.default_location_src_id = shared_in
        wh.invalidate_recordset(["donation_config_warning"])
        self.assertIn("Shared received", wh.donation_config_warning)
        # Unmarking never archives the shared locations.
        out.default_location_dest_id = shared_out
        wh.is_donation_warehouse = False
        self.assertTrue(shared_out.active)

    def test_21_cancelled_moves_do_not_keep_the_location_active(self):
        self._unmark_others()
        wh = self._new_warehouse("D21")
        types = self._donation_types(wh)
        in_location = types.filtered(lambda t: t.code == "incoming").default_location_src_id
        out_location = types.filtered(lambda t: t.code == "outgoing").default_location_dest_id
        picking = self._delivery(wh)
        picking.action_cancel()
        self.assertEqual(picking.move_ids.state, "cancel")
        wh.is_donation_warehouse = False
        self.assertFalse(in_location.active)
        self.assertFalse(out_location.active)

    def test_22_button_moves_the_locations_inside_the_warehouse(self):
        """The locations inside the warehouse are added to the On Hand
        quantity: the button moves them under Inventory adjustment, without
        creating others nor changing their accounts."""
        self._unmark_others()
        self.company.donation_income_account_ids = self.account_income
        wh = self._new_warehouse("D22")
        types = self._donation_types(wh)
        out = types.filtered(lambda t: t.code == "outgoing")
        inc = types.filtered(lambda t: t.code == "incoming")
        loss_out = out.default_location_dest_id
        loss_in = inc.default_location_src_id
        Location = self.env["stock.location"]
        old_names = []
        for location, name in ((loss_out, "Donaciones entregadas"), (loss_in, "Donaciones recibidas")):
            location.write({"location_id": wh.view_location_id.id, "name": name})
            old_names.append(name)
        wh.invalidate_recordset(["donation_config_warning"])
        self.assertIn("Donaciones entregadas", wh.donation_config_warning)
        accounts = (loss_out.valuation_account_id, loss_in.valuation_account_id)
        total = Location.with_context(active_test=False).search_count([("usage", "=", "inventory")])
        wh.action_create_donation_operations()
        wh.invalidate_recordset(["donation_config_warning"])
        self.assertFalse(wh.donation_config_warning)
        adjustment = wh._get_inventory_adjustment_location()
        self.assertEqual(out.default_location_dest_id, loss_out)
        self.assertEqual(inc.default_location_src_id, loss_in)
        self.assertEqual(loss_out.location_id, adjustment)
        self.assertEqual(loss_in.location_id, adjustment)
        self.assertEqual(loss_out.name, "D22 - Donaciones entregadas")
        self.assertEqual((loss_out.valuation_account_id, loss_in.valuation_account_id), accounts)
        self.assertEqual(
            Location.with_context(active_test=False).search_count([("usage", "=", "inventory")]),
            total, "No location is created.",
        )

    def test_23_on_hand_quantity_follows_the_donations(self):
        """Receiving 10 and delivering 2 leaves 8 On Hand in the warehouse."""
        self._unmark_others()
        self.company.donation_income_account_ids = self.account_income
        wh = self._new_warehouse("D23")
        product = self.product_storable.with_context(warehouse_id=wh.id)
        before = product.qty_available
        self._validate_picking(self._reception_to(wh, 10), 10)
        self._validate_picking(self._delivery(wh, 2, create_stock=False), 2)
        self.assertEqual(product.qty_available - before, 8)

    def test_17_button_completes_an_empty_account_and_keeps_the_existing_one(self):
        self._unmark_others()
        self.company.donation_account_id = False
        self.company.donation_income_account_ids = self.account_income
        wh = self._new_warehouse("D17")
        types = self._donation_types(wh)
        out_location = types.filtered(lambda t: t.code == "outgoing").default_location_dest_id
        in_location = types.filtered(lambda t: t.code == "incoming").default_location_src_id
        self.assertFalse(out_location.valuation_account_id)
        # The company is configured afterwards: the location stays empty and
        # the notice keeps asking for it, until the button completes it.
        self.company.donation_account_id = self.account_expense
        self.assertIn("the account of the location", wh.donation_config_warning)
        # An account already set is never overwritten by the button.
        in_location.valuation_account_id = self.account_income_2
        wh.action_create_donation_operations()
        self.assertEqual(out_location.valuation_account_id, self.account_expense)
        self.assertEqual(in_location.valuation_account_id, self.account_income_2)
        wh.invalidate_recordset(["donation_config_warning"])
        self.assertIn("not one of the Received Donations Accounts", wh.donation_config_warning)

    def test_18_notice_detects_an_account_that_is_no_longer_the_company_one(self):
        self._unmark_others()
        self.company.donation_income_account_ids = self.account_income
        expense_b = self.env["account.account"].create({
            "name": "Expense Test B",
            "code": "DON610002",
            "account_type": "expense",
            "company_ids": [Command.set([self.company.id])],
        })
        self.company.donation_expense_account_ids = self.account_expense | expense_b
        wh = self._new_warehouse("D18")
        out_location = self._donation_types(wh).filtered(
            lambda t: t.code == "outgoing").default_location_dest_id
        self.assertEqual(out_location.valuation_account_id, self.account_expense)
        self.assertFalse(wh.donation_config_warning)
        # The company changes its expense account: the location keeps the old
        # one (it is not propagated: in periodic valuation it would change the
        # account of movements not closed yet) and the notice shows it.
        self.company.with_context(donation_defer_account_check=True).write({
            "donation_expense_account_ids": [Command.set(expense_b.ids)],
            "donation_account_id": expense_b.id,
        })
        self.assertIn("which is not a donation expense account", wh.donation_config_warning)
        wh.action_create_donation_operations()
        self.assertEqual(out_location.valuation_account_id, self.account_expense)

    def test_19_child_company_without_own_account_gets_the_notice(self):
        """The donation accounts are the ones of the company of the warehouse,
        not the ones of the parent company: a child company without its own
        accounts gets empty locations and the pending configuration notice."""
        child = self.env["res.company"].create({
            "name": "Donation Child Company",
            "parent_id": self.company.id,
        })
        self.assertFalse(child.donation_account_id)
        wh = self.env["stock.warehouse"].with_company(child).create({
            "name": "Child Donation Warehouse",
            "code": "CHD",
            "company_id": child.id,
            "is_donation_warehouse": True,
        })
        out_location = self._donation_types(wh).filtered(
            lambda t: t.code == "outgoing").default_location_dest_id
        self.assertFalse(out_location.valuation_account_id)
        self.assertIn("In-Kind Donation Expense Account", wh.donation_config_warning)

    def test_14_module_update_does_not_create_anything(self):
        """Neither the install hook nor an update creates operations for a
        warehouse that is already marked."""
        from odoo.addons.l10n_ve_donation import _post_init_hook
        self._unmark_others()
        wh = self._new_warehouse("D14")
        self._donation_types(wh).unlink()
        _post_init_hook(self.env)
        self.assertFalse(self._donation_types(wh))
