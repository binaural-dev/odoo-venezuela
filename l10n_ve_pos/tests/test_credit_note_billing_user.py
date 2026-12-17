from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "l10n_ve_pos", "test_credit_note_billing_user")
class TestCreditNoteBillingUser(TransactionCase):
    """Billing users without the Point of Sale copy invoices: ``pos_order_line_ids`` of the
    journal items points to a model they cannot read, so copying it blocked the credit note."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        usd = cls.env.ref("base.USD")
        vef = cls.env.ref("base.VEF")
        (usd | vef).active = True
        cls.company.write({"currency_id": vef.id, "foreign_currency_id": usd.id})
        cls.env["res.currency.rate"].create({
            "currency_id": usd.id, "company_id": cls.company.id,
            "name": fields.Date.today(), "rate": 1.0 / 380.0,
        })
        country = cls.env.ref("base.ve")
        cls.company.account_fiscal_country_id = country.id
        tax_group = cls.env["account.tax.group"].create({
            "name": "NC POS Tax Group", "country_id": country.id,
        })
        taxes = cls.env["account.tax"].create([{
            "name": "NC POS %s 16%%" % use, "amount": 16, "type_tax_use": use,
            "company_id": cls.company.id, "tax_group_id": tax_group.id, "country_id": country.id,
        } for use in ("sale", "purchase")])
        cls.company.write({
            "account_sale_tax_id": taxes[0].id, "account_purchase_tax_id": taxes[1].id,
        })
        journal = cls.env["account.journal"].create({
            "name": "NC POS Invoices", "type": "sale", "code": "NCPOS",
            "company_id": cls.company.id,
        })
        account = cls.env["account.account"].create({
            "name": "NC POS Income", "code": "NCPOS001", "account_type": "income",
            "company_ids": [Command.set(cls.company.ids)],
        })
        product = cls.env["product.product"].create({
            "name": "NC POS Product", "type": "consu", "lst_price": 100.0,
            "property_account_income_id": account.id,
            "taxes_id": [Command.set(taxes[0].ids)], "supplier_taxes_id": [Command.clear()],
        })
        cls.billing_user = cls.env["res.users"].create({
            "name": "NC POS Billing", "login": "nc_pos_billing",
            "group_ids": [Command.set(cls.env.ref("account.group_account_invoice").ids)],
        })
        cls.invoice = cls.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": cls.env["res.partner"].create({"name": "NC POS Partner"}).id,
            "journal_id": journal.id,
            "invoice_line_ids": [Command.create({
                "product_id": product.id, "quantity": 1, "price_unit": 100.0,
                "tax_ids": [Command.set(taxes[0].ids)],
            })],
        })
        cls.invoice.with_context(move_action_post_alert=True).action_post()

    def _reversal_wizard(self):
        return self.env["account.move.reversal"].with_user(self.billing_user).with_context(
            active_model="account.move", active_ids=self.invoice.ids
        ).create({"reason": "test", "journal_id": self.invoice.journal_id.id})

    def test_user_has_no_point_of_sale_access(self):
        self.assertEqual(self.invoice.state, "posted")
        self.assertFalse(self.env["pos.order.line"].with_user(self.billing_user).has_access("read"))

    def test_billing_user_reverses_invoice(self):
        action = self._reversal_wizard().refund_moves()
        credit = self.env["account.move"].browse(action["res_id"])
        self.assertEqual(credit.move_type, "out_refund")
        self.assertEqual(credit.reversed_entry_id, self.invoice)
        self.assertEqual(credit.amount_total, self.invoice.amount_total)

    def test_billing_user_reverses_and_creates_invoice(self):
        action = self._reversal_wizard().modify_moves()
        new_invoice = self.env["account.move"].browse(action["res_id"])
        self.assertEqual(new_invoice.move_type, "out_invoice")
        self.assertEqual(self.invoice.reversal_move_ids.state, "posted")

    def test_billing_user_duplicates_invoice(self):
        duplicate = self.invoice.with_user(self.billing_user).copy()
        self.assertEqual(duplicate.amount_total, self.invoice.amount_total)

    def test_billing_user_resets_to_draft(self):
        self.invoice.with_user(self.billing_user).button_draft()
        self.assertEqual(self.invoice.state, "draft")

    def test_billing_user_does_not_reset_invoice_of_open_session(self):
        config = self.env["pos.config"].create({
            "name": "NC POS Config", "company_id": self.company.id,
            "journal_id": self.invoice.journal_id.id, "payment_method_ids": [Command.clear()],
        })
        session = self.env["pos.session"].create({"config_id": config.id})
        session.state = "opened"
        invoice = self.invoice
        self.patch(
            type(session), "_get_related_account_moves",
            lambda self: invoice if session in self else invoice.browse(),
        )
        self.company.pos_move_to_draft = False
        with self.assertRaisesRegex(UserError, "still opened"):
            invoice.with_user(self.billing_user).button_draft()
        self.assertEqual(invoice.state, "posted")
