from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from .pos_debit_note_common import PosDebitNoteCommon


@tagged("post_install", "-at_install", "debit_note")
class TestPosDebitNote(PosDebitNoteCommon):
    def test_debit_note_data_uses_origin_invoice_rate(self):
        origin = self._invoiced_order(rate=36.5)
        data = self.env["pos.order"].get_debit_note_data(origin.id)
        self.assertAlmostEqual(data["rate"], 36.5)
        self.assertEqual(data["number"], origin.account_move.name)

    def test_invoice_values_link_origin_and_keep_its_rate(self):
        origin = self._invoiced_order(rate=36.5)
        note = self._order(
            debit_origin_order_id=origin.id, debit_rate=36.5, foreign_currency_rate=36.5
        )
        vals = note._prepare_invoice_vals()
        self.assertEqual(vals["debit_origin_id"], origin.account_move.id)
        self.assertEqual(vals["journal_id"], self.debit_journal.id)
        self.assertAlmostEqual(vals["foreign_inverse_rate"], 36.5)

    def test_pos_flow_creates_posted_debit_note(self):
        origin = self._invoiced_order(rate=36.5)
        note = self._order(
            debit_origin_order_id=origin.id,
            debit_rate=36.5,
            foreign_currency_rate=36.5,
            amount_total=11.6,
            amount_tax=1.6,
            lines=[
                Command.create(
                    {
                        "product_id": self.product.id,
                        "full_product_name": "Gasto de envío no cobrado",
                        "qty": 1.0,
                        "price_unit": 10.0,
                        "price_subtotal": 10.0,
                        "price_subtotal_incl": 11.6,
                        "tax_ids": [Command.set(self.tax.ids)],
                    }
                )
            ],
        )
        note._generate_pos_order_invoice()
        invoice = note.account_move
        self.assertEqual(invoice.state, "posted")
        self.assertEqual(invoice.move_type, "out_invoice")
        self.assertEqual(invoice.journal_id, self.debit_journal)
        self.assertEqual(invoice.debit_origin_id, origin.account_move)
        self.assertAlmostEqual(invoice.foreign_inverse_rate, 36.5)
        self.assertIn("Gasto de envío no cobrado", invoice.invoice_line_ids[0].name)
        self.assertFalse(note.picking_ids)

    def test_order_without_invoice_is_rejected(self):
        with self.assertRaises(UserError):
            self.env["pos.order"].get_debit_note_data(self._order().id)

    def test_order_in_the_session_closing_entry_is_rejected(self):
        """Odoo 20 links the orders without an invoice to the closing entry."""
        origin = self._invoiced_order()
        origin.account_move.pos_session_sales_id = self.pos_session
        self.env.invalidate_all()
        self.assertTrue(origin.is_globally_invoiced)
        with self.assertRaises(UserError):
            self.env["pos.order"].get_debit_note_data(origin.id)

    def test_no_debit_note_over_a_debit_note(self):
        origin = self._invoiced_order()
        note = self._invoiced_order()
        note.debit_origin_order_id = origin
        with self.assertRaises(UserError):
            self.env["pos.order"].get_debit_note_data(note.id)

    def test_negative_line_is_rejected(self):
        origin = self._invoiced_order()
        with self.assertRaises(ValidationError):
            self._order(
                debit_origin_order_id=origin.id,
                lines=[
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "qty": -1.0,
                            "price_unit": 10.0,
                            "price_subtotal": -10.0,
                            "price_subtotal_incl": -10.0,
                        }
                    )
                ],
            )

    def test_register_without_debit_note_rejects_it(self):
        origin = self._invoiced_order()
        self.config.use_debit_note = False
        with self.assertRaises(ValidationError):
            self._order(debit_origin_order_id=origin.id)

    def test_enabling_requires_the_journal(self):
        with self.assertRaises(ValidationError):
            self.config.debit_note_journal_id = False

    def test_concept_product_is_hidden_as_a_special_product(self):
        concept = self.env["product.product"].create(
            {"name": "Concepto ND", "type": "service", "available_in_pos": True}
        )
        self.config.debit_note_product_id = concept
        self.assertIn(concept, self.env["pos.config"]._get_special_products())
