from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tools import float_compare

from .common import TestDonationCommon


@tagged("l10n_ve_donation", "donation_batch_entries", "-at_install", "post_install")
class TestDonationBatchEntries(TestDonationCommon):
    """Valuation entries of donation pickings validated together from the
    list: one entry per picking, as if each were validated alone.

    Covers: REQ-DON-040.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.donor = cls.env["res.partner"].create({"name": "Donor Batch Test"})
        cls.location_received = cls.env["stock.location"].create({
            "name": "Donations received batch",
            "usage": "inventory",
            "location_id": cls.warehouse_donation.view_location_id.id,
            "company_id": cls.company.id,
            "valuation_account_id": cls.account_income.id,
        })
        # A reception only is a donation received when the company has its accounts.
        cls.company.donation_income_account_ids = cls.account_income
        cls.picking_type_receipt = cls.env["stock.picking.type"].create({
            "name": "Donation Receipt Batch",
            "code": "incoming",
            "warehouse_id": cls.warehouse_donation.id,
            "sequence_code": "DBRCV",
            "default_location_src_id": cls.location_received.id,
            "default_location_dest_id": cls.warehouse_donation.lot_stock_id.id,
            "is_donation_picking_type": True,
        })

    def _receipt(self, quantity=2.0):
        product = self.product_storable
        dest = self.warehouse_donation.lot_stock_id
        return self.env["stock.picking"].create({
            "picking_type_id": self.picking_type_receipt.id,
            "location_id": self.location_received.id,
            "location_dest_id": dest.id,
            "partner_id": self.donor.id,
            "is_donation": True,
            "move_ids": [Command.create({
                "product_id": product.id,
                "product_uom_qty": quantity,
                "uom_id": product.uom_id.id,
                "location_id": self.location_received.id,
                "location_dest_id": dest.id,
            })],
        })

    def _validate_together(self, pickings):
        for picking in pickings:
            self._document_donation_reception(picking)
            if picking.picking_type_code == "outgoing":
                self._create_stock(
                    picking.move_ids.product_id, picking.move_ids.product_uom_qty, picking.location_id
                )
            picking.action_confirm()
            picking.action_assign()
            picking.move_ids.write({"picked": True})
            for move in picking.move_ids:
                move.quantity = move.product_uom_qty
        pickings.button_validate()
        for picking in pickings:
            self.assertEqual(picking.state, "done")

    def _entry(self, picking):
        entry = picking.move_ids.account_move_id
        self.assertEqual(len(entry), 1, "Each donation picking must have its own valuation entry.")
        return entry

    def _manager(self, login, manager):
        groups = (
            self.env.ref("base.group_user")
            | self.env.ref("account.group_account_invoice")
            | self.env.ref("stock.group_stock_user")
        )
        if manager:
            groups |= (
                self.env.ref("l10n_ve_donation.group_donation_manager")
                | self.env.ref("account.group_account_manager")
            )
        return self.env["res.users"].create({
            "name": login, "login": login, "company_id": self.company.id,
            "company_ids": [Command.set(self.company.ids)],
            "group_ids": [Command.set(groups.ids)],
        })

    def _assert_amounts(self, entry, expected_value):
        """The entry is balanced in both currencies and carries the value of
        its picking (company currency) with the foreign amounts at the rate
        of the entry date."""
        expected_value = abs(expected_value)
        rounding = self.company.currency_id.rounding
        foreign_rounding = self.company.foreign_currency_id.rounding
        self.assertEqual(entry.foreign_currency_id, self.company.foreign_currency_id)
        self.assertEqual(float_compare(sum(entry.line_ids.mapped("debit")), expected_value, precision_rounding=rounding), 0)
        self.assertEqual(float_compare(sum(entry.line_ids.mapped("credit")), expected_value, precision_rounding=rounding), 0)
        self.assertTrue(entry.foreign_rate)
        self.assertGreater(entry.foreign_debit, 0)
        self.assertEqual(float_compare(entry.foreign_debit, entry.foreign_credit, precision_rounding=foreign_rounding), 0)

    def test_01_two_deliveries_to_the_same_beneficiary_get_two_entries(self):
        first = self._create_donation_picking(quantity=2, partner=self.partner, reason="Reason one")
        second = self._create_donation_picking(quantity=3, partner=self.partner, reason="Reason two")
        self._validate_together(first | second)
        entry_one, entry_two = self._entry(first), self._entry(second)
        self.assertNotEqual(entry_one, entry_two)
        self.assertTrue(entry_one.is_donation and entry_two.is_donation)
        self.assertEqual(entry_one.ref, "Reason one")
        self.assertEqual(entry_two.ref, "Reason two")
        self.assertEqual(entry_one.state, "posted")
        self.assertEqual(entry_two.state, "posted")

    def test_02_each_entry_keeps_only_its_picking_with_its_amounts_in_both_currencies(self):
        first = self._create_donation_picking(quantity=2, partner=self.partner, reason="Reason one")
        second = self._create_donation_picking(quantity=3, partner=self.partner, reason="Reason two")
        self._validate_together(first | second)
        for picking in (first, second):
            entry = self._entry(picking)
            self.assertEqual(entry.stock_move_ids, picking.move_ids)
            # The header keeps the real counterparty: it is what the certificate shows.
            self.assertEqual(entry.partner_id, picking.partner_id)
            for line_name in entry.line_ids.mapped("name"):
                self.assertIn(picking.name, line_name)
            self._assert_amounts(entry, picking.move_ids.value)
        # 2 and 3 units at the same cost: the amounts are in the same proportion.
        self.assertAlmostEqual(self._entry(second).amount_total / self._entry(first).amount_total, 1.5, places=6)

    def test_03_two_deliveries_without_beneficiary_get_two_entries(self):
        first = self._create_donation_picking(quantity=1, reason="Only reason one")
        second = self._create_donation_picking(quantity=1, reason="Only reason two")
        self._validate_together(first | second)
        self.assertNotEqual(self._entry(first), self._entry(second))
        self.assertEqual(self._entry(first).ref, "Only reason one")
        self.assertEqual(self._entry(second).ref, "Only reason two")

    def test_04_a_delivery_validated_alone_keeps_its_one_entry(self):
        """Regression: the entry of a picking validated alone is the same."""
        picking = self._create_donation_picking(quantity=2, partner=self.partner, reason="Alone", validate=True)
        entry = self._entry(picking)
        self.assertTrue(entry.is_donation)
        self.assertEqual(entry.ref, "Alone")

    def test_05_a_delivery_and_a_reception_validated_together_get_two_entries(self):
        """Regression: they were already separated, and a reception stays a
        donation received (its entry is not the delivery's)."""
        delivery = self._create_donation_picking(quantity=2, partner=self.partner, reason="Delivery reason")
        reception = self._receipt(quantity=4)
        self._validate_together(delivery | reception)
        delivery_entry, reception_entry = self._entry(delivery), self._entry(reception)
        self.assertNotEqual(delivery_entry, reception_entry)
        self.assertTrue(delivery_entry.is_donation and reception_entry.is_donation)
        self.assertEqual(delivery_entry.ref, "Delivery reason")
        self.assertEqual(reception_entry.ref, reception.name)

    def test_06_a_reception_without_reason_keeps_the_picking_name_as_reference(self):
        first, second = self._receipt(quantity=1), self._receipt(quantity=2)
        self._validate_together(first | second)
        self.assertEqual(self._entry(first).ref, first.name)
        self.assertEqual(self._entry(second).ref, second.name)

    def test_07_a_delivery_without_reason_in_a_batch_keeps_the_picking_name_as_reference(self):
        """Without a reason the reference is the one of the core: the name of
        the picking, no longer the names of all the pickings of the batch."""
        first = self._create_donation_picking(quantity=1, partner=self.partner)
        second = self._create_donation_picking(quantity=1, partner=self.partner, reason="With reason")
        self._validate_together(first | second)
        self.assertEqual(self._entry(first).ref, first.name)
        self.assertEqual(self._entry(second).ref, "With reason")

    def test_08_the_batch_has_the_same_amounts_as_the_same_pickings_validated_alone(self):
        """Splitting the entries does not change what is posted: each entry of
        the batch has the same amounts, in both currencies and at the same
        rate, as the entry of an identical picking validated alone."""
        batch = (
            self._create_donation_picking(quantity=2, partner=self.partner, reason="Batch one")
            | self._create_donation_picking(quantity=3, partner=self.partner, reason="Batch two")
        )
        self._validate_together(batch)
        alone = [
            self._create_donation_picking(quantity=quantity, partner=self.partner, reason="Alone", validate=True)
            for quantity in (2, 3)
        ]
        rounding = self.company.currency_id.rounding
        for in_batch, separately in zip(batch, alone):
            batch_entry, alone_entry = self._entry(in_batch), self._entry(separately)
            self.assertEqual(batch_entry.foreign_rate, alone_entry.foreign_rate)
            self.assertEqual(batch_entry.foreign_inverse_rate, alone_entry.foreign_inverse_rate)
            self.assertEqual(batch_entry.foreign_currency_id, alone_entry.foreign_currency_id)
            self.assertEqual(batch_entry.date, alone_entry.date)
            self.assertEqual(float_compare(batch_entry.amount_total, alone_entry.amount_total, precision_rounding=rounding), 0)
            self.assertEqual(float_compare(
                batch_entry.foreign_debit, alone_entry.foreign_debit,
                precision_rounding=self.company.foreign_currency_id.rounding,
            ), 0)
            self.assertEqual(
                sorted(batch_entry.line_ids.account_id.ids), sorted(alone_entry.line_ids.account_id.ids)
            )

    def test_09_a_donation_manager_reverses_one_entry_of_the_batch_without_the_other(self):
        first = self._create_donation_picking(quantity=2, partner=self.partner, reason="Reason one")
        second = self._create_donation_picking(quantity=3, partner=self.partner, reason="Reason two")
        self._validate_together(first | second)
        entry_one, entry_two = self._entry(first), self._entry(second)
        manager = self._manager("batch.manager", manager=True)
        reversal = entry_one.with_user(manager)._reverse_moves()
        reversal.with_user(manager)._post()
        self.assertEqual(reversal.reversed_entry_id, entry_one)
        self.assertEqual(entry_one.reversal_move_ids, reversal)
        # The reversal has the same amounts, inverted, in both currencies.
        self.assertEqual(sum(reversal.line_ids.mapped("debit")), sum(entry_one.line_ids.mapped("credit")))
        self.assertEqual(sum(reversal.line_ids.mapped("credit")), sum(entry_one.line_ids.mapped("debit")))
        self.assertEqual(reversal.foreign_debit, entry_one.foreign_credit)
        self.assertEqual(reversal.foreign_credit, entry_one.foreign_debit)
        # The other entry of the batch is not touched.
        self.assertFalse(entry_two.reversal_move_ids)
        self.assertEqual(entry_two.state, "posted")

    def test_10_who_is_not_a_donation_manager_cannot_reverse_an_entry_of_the_batch(self):
        first = self._create_donation_picking(quantity=2, partner=self.partner, reason="Reason one")
        second = self._create_donation_picking(quantity=3, partner=self.partner, reason="Reason two")
        self._validate_together(first | second)
        entry_one = self._entry(first)
        other = self._manager("batch.other", manager=False)
        with self.assertRaisesRegex(UserError, "Only the Donation Manager"):
            entry_one.with_user(other)._reverse_moves()
        self.assertFalse(entry_one.reversal_move_ids)
