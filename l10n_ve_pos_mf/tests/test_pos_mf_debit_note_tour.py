from odoo.tests import tagged

from odoo.addons.l10n_ve_pos.tests import test_pos_debit_note_tour as base


@tagged("post_install", "-at_install", "debit_note", "nd_tour")
class TestPosMfDebitNoteTour(base.TestPosDebitNoteTour):
    """El mismo recorrido de la fase 1, con una máquina fiscal simulada."""

    def start_tour(self, url, tour_name, **kwargs):
        origin = self.env["pos.order"].search([("pos_reference", "=", "ND-ORIGEN")])
        origin.write({"mf_invoice_number": "00000015", "fiscal_machine": "Z1B0000001"})
        # Con la caja ya abierta el método de pago no se puede modificar por ORM.
        methods = self.config.payment_method_ids
        methods.flush_recordset()
        self.env.cr.execute(
            "UPDATE pos_payment_method SET code_fiscal_printer = '01' WHERE id IN %s",
            [tuple(methods.ids)],
        )
        methods.invalidate_recordset(["code_fiscal_printer"])
        return super().start_tour(url, "l10n_ve_pos_mf_debit_note_tour", **kwargs)

    def test_debit_note_from_pos_screen(self):
        super().test_debit_note_from_pos_screen()

        origin = self.env["pos.order"].search([("pos_reference", "=", "ND-ORIGEN")])
        note = self.env["pos.order"].search([("debit_origin_order_id", "=", origin.id)])
        self.assertEqual(note.mf_invoice_number, "00000007")
        self.assertEqual(note.account_move.mf_invoice_number, "00000007")
        self.assertEqual(note.account_move.mf_serial, "Z1B0000001")
        self.assertEqual(note.account_move.mf_reportz, "0001")
        # Numeración propia: no choca con una factura que tenga el mismo número.
        self.assertEqual(note._mf_fiscal_document_type(), "debit_note")
        self.assertEqual(note.account_move._mf_fiscal_document_type(), "debit_note")
        self.assertEqual(origin._mf_fiscal_document_type(), "invoice")
