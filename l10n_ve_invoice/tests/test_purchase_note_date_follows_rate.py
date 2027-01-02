from datetime import timedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "l10n_ve_invoice")
class TestPurchaseNoteDateFollowsRate(TransactionCase):
    """Debit/credit notes created by hand from a vendor bill keep the bill's
    Rate Date and, with "Purchase Invoice Date Follows the Rate Date", their
    Invoice Date takes it too. Automatic notes (context
    `l10n_ve_note_keeps_document_date`), bills whose dates differ and
    companies without the setting keep the wizard date."""

    def setUp(self):
        super().setUp()
        self.company = self.env.ref("base.main_company")
        self.company.l10n_ve_purchase_date_follows_rate = True
        self.partner = self.env["res.partner"].create({"name": "Note Follows Rate Vendor"})
        expense = self.env["account.account"].create({
            "name": "Expense note follows rate",
            "code": "689203",
            "account_type": "expense",
            "company_ids": [(6, 0, [self.company.id])],
        })
        self.journal = self.env["account.journal"].create({
            "name": "Purchase note follows rate",
            "type": "purchase",
            "code": "PNFR",
            "company_id": self.company.id,
            "default_account_id": expense.id,
        })
        self.tax = self.env["account.tax"].create({
            "name": "IVA 16% note follows rate",
            "amount": 16,
            "amount_type": "percent",
            "type_tax_use": "purchase",
            "company_id": self.company.id,
        })
        self.product = self.env["product.product"].create({
            "name": "Product note follows rate",
            "type": "service",
            "supplier_taxes_id": [(6, 0, [self.tax.id])],
        })
        self.today = fields.Date.context_today(self.env["account.move"])
        self.bill_date = self.today - timedelta(days=10)
        self.note_date = self.today - timedelta(days=2)
        self.seq = 0

    def _bill(self, rate_date=None, display_date=None):
        self.seq += 1
        bill = self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.journal.id,
            "ref": f"NFR-{self.seq}",
            "invoice_date": rate_date or self.bill_date,
            "invoice_date_display": display_date or self.bill_date,
            "invoice_line_ids": [(0, 0, {
                "product_id": self.product.id,
                "quantity": 1,
                "price_unit": 100,
                "tax_ids": [(6, 0, [self.tax.id])],
            })],
        })
        bill.with_context(move_action_post_alert=True).action_post()
        return bill

    def _ctx(self, bill, **extra):
        return {"active_model": "account.move", "active_ids": bill.ids, "active_id": bill.id, **extra}

    def _debit_note(self, bill, **ctx):
        wizard = self.env["account.debit.note"].with_context(**self._ctx(bill, **ctx)).create({
            "date": self.note_date,
            "copy_lines": True,
            "reason": "ND",
        })
        return self.env["account.move"].browse(wizard.create_debit()["res_id"])

    def _credit_note(self, bill, **ctx):
        wizard = self.env["account.move.reversal"].with_context(**self._ctx(bill, **ctx)).create({
            "date": self.note_date,
            "journal_id": bill.journal_id.id,
            "reason": "NC",
        })
        return self.env["account.move"].browse(wizard.refund_moves()["res_id"])

    def _assert_note(self, note, bill, display_date):
        self.assertEqual(note.invoice_date, bill.invoice_date)
        self.assertEqual(note.invoice_date_display, display_date)
        note.with_context(move_action_post_alert=True).action_post()
        self.assertEqual(note.state, "posted")

    def test_debit_note_takes_the_rate_date(self):
        bill = self._bill()
        note = self._debit_note(bill)
        self.assertEqual(note.date, self.note_date)
        self._assert_note(note, bill, self.bill_date)

    def test_credit_note_takes_the_rate_date(self):
        bill = self._bill()
        self._assert_note(self._credit_note(bill), bill, self.bill_date)

    def test_setting_off_keeps_the_wizard_date(self):
        self.company.l10n_ve_purchase_date_follows_rate = False
        bill = self._bill()
        self._assert_note(self._debit_note(bill), bill, self.note_date)
        self._assert_note(self._credit_note(bill), bill, self.note_date)

    def test_automatic_notes_keep_the_wizard_date(self):
        bill = self._bill()
        ctx = {"l10n_ve_note_keeps_document_date": True}
        self._assert_note(self._debit_note(bill, **ctx), bill, self.note_date)
        self._assert_note(self._credit_note(bill, **ctx), bill, self.note_date)

    def test_bill_with_different_dates_keeps_the_wizard_date(self):
        # Bill posted before enabling the setting: Rate Date before its
        # Invoice Date. Taking the Rate Date would date the note before the
        # bill and block it.
        bill = self._bill(rate_date=self.bill_date - timedelta(days=2))
        self._assert_note(self._debit_note(bill), bill, self.note_date)
        self._assert_note(self._credit_note(bill), bill, self.note_date)

    def test_sale_notes_not_affected(self):
        sale_journal = self.env["account.journal"].search(
            [("type", "=", "sale"), ("company_id", "=", self.company.id)], limit=1)
        sale_tax = self.env["account.tax"].create({
            "name": "IVA 16% sale note follows rate",
            "amount": 16,
            "amount_type": "percent",
            "type_tax_use": "sale",
            "company_id": self.company.id,
        })
        invoice = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": sale_journal.id,
            "invoice_date": self.bill_date,
            "invoice_date_display": self.bill_date,
            "invoice_line_ids": [(0, 0, {
                "product_id": self.product.id,
                "quantity": 1,
                "price_unit": 100,
                "tax_ids": [(6, 0, [sale_tax.id])],
            })],
        })
        invoice.with_context(move_action_post_alert=True).action_post()
        note = self._debit_note(invoice)
        self.assertEqual(note.invoice_date_display, self.note_date)
