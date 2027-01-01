from freezegun import freeze_time

from odoo import Command
from odoo.tests import tagged

from .common_fixed_tax import FIXED, FixedTaxCommon


@tagged("post_install", "-at_install", "l10n_ve_fixed_tax_currency")
@freeze_time("2026-06-15 12:00:00")
class TestFixedTaxCurrency(FixedTaxCommon):
    """A fixed tax is expressed in the company currency (ticket #17379)."""

    def test_draft_edit_keeps_exact_amount(self):
        invoice = self._invoice(self.eur, 5.0)
        invoice.button_draft()
        invoice.write({"invoice_line_ids": [Command.update(invoice.invoice_line_ids.id, {"quantity": 20.0})]})
        fixed = invoice.line_ids.filtered(lambda l: l.tax_line_id == self.fixed)
        self.assertAlmostEqual(fixed.balance, -2000.0, 2)
        self.assertAlmostEqual(fixed.amount_currency, -3.33, 2)
        self.assertAlmostEqual(invoice.tax_totals["total_amount"], 71600.0, 2)

    def test_vendor_bills(self):
        expense = self._account("500000", "expense")
        self.env["account.journal"].create({
            "name": "Purchases", "code": "FXP", "type": "purchase", "default_account_id": expense.id,
        })
        self.product.property_account_expense_id = expense
        self.vat = self.product.supplier_taxes_id.filtered(lambda tax: tax.company_id == self.company)
        self.fixed = self._tax("Fixed 100 purchase", "fixed", FIXED, self.fixed_account, "purchase")
        for currency, price, doc, ves, usd in (
            (self.vef, 1000.0, (10000, 1600, 1000), (10000, 1600, 1000), (20, 3.2, 2)),
            (self.usd, 2.0, (20, 3.2, 2), (10000, 1600, 1000), (20, 3.2, 2)),
            (self.eur, 5.0, (50, 8, 1.67), (30000, 4800, 1000), (60, 9.6, 2)),
        ):
            with self.subTest(currency=currency.name):
                bill = self._invoice(currency, price, move_type="in_invoice")
                self._check(bill, doc, ves, usd)

    def test_price_included_fixed_tax(self):
        self.fixed.price_include_override = "tax_included"
        # 1100 Bs a unit, 100 of them the fixed tax.
        for currency, price, doc, ves, usd in (
            (self.vef, 1100.0, (10000, 1600, 1000), (10000, 1600, 1000), (20, 3.2, 2)),
            (self.usd, 2.2, (20, 3.2, 2), (10000, 1600, 1000), (20, 3.2, 2)),
        ):
            with self.subTest(currency=currency.name):
                self._check(self._invoice(currency, price), doc, ves, usd)

    def test_company_currency_invoice(self):
        invoice = self._invoice(self.vef, 1000.0)
        self._check(invoice, (10000, 1600, 1000), (10000, 1600, 1000), (20, 3.2, 2))

    def test_alternate_currency_invoice(self):
        invoice = self._invoice(self.usd, 2.0)
        self._check(invoice, (20, 3.2, 2), (10000, 1600, 1000), (20, 3.2, 2))
        self._pay_in_full(invoice)

    def test_third_currency_invoice(self):
        # 1000 Bs at 600 is 1.67 EUR; the company column keeps the exact 1000.
        invoice = self._invoice(self.eur, 5.0)
        self._check(invoice, (50, 8, 1.67), (30000, 4800, 1000), (60, 9.6, 2))
        self._pay_in_full(invoice)

    def test_credit_notes(self):
        for currency, price, doc, ves, usd in (
            (self.usd, 2.0, (20, 3.2, 2), (10000, 1600, 1000), (20, 3.2, 2)),
            (self.eur, 5.0, (50, 8, 1.67), (30000, 4800, 1000), (60, 9.6, 2)),
        ):
            with self.subTest(currency=currency.name):
                refund = self._invoice(currency, price, move_type="out_refund")
                self._check(refund, doc, ves, usd)

    def test_branch(self):
        branch = self.env["res.company"].create({
            "name": "Fixed tax branch", "parent_id": self.company.id,
        })
        branch.write({"foreign_currency_id": self.usd.id, "account_fiscal_country_id": self.ve.id})
        self.env.user.company_ids |= branch
        self.env = self.env(context=dict(self.env.context, allowed_company_ids=[branch.id, self.company.id]))
        self.assertEqual(self.env.company, branch)
        self.partner = self.partner.with_env(self.env)
        self.partner.write({
            "property_account_receivable_id": self.receivable.id,
            "property_account_payable_id": self.payable.id,
        })
        self.product = self.product.with_env(self.env)
        self.env["account.journal"].create({
            "name": "Branch sales", "code": "FXB", "type": "sale", "company_id": branch.id,
            "default_account_id": self.income.id, "sequence": 1,
        })
        invoice = self._invoice(self.usd, 2.0)
        self.assertEqual(invoice.company_id, branch)
        self._check(invoice, (20, 3.2, 2), (10000, 1600, 1000), (20, 3.2, 2))
