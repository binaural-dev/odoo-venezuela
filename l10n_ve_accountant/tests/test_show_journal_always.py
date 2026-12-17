from odoo import Command
from odoo.tests import Form, tagged

from .test_indexed_payments import TestIndexedPayments


@tagged("post_install", "-at_install", "l10n_ve_accountant_show_journal")
class TestShowJournalAlways(TestIndexedPayments):
    """El diario de la factura se muestra siempre, aunque la compañía tenga un solo diario de ese tipo."""

    def _keep_single_journal(self, journal_type):
        """Archiva los demás diarios del tipo para que quede uno solo."""
        journals = self.env["account.journal"].search(
            [("company_id", "=", self.company.id), ("type", "=", journal_type)]
        )
        if not journals:
            journals = self.env["account.journal"].create({
                "name": f"Diario {journal_type} (prueba)",
                "code": journal_type[:2].upper() + "SJ",
                "type": journal_type,
                "company_id": self.company.id,
            })
        journals[1:].action_archive()
        self.assertEqual(
            len(self.env["account.journal"].search([("company_id", "=", self.company.id), ("type", "=", journal_type)])),
            1,
        )
        return journals[:1]

    def test_new_invoice_shows_the_only_journal(self):
        journal = self._keep_single_journal("sale")
        form = Form(self.env["account.move"].with_context(default_move_type="out_invoice"))
        self.assertTrue(form.show_journal)
        form.journal_id = journal  # un Form no puede escribir un campo invisible

    def test_saved_invoice_shows_the_only_journal(self):
        """Una factura ya guardada (con id real) tampoco oculta el diario."""
        self._keep_single_journal("purchase")
        form = Form(self.env["account.move"].with_context(default_move_type="in_invoice"))
        form.partner_id = self.partner
        move = form.save()
        self.assertTrue(move.id)
        self.assertTrue(move.show_journal)
