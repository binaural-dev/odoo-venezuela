from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from .common import TestDonationCommon


@tagged("post_install", "-at_install", "l10n_ve_donation")
class TestDonationWithdrawal(TestDonationCommon):
    """Inventory withdrawal by donation (task 88341): VAT document of a donation
    delivery, created with «Create Invoice»."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        company = cls.company
        company_ids = [Command.set([company.id])]
        cls.account_vat_output = cls.env["account.account"].create({
            "name": "Output VAT Test", "code": "DON210001",
            "account_type": "liability_current", "company_ids": company_ids,
        })
        cls.account_vat_expense = cls.env["account.account"].create({
            "name": "Withdrawal VAT Expense Test", "code": "DON610002",
            "account_type": "expense", "company_ids": company_ids,
        })
        cls.sale_tax.invoice_repartition_line_ids.filtered(
            lambda l: l.repartition_type == "tax"
        ).account_id = cls.account_vat_output
        cls.exempt_tax = cls.env["account.tax"].create({
            "name": "Test Exempt", "amount": 0, "type_tax_use": "sale",
            "company_id": company.id, "tax_group_id": cls.tax_group.id,
            "country_id": cls.country_ve.id,
        })
        company.customer_journal_id = cls.journal_sale
        company.donation_withdrawal_vat_account_id = cls.account_vat_expense
        cls.product_storable.write({"standard_price": 5000.0, "list_price": 20000.0,
                                    "taxes_id": [Command.set(cls.sale_tax.ids)]})
        cls.product_exempt = cls.env["product.product"].create({
            "name": "Exempt Product", "type": "consu", "is_storable": True,
            "list_price": 300.0, "standard_price": 100.0,
            "categ_id": cls.product_categ.id, "taxes_id": [Command.set(cls.exempt_tax.ids)],
        })

    def _delivery(self, product=None, qty=2.0):
        return self._create_donation_picking(
            quantity=qty, partner=self.partner, reason="Test", product=product, validate=True)

    def _balance(self, account, moves):
        lines = moves.line_ids.filtered(lambda l: l.account_id == account and l.parent_state == "posted")
        return sum(lines.mapped("balance"))

    def test_taxed_withdrawal(self):
        picking = self._delivery()
        self.assertEqual(picking.move_ids.donation_market_value, 20000.0)
        invoice = picking.create_invoice()
        self.assertEqual(invoice.state, "posted")
        self.assertEqual(invoice.partner_id, self.company.partner_id)
        self.assertTrue(invoice.is_donation_withdrawal)
        self.assertEqual(invoice.amount_untaxed, 40000.0)
        self.assertEqual(invoice.amount_tax, 6400.0)
        self.assertEqual(picking.donation_withdrawal_move_id, invoice)
        entries = self.env["account.move"].search([("ref", "like", invoice.name), ("move_type", "=", "entry")])
        both = invoice | entries
        self.assertEqual(self._balance(self.account_vat_expense, both), 6400.0)
        self.assertEqual(self._balance(self.account_vat_output, both), -6400.0)
        self.assertEqual(self._balance(self.account_income, both), 0.0)
        self.assertEqual(self._balance(self.account_receivable, both), 0.0)
        self.assertFalse(invoice.line_ids.filtered(lambda l: l.display_type == "payment_term").amount_residual)
        # The valuation entry of the delivery stays at cost.
        self.assertEqual(abs(sum(picking.move_ids.mapped("value"))), 10000.0)

    def test_no_automatic_credit_note(self):
        invoice = self._delivery().create_invoice()
        self.assertFalse(self.env["account.move"].search([("reversed_entry_id", "=", invoice.id)]))

    def test_exempt_withdrawal_nets_to_zero(self):
        invoice = self._delivery(self.product_exempt, 3.0).create_invoice()
        self.assertEqual(invoice.amount_tax, 0.0)
        self.assertEqual(invoice.amount_untaxed, 900.0)
        entries = self.env["account.move"].search([("ref", "like", invoice.name), ("move_type", "=", "entry")])
        both = invoice | entries
        self.assertEqual(self._balance(self.account_vat_expense, both), 0.0)
        self.assertEqual(self._balance(self.account_income, both), 0.0)
        self.assertEqual(self._balance(self.account_receivable, both), 0.0)

    def test_without_button_nothing_changes(self):
        picking = self._delivery()
        self.assertFalse(picking.donation_withdrawal_move_id)
        self.assertFalse(self.env["account.move"].search([("is_donation_withdrawal", "=", True)]))

    def test_market_value_lower_than_cost_blocks_validation(self):
        picking = self._create_donation_picking(quantity=1.0, partner=self.partner, reason="x")
        picking.move_ids.donation_market_value = 1000.0
        self._create_stock(self.product_storable, 1.0, picking.location_id)
        picking.action_confirm()
        picking.action_assign()
        picking.move_ids.write({"quantity": 1.0, "picked": True})
        with self.assertRaisesRegex(UserError, "cannot be lower than its unit cost"):
            picking.button_validate()
        self.assertNotEqual(picking.state, "done")

    def test_no_configured_account_blocks_taxed_withdrawal(self):
        picking = self._delivery()
        self.company.donation_withdrawal_vat_account_id = False
        with self.assertRaisesRegex(UserError, "Withdrawal VAT Expense Account"):
            picking.create_invoice()
        self.assertFalse(picking.donation_withdrawal_move_id)

    def test_account_cannot_be_the_output_vat_account(self):
        with self.assertRaisesRegex(ValidationError, "output VAT"):
            self.company.donation_withdrawal_vat_account_id = self.account_vat_output

    def test_second_withdrawal_is_rejected(self):
        picking = self._delivery()
        picking.create_invoice()
        with self.assertRaises(UserError):
            picking.create_invoice()

    def test_receipt_shows_the_reference(self):
        picking = self._delivery()
        invoice = picking.create_invoice()
        html = self.env["ir.actions.report"]._render_qweb_html(
            "l10n_ve_donation.donation_receipt_template_stock_picking", picking.ids)[0].decode()
        self.assertIn(invoice.name, html)
