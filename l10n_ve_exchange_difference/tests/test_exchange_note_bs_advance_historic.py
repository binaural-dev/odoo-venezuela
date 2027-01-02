from odoo import Command
from odoo.tests import Form, tagged

from odoo.addons.l10n_ve_accountant.tests.common_reconcile_from_journal_items import acknowledge, verify

from .test_exchange_difference_with_igtf import TestExchangeDifferenceWithIGTF

D_ADV, D_INV = "2015-10-31", "2015-11-26"
R_ADV, R_INV = 889.2553, 924.3534


@tagged("l10n_ve_exchange_difference", "reconcile_journal_items", "-at_install", "post_install")
class TestExchangeNoteBsAdvanceHistoric(TestExchangeDifferenceWithIGTF):
    """Advance of 9,000 Bs applied with «Historic» (Mixed mode) to an invoice of 30 USD. The advance is worth
    10.12 USD at its own rate. Core converted those 10.12 USD back to 8,999.26 Bs and recorded the 0.74 Bs left
    on the cross as a second difference: a credit note of 355.20 and a debit note of 0.74 while the
    reconciliation announced a single loss of 354.46 (10.12 x 924.3534 - 9,000). The advance is consumed whole
    and only the announced note is created, from the invoice and from Journal Items."""

    def setUp(self):
        super().setUp()
        self.currency_usd.write({"rate_ids": [
            Command.create({"name": D_ADV, "company_rate": 1 / R_ADV}),
            Command.create({"name": D_INV, "company_rate": 1 / R_INV}),
        ]})
        bank_account = self.env["account.account"].create({
            "name": "Banco VEF anticipo histórico", "code": "1102HIS", "account_type": "asset_cash",
            "company_ids": [Command.set([self.company.id])]})
        self.bank_journal_vef = self.env["account.journal"].create({
            "name": "Banco VEF anticipo histórico", "type": "bank", "code": "BVHIS",
            "company_id": self.company.id, "default_account_id": bank_account.id})
        self.company.revalorize_alter_mode = "mixed"
        form = Form(self.env["account.payment"].with_context(
            default_payment_type="inbound", default_partner_type="customer", default_is_advance_payment=True))
        form.partner_id = self.partner
        form.journal_id = self.bank_journal_vef
        form.amount = 9000.0
        form.date = D_ADV
        form.keep_alter_value_vef = True
        self.advance = form.save()
        self.advance.action_post()
        self.advance_line = self.advance.move_id.line_ids.filtered(lambda l: l.account_id.is_advance_account)
        self.invoice = self._create_invoice_usd(30.0, date=D_INV)
        self.invoice.with_context(move_action_post_alert=True).action_post()

    def _notes(self):
        return self.env["account.move"].search([
            ("l10n_ve_exchange_diff_entry", "=", True), ("l10n_ve_exchange_invoice_id", "=", self.invoice.id)])

    def _assert_one_note_as_announced(self, announced):
        self.assertAlmostEqual(announced, -354.46, 2, "10.12 USD at 924.3534 minus the 9,000 Bs of the advance")
        notes = self._notes()
        self.assertEqual(notes.mapped("move_type"), ["out_refund"], "Only the announced credit note")
        self.assertAlmostEqual(notes.amount_total_signed, announced, 2)
        self.assertTrue(notes.line_ids.filtered(lambda l: l.account_type == "asset_receivable").reconciled)
        # Nothing is left open on the way: the advance and its cross are consumed whole.
        self.assertTrue(self.advance_line.reconciled)
        cross = self.advance.advanced_move_ids
        self.assertEqual(len(cross), 1)
        self.assertTrue(all(cross.line_ids.filtered(lambda l: l.account_id.reconcile).mapped("reconciled")))
        self.assertAlmostEqual(self.invoice.amount_residual, 19.88, 2)
        self.assertEqual(self.invoice.payment_state, "partial")

    def test_historic_advance_from_the_invoice_creates_only_the_announced_note(self):
        widget = self.invoice.invoice_outstanding_credits_debits_widget_advance_payment
        content = next(c for c in widget["content"] if c["payment_id"] == self.advance.id)
        action = self.invoice.action_open_revalorize_wizard(content["id"])
        wizard = self.env[action["res_model"]].browse(action["res_id"])
        with Form(wizard) as form:
            form.choice = "historic"
            self.assertTrue(form.exchange_needed)
            announced = form.exchange_native
            form.exchange_acknowledged = True
        wizard.action_apply()
        self._assert_one_note_as_announced(announced)

    def test_historic_advance_from_journal_items_creates_only_the_announced_note(self):
        receivable = self.invoice.line_ids.filtered(lambda l: l.account_type == "asset_receivable")
        action = (receivable | self.advance_line).action_reconcile()
        wizard = self.env["l10n_ve.reconcile.wizard"].browse(action["res_id"])
        with Form(wizard) as form:
            with form.plan_ids.edit(0) as row:
                row.revalorize_choice = "historic"
        verify(wizard)
        announced = wizard.plan_ids.exchange_native
        acknowledge(wizard)
        wizard.action_reconcile()
        self._assert_one_note_as_announced(announced)
