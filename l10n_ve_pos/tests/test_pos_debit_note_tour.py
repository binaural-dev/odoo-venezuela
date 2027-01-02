from odoo import Command
from odoo.tests import HttpCase, tagged

from .pos_debit_note_common import PosDebitNoteCommon


@tagged("post_install", "-at_install", "debit_note", "nd_tour")
class TestPosDebitNoteTour(PosDebitNoteCommon, HttpCase):
    @classmethod
    def setUpClass(cls):
        """The tour does not pick a seller, and ``binaural_pos_seller``, when
        installed, requires one by default to validate the payment."""
        super().setUpClass()
        if "pos_seller_required" in cls.company._fields:
            cls.company.pos_seller_required = False

    @classmethod
    def _link_extra_cash_method(cls, config, method):
        """The tour opens the register, and Odoo 20 refuses to load one with
        more than one cash payment method."""

    def test_debit_note_from_pos_screen(self):
        admin = self.env.ref("base.user_admin")
        admin.write(
            {"company_ids": [Command.link(self.company.id)], "company_id": self.company.id}
        )
        concept = self.env["product.product"].with_company(self.company).create(
            {
                "name": "Concepto ND",
                "type": "service",
                "available_in_pos": True,
                "taxes_id": [Command.set(self.tax.ids)],
                "supplier_taxes_id": [Command.set(self.purchase_tax.ids)],
            }
        )
        self.config.debit_note_product_id = concept
        concept.with_company(self.company).property_account_income_id = self.account_income
        # El fixture del PdV toma el tipo de operación y la tarifa de otra compañía.
        warehouse = self.env["stock.warehouse"].search(
            [("company_id", "=", self.company.id)], limit=1
        )
        self.config.picking_type_id = warehouse.pos_type_id or warehouse.out_type_id
        self.partner.with_company(self.company).property_product_pricelist = False
        origin = self._invoiced_order(rate=36.5)
        origin.write(
            {
                "state": "done",
                "pricelist_id": False,
                "pos_reference": "ND-ORIGEN",
                "amount_total": 116.0,
                "amount_paid": 116.0,
                "lines": [
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "qty": 1.0,
                            "price_unit": 100.0,
                            "price_subtotal": 100.0,
                            "price_subtotal_incl": 116.0,
                            "tax_ids": [Command.set(self.tax.ids)],
                        }
                    )
                ],
            }
        )

        self.start_tour(
            f"/pos/ui/{self.config.id}", "l10n_ve_pos_debit_note_tour", login="admin"
        )

        note = self.env["pos.order"].search([("debit_origin_order_id", "=", origin.id)])
        self.assertEqual(len(note), 1)
        self.assertAlmostEqual(note.foreign_currency_rate, 36.5)
        # La edición del concepto reemplaza el monto, no agrega otra línea.
        self.assertEqual(len(note.lines), 1)
        self.assertAlmostEqual(note.lines.price_unit, 10.0)
        self.assertAlmostEqual(note.lines.foreign_price, 365.0, 2)
        self.assertEqual(note.account_move.debit_origin_id, origin.account_move)
        self.assertEqual(note.account_move.journal_id, self.debit_journal)
        self.assertIn("Gasto de envio", note.account_move.invoice_line_ids[0].name)
        for payment in note.payment_ids:
            self.assertAlmostEqual(payment.foreign_amount, payment.amount * 36.5, 2)

        # La nota de débito no descuadra el cierre de caja.
        cash = sum(note.payment_ids.mapped("amount"))
        session = self.pos_session.with_company(self.company)
        self.assertAlmostEqual(session.bank_statement_id.balance_end, cash)
        cash -= self._count_foreign_drawer(session, note)
        result = session.close_session_from_ui({self.combined_cash_method.id: cash})
        self.assertTrue(result["status"], result)
        self.assertEqual(session.state, "closed")

    def _count_foreign_drawer(self, session, note):
        """Count the foreign cash of ``note`` apart, as the closing popup does
        when ``binaural_pos_close`` is installed: the register then has a drawer
        for it. Return what is left out of the count of the main drawer."""
        if "foreign_cash_register_difference" not in session._fields:
            return 0.0
        payments = note.payment_ids.filtered("is_foreign_currency")
        session.post_closing_foreign_cash_details(sum(payments.mapped("foreign_amount")))
        self.assertAlmostEqual(session.foreign_cash_register_difference, 0.0)
        return sum(payments.mapped("amount"))
