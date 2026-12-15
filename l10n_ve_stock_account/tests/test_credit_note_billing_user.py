from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import Form, tagged

from .common import StockAccountTestCommon


@tagged("post_install", "-at_install", "test_credit_note_billing_user")
class TestCreditNoteBillingUser(StockAccountTestCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.sale_journal = cls.env["account.journal"].search(
            [("type", "=", "sale"), ("company_id", "=", cls.company.id)], limit=1
        ) or cls.env["account.journal"].create({
            "name": "Customer Invoices Test", "type": "sale", "code": "TSINV",
            "company_id": cls.company.id,
        })
        cls.income_account = cls.env["account.account"].create({
            "name": "NC Income Account", "code": "TNCA001",
            "account_type": "income", "company_ids": [Command.set([cls.company.id])],
        })
        cls.partner = cls.env["res.partner"].create({"name": "NC Partner"})
        cls.product = cls.env["product.product"].create({
            "name": "NC Product", "type": "consu", "lst_price": 100.0,
            "property_account_income_id": cls.income_account.id,
            "taxes_id": [Command.set([cls.sale_tax.id])],
            "supplier_taxes_id": [Command.clear()],
        })
        cls.billing_user = cls.env["res.users"].create({
            "name": "NC Billing", "login": "nc_billing",
            "group_ids": [Command.set([cls.env.ref("account.group_account_invoice").id])],
        })
        cls.stock_user = cls.env["res.users"].create({
            "name": "NC Stock", "login": "nc_stock",
            "group_ids": [Command.set([
                cls.env.ref("account.group_account_invoice").id,
                cls.env.ref("stock.group_stock_user").id,
            ])],
        })
        picking_type = cls.env["stock.picking.type"].search(
            [("code", "=", "outgoing")], limit=1
        )
        cls.picking = cls.env["stock.picking"].create({
            "picking_type_id": picking_type.id,
            "location_id": picking_type.default_location_src_id.id,
            "location_dest_id": cls.env.ref("stock.stock_location_customers").id,
            "partner_id": cls.partner.id,
        })
        cls.invoice = cls.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": cls.partner.id,
            "journal_id": cls.sale_journal.id,
            "transfer_ids": [Command.set([cls.picking.id])],
            "invoice_line_ids": [Command.create({
                "product_id": cls.product.id, "quantity": 1, "price_unit": 100.0,
                "tax_ids": [Command.set([cls.sale_tax.id])],
            })],
        })
        cls.invoice.with_context(move_action_post_alert=True).action_post()
        assert cls.invoice.state == "posted", (cls.invoice.state, cls.invoice.name)

    def _reversal_wizard(self, user):
        invoice = self.invoice.with_user(user)
        return self.env["account.move.reversal"].with_user(user).with_context(
            active_model="account.move", active_ids=invoice.ids
        ).create({"reason": "test", "journal_id": invoice.journal_id.id})

    def test_billing_user_reverses_invoice(self):
        action = self._reversal_wizard(self.billing_user).refund_moves()
        credit = self.env["account.move"].browse(action["res_id"])
        self.assertEqual(credit.move_type, "out_refund")
        self.assertEqual(credit.reversed_entry_id, self.invoice)
        self.assertEqual(credit.transfer_ids, self.picking)

    def test_billing_user_reverses_and_creates_invoice(self):
        action = self._reversal_wizard(self.billing_user).modify_moves()
        new_invoice = self.env["account.move"].browse(action["res_id"])
        self.assertEqual(new_invoice.move_type, "out_invoice")
        self.assertEqual(self.invoice.reversal_move_ids.move_type, "out_refund")
        self.assertEqual(self.invoice.reversal_move_ids.transfer_ids, self.picking)
        self.assertEqual(self.invoice.reversal_move_ids.state, "posted")

    def test_billing_user_opens_reversal_form(self):
        invoice = self.invoice.with_user(self.billing_user)
        with Form(
            self.env["account.move.reversal"].with_user(self.billing_user).with_context(
                active_model="account.move", active_ids=invoice.ids
            )
        ) as form:
            form.reason = "test"

    def test_billing_user_opens_invoice_form(self):
        with Form(self.invoice.with_user(self.billing_user)) as form:
            form.ref = "REF"

    def test_billing_user_duplicates_invoice(self):
        duplicate = self.invoice.with_user(self.billing_user).copy()
        self.assertEqual(self.env["account.move"].browse(duplicate.id).transfer_ids, self.picking)

    def test_billing_user_creates_debit_note(self):
        invoice = self.invoice.with_user(self.billing_user)
        wizard = self.env["account.debit.note"].with_user(self.billing_user).with_context(
            active_model="account.move", active_ids=invoice.ids
        ).create({"reason": "test", "journal_id": invoice.journal_id.id})
        action = wizard.create_debit()
        debit = self.env["account.move"].browse(action["res_id"])
        self.assertEqual(debit.debit_origin_id, self.invoice)
        self.assertEqual(debit.transfer_ids, self.picking)

    def test_billing_user_resets_to_draft(self):
        self.invoice.with_user(self.billing_user).button_draft()
        self.assertEqual(self.invoice.state, "draft")

    def test_stock_user_credit_note_keeps_transfers(self):
        action = self._reversal_wizard(self.stock_user).refund_moves()
        credit = self.env["account.move"].browse(action["res_id"])
        self.assertEqual(credit.transfer_ids, self.picking)

    def test_stock_user_duplicate_keeps_transfers(self):
        duplicate = self.invoice.with_user(self.stock_user).copy()
        self.assertEqual(duplicate.transfer_ids, self.picking)

    def test_stock_user_reads_transfers(self):
        self.assertEqual(self.invoice.with_user(self.stock_user).transfer_ids, self.picking)

    def test_billing_user_still_cannot_read_transfers(self):
        action = self._reversal_wizard(self.billing_user).refund_moves()
        credit = self.env["account.move"].browse(action["res_id"]).with_user(self.billing_user)
        self.assertNotIn("transfer_ids", credit.fields_get(["transfer_ids"]))
        with self.assertRaises(AccessError):
            credit.read(["transfer_ids"])

    def test_copy_link_does_not_change_audit_data(self):
        copy = self.invoice.with_user(self.billing_user).copy()
        self.assertEqual(copy.write_uid, self.billing_user)
        self.assertEqual(copy.state, "draft")

    def test_copy_with_explicit_transfers_respects_default(self):
        copy = self.invoice.with_user(self.stock_user).copy({"transfer_ids": [Command.clear()]})
        self.assertFalse(copy.transfer_ids)
