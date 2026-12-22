from ast import literal_eval

from lxml import etree

from odoo import Command, fields
from odoo.tests import Form, tagged
from odoo.tools.safe_eval import safe_eval

from .common import TestDonationCommon


@tagged("post_install", "-at_install", "l10n_ve_donation")
class TestDonationVisibility(TestDonationCommon):
    """Where the donation mark and the donation operation types are offered.

    Covers: REQ-DON-037, REQ-DON-038.
    """

    # ── REQ-DON-037: «Es Donación» only where it applies ──

    def _is_donation_node(self):
        """The `is_donation` field of the entry form, as the view declares it."""
        arch = self.env["account.move"].get_view(view_type="form")["arch"]
        nodes = [
            node for node in etree.fromstring(arch).xpath("//field[@name='is_donation']")
            if node.get("invisible") not in (None, "1", "True")
        ]
        self.assertEqual(len(nodes), 1, "The form must declare the visible is_donation once")
        return nodes[0]

    def _is_hidden(self, move_type, is_donation):
        condition = self._is_donation_node().get("invisible")
        self.assertTrue(condition, "is_donation must have a visibility condition")
        return bool(safe_eval(condition, {"move_type": move_type, "is_donation": is_donation}))

    def _is_readonly(self, move_type, state):
        condition = self._is_donation_node().get("readonly")
        return bool(safe_eval(condition, {"move_type": move_type, "state": state}))

    def test_is_donation_is_hidden_in_regular_documents(self):
        # REQ-DON-037
        """A regular invoice, bill or credit/debit note has nothing to do with
        donations: the mark is not shown."""
        for move_type in ("out_invoice", "out_refund", "in_invoice", "in_refund"):
            with self.subTest(move_type=move_type):
                self.assertTrue(self._is_hidden(move_type, is_donation=False))

    def test_is_donation_is_shown_read_only_in_donation_documents(self):
        # REQ-DON-037
        """The invoice of a donation sale and its credit note keep the mark
        visible, but nobody edits it there."""
        for move_type in ("out_invoice", "out_refund"):
            with self.subTest(move_type=move_type):
                self.assertFalse(self._is_hidden(move_type, is_donation=True))
                self.assertTrue(self._is_readonly(move_type, state="draft"))
                self.assertTrue(self._is_readonly(move_type, state="posted"))

    def test_is_donation_is_shown_in_manual_entries(self):
        # REQ-DON-037
        """A manual entry is how a money donation is recorded: the mark is
        visible whatever its value, and editable only while it is a draft."""
        for is_donation in (False, True):
            with self.subTest(is_donation=is_donation):
                self.assertFalse(self._is_hidden("entry", is_donation))
        self.assertFalse(self._is_readonly("entry", state="draft"))
        self.assertTrue(self._is_readonly("entry", state="posted"))

    def _create_invoice(self, move_type="out_invoice", is_donation=False):
        return self.env["account.move"].create({
            "move_type": move_type,
            "is_donation": is_donation,
            "partner_id": self.company.partner_id.id,
            "journal_id": self.journal_sale.id,
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [Command.create({
                "product_id": self.product_donation.id,
                "quantity": 1,
                "price_unit": 100.0,
            })],
        })

    def test_form_of_a_regular_invoice_hides_is_donation(self):
        # REQ-DON-037
        form = Form(self._create_invoice())
        self.assertTrue(form._get_modifier("is_donation", "invisible"))

    def test_form_of_a_donation_invoice_and_its_credit_note_shows_it_read_only(self):
        # REQ-DON-037
        for move_type in ("out_invoice", "out_refund"):
            with self.subTest(move_type=move_type):
                form = Form(self._create_invoice(move_type, is_donation=True))
                self.assertFalse(form._get_modifier("is_donation", "invisible"))
                self.assertTrue(form._get_modifier("is_donation", "readonly"))

    def test_form_of_a_draft_manual_entry_edits_is_donation(self):
        # REQ-DON-037
        entry = self.env["account.move"].create({
            "move_type": "entry",
            "journal_id": self.journal_general.id,
        })
        form = Form(entry)
        self.assertFalse(form._get_modifier("is_donation", "invisible"))
        self.assertFalse(form._get_modifier("is_donation", "readonly"))

    # ── REQ-DON-038: donation operation types out of the regular transfers ──

    def _offered_types(self, picking):
        domain = literal_eval(picking.picking_type_domain)
        return self.env["stock.picking.type"].search(domain)

    def _create_regular_picking(self):
        picking_type = self.warehouse_normal.out_type_id
        return self.env["stock.picking"].create({
            "picking_type_id": picking_type.id,
            "location_id": picking_type.default_location_src_id.id,
            "location_dest_id": self.env.ref("stock.stock_location_customers").id,
        })

    def test_regular_picking_does_not_offer_the_donation_types(self):
        # REQ-DON-038
        """A transfer that is not a donation would not be marked as one: it
        would skip the recipient, the reason and the documents."""
        picking = self._create_regular_picking()
        self.assertFalse(picking.is_donation)
        offered = self._offered_types(picking)
        self.assertNotIn(self.picking_type_donation, offered)
        self.assertFalse(offered.filtered("is_donation_picking_type"))

    def test_regular_picking_keeps_the_standard_types(self):
        # REQ-DON-038
        """Only the types flagged as donation are left out: the standard ones,
        also those of the donation warehouse, are still offered."""
        offered = self._offered_types(self._create_regular_picking())
        self.assertIn(self.warehouse_normal.out_type_id, offered)
        self.assertIn(self.warehouse_normal.in_type_id, offered)
        self.assertIn(self.warehouse_donation.out_type_id, offered)

    def test_new_picking_does_not_offer_the_donation_types(self):
        # REQ-DON-038
        """The form of a new transfer works on a virtual record."""
        picking = self.env["stock.picking"].new({})
        self.assertFalse(picking.is_donation)
        self.assertNotIn(self.picking_type_donation, self._offered_types(picking))

    def test_donation_picking_keeps_its_type(self):
        # REQ-DON-038
        """A donation (created from the Donations menu or from the card of its
        type) is still offered the donation types, its own included."""
        picking = self._create_donation_picking()
        self.assertTrue(picking.is_donation)
        self.assertIn(self.picking_type_donation, self._offered_types(picking))

    def test_domain_follows_the_donation_mark(self):
        # REQ-DON-038
        picking = self._create_regular_picking()
        self.assertNotIn(self.picking_type_donation, self._offered_types(picking))
        picking.is_donation = True
        self.assertIn(self.picking_type_donation, self._offered_types(picking))
        picking.is_donation = False
        self.assertNotIn(self.picking_type_donation, self._offered_types(picking))

    def test_form_of_a_new_regular_transfer_does_not_offer_the_donation_types(self):
        # REQ-DON-038
        form = Form(self.env["stock.picking"])
        self.assertFalse(form.is_donation)
        offered = self.env["stock.picking.type"].search(literal_eval(form.picking_type_domain))
        self.assertNotIn(self.picking_type_donation, offered)

    def test_form_opened_from_the_card_is_a_donation_and_offers_its_type(self):
        # REQ-DON-038
        """The card of a donation type in the Inventory dashboard opens the
        form with `default_picking_type_id`: the transfer is a donation and its
        type is still offered."""
        context = {"default_picking_type_id": self.picking_type_donation.id}
        form = Form(self.env["stock.picking"].with_context(**context))
        self.assertTrue(form.is_donation)
        offered = self.env["stock.picking.type"].search(literal_eval(form.picking_type_domain))
        self.assertIn(self.picking_type_donation, offered)
