from odoo import Command, fields
from odoo.tests import Form, TransactionCase

from .common_rates import set_rate

QTY = 10.0
FIXED = 100.0  # per unit, in company currency
USD_RATE = 500.0
EUR_RATE = 600.0


class FixedTaxCommon(TransactionCase):
    """VE company in VEF with USD as alternate currency, a percent tax and a
    fixed tax, and the checks of every amount of a document."""

    def setUp(self):
        super().setUp()
        self.vef = self.env.ref("base.VEF")
        self.usd = self.env.ref("base.USD")
        self.eur = self.env.ref("base.EUR")
        (self.vef | self.usd | self.eur).active = True
        self.ve = self.env.ref("base.ve")
        self.company = self.env["res.company"].create({"name": "Fixed tax VE", "country_id": self.ve.id})
        self.env.user.company_ids |= self.company
        self.env.user.company_id = self.company
        self.env = self.env(context=dict(self.env.context, allowed_company_ids=self.company.ids))
        self.company = self.company.with_env(self.env)
        self.company.write({
            "currency_id": self.vef.id,
            "foreign_currency_id": self.usd.id,
            "account_fiscal_country_id": self.ve.id,
        })
        today = fields.Date.today()
        for currency, rate in ((self.vef, 1.0), (self.usd, USD_RATE), (self.eur, EUR_RATE)):
            set_rate(self.env, currency, today, self.company, rate)

        self._set_exchange_accounts(self.company)
        self.receivable = self._account("110000", "asset_receivable", reconcile=True)
        self.payable = self._account("210000", "liability_payable", reconcile=True)
        self.income = self._account("400000", "income")
        self.vat_account = self._account("220000", "liability_current")
        self.fixed_account = self._account("230000", "liability_current")
        self.env["account.journal"].create({
            "name": "Sales", "code": "FXS", "type": "sale", "default_account_id": self.income.id,
        })
        self.vat = self._tax("VAT 16", "percent", 16.0, self.vat_account)
        self.fixed = self._tax("Fixed 100", "fixed", FIXED, self.fixed_account)
        purchase_vat = self._tax("VAT 16 purchase", "percent", 16.0, self.vat_account, "purchase")
        self.partner = self.env["res.partner"].create({
            "name": "Fixed tax partner",
            "country_id": self.ve.id,
            "property_account_receivable_id": self.receivable.id,
            "property_account_payable_id": self.payable.id,
        })
        self.product = self.env["product.product"].create({
            "name": "Packaged product",
            "type": "consu",
            "invoice_policy": "order",
            "property_account_income_id": self.income.id,
            # The product policy requires exactly one tax on each side.
            "taxes_id": [Command.set(self.vat.ids)],
            "supplier_taxes_id": [Command.set(purchase_vat.ids)],
        })

    def _set_exchange_accounts(self, company):
        """A payment in a third currency may book an exchange difference."""
        journal = self.env["account.journal"].create({
            "name": "Exchange", "code": "FXD", "type": "general", "company_id": company.id,
        })
        company.write({
            "currency_exchange_journal_id": journal.id,
            "income_currency_exchange_account_id": self._account("710000", "income_other").id,
            "expense_currency_exchange_account_id": self._account("720000", "expense").id,
        })

    def _account(self, code, account_type, reconcile=False):
        return self.env["account.account"].create({
            "code": code, "name": code, "account_type": account_type,
            "reconcile": reconcile, "company_ids": [Command.set(self.company.ids)],
        })

    def _tax(self, name, amount_type, amount, account, type_tax_use="sale"):
        group = self.env["account.tax.group"].create({"name": name, "country_id": self.ve.id})
        repartition = [
            Command.create({"repartition_type": "base"}),
            Command.create({"repartition_type": "tax", "account_id": account.id}),
        ]
        return self.env["account.tax"].create({
            "name": name, "amount_type": amount_type, "amount": amount,
            "type_tax_use": type_tax_use, "tax_group_id": group.id, "country_id": self.ve.id,
            "price_include_override": "tax_excluded",
            "invoice_repartition_line_ids": repartition,
            "refund_repartition_line_ids": repartition,
        })

    def _invoice(self, currency, price, move_type="out_invoice", taxes=None):
        taxes = taxes or (self.vat | self.fixed)
        form = Form(self.env["account.move"].with_context(default_move_type=move_type))
        form.partner_id = self.partner
        form.currency_id = currency
        form.invoice_date = fields.Date.today()
        with form.invoice_line_ids.new() as line:
            line.product_id = self.product
            line.quantity = QTY
            line.price_unit = price
        invoice = form.save()
        # The tax column of the form is read only here: both taxes are set on the line.
        invoice.write({"invoice_line_ids": [
            Command.update(invoice.invoice_line_ids.id, {"tax_ids": [Command.set(taxes.ids)]}),
        ]})
        invoice.with_context(move_action_post_alert=True).action_post()
        return invoice

    def _check(self, invoice, doc, ves, usd):
        """`doc`, `ves` and `usd` are (base, vat, fixed) in the document,
        company and alternate currency."""
        sign = invoice.direction_sign
        self.assertAlmostEqual(invoice.amount_untaxed, doc[0], 2)
        self.assertAlmostEqual(invoice.amount_tax, doc[1] + doc[2], 2)
        self.assertAlmostEqual(invoice.amount_total, sum(doc), 2)
        self.assertAlmostEqual(abs(invoice.amount_total_signed), sum(ves), 2)

        lines = invoice.line_ids
        vat = lines.filtered(lambda l: l.tax_line_id == self.vat)
        fixed = lines.filtered(lambda l: l.tax_line_id == self.fixed)
        base = lines.filtered(lambda l: l.display_type == "product")
        term = lines.filtered(lambda l: l.display_type == "payment_term")
        for line, index in ((base, 0), (vat, 1), (fixed, 2)):
            label = ("base", "vat", "fixed")[index]
            self.assertAlmostEqual(line.amount_currency, sign * doc[index], 2, f"{label} document")
            self.assertAlmostEqual(line.balance, sign * ves[index], 2, f"{label} company")
            self.assertAlmostEqual(abs(line.foreign_balance), usd[index], 2, f"{label} alternate")
        self.assertAlmostEqual(term.amount_currency, -sign * sum(doc), 2)
        self.assertAlmostEqual(term.balance, -sign * sum(ves), 2)
        self.assertAlmostEqual(abs(term.foreign_balance), sum(usd), 2)
        self.assertAlmostEqual(sum(lines.mapped("balance")), 0.0, 2)
        self.assertAlmostEqual(sum(lines.mapped("foreign_debit")), sum(lines.mapped("foreign_credit")), 2)

        self._check_totals(invoice.tax_totals, doc, ves, usd)
        product_line = invoice.invoice_line_ids
        self.assertAlmostEqual(product_line.price_total, sum(doc), 2)
        self.assertAlmostEqual(product_line.foreign_price_total, sum(usd), 2)

    def _check_totals(self, totals, doc, ves, usd):
        for suffix, amounts in (("_currency", doc), ("", ves), ("_foreign_currency", usd)):
            self.assertAlmostEqual(totals[f"base_amount{suffix}"], amounts[0], 2, f"base{suffix}")
            self.assertAlmostEqual(totals[f"tax_amount{suffix}"], amounts[1] + amounts[2], 2, f"tax{suffix}")
            self.assertAlmostEqual(totals[f"total_amount{suffix}"], sum(amounts), 2, f"total{suffix}")
        groups = {g["id"]: g for s in totals["subtotals"] for g in s["tax_groups"]}
        for tax, index in ((self.vat, 1), (self.fixed, 2)):
            group = groups[tax.tax_group_id.id]
            self.assertAlmostEqual(group["tax_amount_currency"], doc[index], 2, f"{tax.name} document")
            self.assertAlmostEqual(group["tax_amount"], ves[index], 2, f"{tax.name} company")
            self.assertAlmostEqual(group["tax_amount_foreign_currency"], usd[index], 2, f"{tax.name} alternate")

    def _pay_in_full(self, invoice):
        outstanding = self._account("120000", "asset_current", reconcile=True)
        journal = self.env["account.journal"].create({
            "name": "Cash", "code": "FXC", "type": "cash", "currency_id": invoice.currency_id.id,
        })
        journal.inbound_payment_method_line_ids.payment_account_id = outstanding
        wizard = Form(self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=invoice.ids
        ))
        wizard.journal_id = journal
        wizard.save().action_create_payments()
        self.assertTrue(invoice.currency_id.is_zero(invoice.amount_residual))
        term = invoice.line_ids.filtered(lambda l: l.display_type == "payment_term")
        self.assertTrue(term.reconciled)

    # Invoices
