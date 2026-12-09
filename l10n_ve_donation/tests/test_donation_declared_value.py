import re

from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tools import float_compare

from .common import TestDonationReceptionCommon


@tagged("l10n_ve_donation", "donation_declared_value", "-at_install", "post_install")
class TestDonationDeclaredValue(TestDonationReceptionCommon):
    """Value of a donation reception: the declared unit value of each line
    (with the support of the document) is the value of the move, the entry
    and the average cost; a line without a reliable value enters only in
    units.

    Covers: REQ-DON-041 to REQ-DON-044 (declared value, support, no reliable value, certificate).
    """

    def _assert_value(self, actual, expected):
        self.assertEqual(
            float_compare(actual, expected, precision_rounding=self.company.currency_id.rounding), 0,
            "%s is not %s" % (actual, expected),
        )

    def _entry(self, picking):
        entry = picking.move_ids.account_move_id
        self.assertEqual(len(entry), 1, "The reception must have one valuation entry.")
        return entry

    def test_01_a_product_without_cost_enters_at_the_declared_value(self):
        """Never bought product (cost 0): 10 u declared at 3.000 enter with 30.000."""
        picking = self._support(self._reception(quantity=10, price=3000.0))
        self._validate(picking)
        self.assertEqual(picking.state, "done")
        self._assert_value(picking.move_ids.value, 30000.0)
        entry = self._entry(picking)
        self.assertTrue(entry.is_donation)
        self._assert_value(sum(entry.line_ids.mapped("debit")), 30000.0)
        self._assert_value(sum(entry.line_ids.mapped("credit")), 30000.0)
        income = entry.line_ids.filtered(lambda line: line.account_id == self.account_income)
        self._assert_value(sum(income.mapped("credit")), 30000.0)

    def test_02_the_average_cost_is_recomputed_with_the_declared_value(self):
        """10 u at 5.000 in stock and 10 u declared at 4.000: the cost is 4.500."""
        self.product_average.standard_price = 5000.0
        self._stock_in(self.product_average, 10)
        self.assertEqual(self.product_average.standard_price, 5000.0)
        picking = self._support(self._reception(quantity=10, price=4000.0))
        self._validate(picking)
        self._assert_value(picking.move_ids.value, 40000.0)
        self.assertAlmostEqual(self.product_average.standard_price, 4500.0, places=2)

    def test_03_the_declared_value_replaces_the_cost_of_the_product(self):
        """With a cost loaded, the receipt no longer enters at the cost."""
        self.product_average.standard_price = 5000.0
        picking = self._support(self._reception(quantity=10, price=4000.0))
        self._validate(picking)
        self._assert_value(picking.move_ids.value, 40000.0)

    def test_04_a_line_without_declared_value_is_rejected(self):
        for price in (None, 0.0, -10.0):
            picking = self._support(self._reception(quantity=10, price=price))
            with self.assertRaisesRegex(UserError, "declared"):
                self._validate(picking)
            self.assertNotEqual(picking.state, "done")

    def test_05_the_support_is_required(self):
        picking = self._reception(quantity=10, price=3000.0)
        with self.assertRaisesRegex(UserError, "support"):
            self._validate(picking)
        picking.donation_support_type = "act"
        with self.assertRaisesRegex(UserError, "support"):
            self._validate(picking)
        self._support(picking, "invoice")
        self._validate(picking)
        self.assertEqual(picking.state, "done")

    def test_06_the_support_accepts_more_than_one_document(self):
        picking = self._support(self._reception(quantity=1, price=3000.0))
        extra = self.env["ir.attachment"].create({"name": "photo.png", "raw": b"x", "res_model": "stock.picking", "res_id": picking.id})
        picking.donation_support_attachment_ids = [(4, extra.id)]
        self.assertEqual(len(picking.donation_support_attachment_ids), 2)
        self._validate(picking)
        self.assertEqual(picking.state, "done")

    def test_07_without_a_reliable_value_the_units_enter_without_value_or_entry(self):
        location = self.warehouse_donation.lot_stock_id
        quant = self.env["stock.quant"]
        stock_before = quant._get_available_quantity(self.product_average, location)
        picking = self._support(self._reception(
            quantity=5, no_reliable=True, reason="Donated without any document"))
        self._validate(picking)
        self.assertEqual(picking.state, "done")
        self.assertEqual(picking.move_ids.value, 0.0)
        self.assertEqual(quant._get_available_quantity(self.product_average, location), stock_before + 5)
        self.assertFalse(picking.move_ids.account_move_id)

    def test_08_without_a_reliable_value_needs_a_justification(self):
        for reason in (None, "", "   "):
            picking = self._support(self._reception(quantity=5, no_reliable=True, reason=reason))
            with self.assertRaisesRegex(UserError, "justification"):
                self._validate(picking)

    def test_09_without_a_reliable_value_is_blocked_for_a_product_that_is_bought(self):
        buyable = self._new_product("Buyable Product", self.categ_average, purchase_ok=True)
        picking = self._support(self._reception(
            product=buyable, quantity=5, no_reliable=True, reason="No document"))
        with self.assertRaisesRegex(UserError, "bought"):
            self._validate(picking)

    def test_10_a_mixed_reception_only_makes_the_entry_of_the_valued_lines(self):
        no_value = self._new_product("No Value Product", self.categ_average, purchase_ok=False)
        picking = self._reception(
            quantity=10, price=3000.0, extra_lines=[(no_value, 2, 0.0)])
        picking.move_ids[1].write({"donation_no_reliable_value": True, "donation_no_value_reason": "No document"})
        self._support(picking)
        self._validate(picking)
        entry = self._entry(picking)
        self._assert_value(sum(entry.line_ids.mapped("debit")), 30000.0)
        self.assertEqual(picking.move_ids[1].value, 0.0)

    def test_11_two_lines_of_the_same_product_keep_their_own_value(self):
        picking = self._reception(quantity=4, price=3000.0, extra_lines=[(self.product_average, 6, 2000.0)])
        picking.action_confirm()
        self.assertEqual(len(picking.move_ids), 2, "Lines with a different declared value must not be merged.")
        self.assertEqual(sorted(picking.move_ids.mapped("donation_price_unit")), [2000.0, 3000.0])

    def test_12_a_backorder_keeps_the_declared_value(self):
        picking = self._support(self._reception(quantity=10, price=3000.0))
        self._validate(picking, backorder=True)
        self.assertEqual(picking.state, "done")
        backorder = self.env["stock.picking"].search([("backorder_id", "=", picking.id)])
        self.assertTrue(backorder)
        self.assertEqual(backorder.move_ids.donation_price_unit, 3000.0)

    def test_13_the_declared_value_is_per_unit_of_the_unit_of_measure_of_the_line(self):
        """A dozen declared at 12.000 is 12.000 in total for 12 units."""
        dozen = self.env.ref("uom.product_uom_dozen")
        picking = self._support(self._reception(quantity=1, price=12000.0, uom=dozen))
        self._validate(picking)
        self._assert_value(picking.move_ids.value, 12000.0)

    def test_14_a_regular_receipt_is_not_changed(self):
        """The declared value only is for a donation reception."""
        self.product_average.standard_price = 5000.0
        picking = self._stock_in(self.product_average, 10)
        self._assert_value(picking.move_ids.value, 50000.0)

    def test_15_without_the_donation_accounts_the_values_are_rejected(self):
        """A company without the received donations accounts does not receive donations:
        a value that would be ignored in silence is not accepted."""
        self.company.donation_income_account_ids = False
        with_value = self._support(self._reception(quantity=10, price=3000.0))
        with self.assertRaisesRegex(UserError, "accounts"):
            self._validate(with_value)
        without_value = self._reception(quantity=10)
        self._validate(without_value)
        self.assertEqual(without_value.state, "done")

    def test_16_the_proposal_is_the_cost_of_the_product(self):
        self.product_average.standard_price = 5000.0
        move = self.env["stock.move"].new({
            "picking_type_id": self.picking_type_receipt.id,
            "product_id": self.product_average.id,
            "product_uom": self.product_average.uom_id.id,
            "company_id": self.company.id,
        })
        move._onchange_donation_product_id()
        self.assertEqual(move.donation_price_unit, 5000.0)

    def _document_text(self, xmlid, picking):
        report = self.env.ref(xmlid)
        html, _ = report._render_qweb_html(report.report_name, picking.ids)
        text = re.sub(r"<[^>]+>", " ", html.decode() if isinstance(html, bytes) else html)
        return re.sub(r"\s+", " ", text)

    def test_17_the_certificate_shows_the_declared_value(self):
        picking = self._support(self._reception(quantity=10, price=3000.0))
        self._validate(picking)
        text = self._document_text("l10n_ve_donation.action_donation_certificate_stock_picking", picking)
        self.assertIn("Declared Unit Value", text)
        self.assertIn("Donation Value", text)
        self.assertIn("3,000.00", text)
        self.assertIn("30,000.00", text)
        self.assertNotIn("Unit Cost", text)

    def test_18_the_certificate_shows_the_line_without_a_reliable_value_as_such(self):
        no_value = self._new_product("Certificate No Value", self.categ_average, purchase_ok=False)
        picking = self._reception(quantity=10, price=3000.0, extra_lines=[(no_value, 2, 0.0)])
        picking.move_ids[1].write({"donation_no_reliable_value": True, "donation_no_value_reason": "No document"})
        self._support(picking)
        self._validate(picking)
        text = self._document_text("l10n_ve_donation.action_donation_certificate_stock_picking", picking)
        self.assertIn("No declared value", text)
        self.assertIn("30,000.00", text)

    def test_19_a_reception_validated_before_keeps_its_value_in_the_certificate(self):
        """The receptions that have no declared value (validated before it existed)
        are shown with the value they were valued with, as before."""
        self.product_average.standard_price = 5000.0
        picking = self._support(self._reception(quantity=10, price=4000.0))
        self._validate(picking)
        picking.move_ids.write({"donation_price_unit": 0.0})   # as a move of before
        text = self._document_text("l10n_ve_donation.action_donation_certificate_stock_picking", picking)
        self.assertIn("Unit Cost", text)
        self.assertNotIn("Declared Unit Value", text)
        self.assertIn("40,000.00", text)

    def test_20_the_receipt_of_a_delivery_is_not_changed(self):
        picking = self._create_donation_picking(quantity=2, partner=self.partner, reason="Delivery", validate=True)
        text = self._document_text("l10n_ve_donation.action_donation_receipt_stock_picking", picking)
        self.assertIn("Unit Cost", text)
        self.assertNotIn("Declared Unit Value", text)
