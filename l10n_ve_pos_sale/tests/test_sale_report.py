"""Foreign-currency (USD) measures of ``sale.report`` for POS orders and refunds."""

from odoo import Command, fields
from odoo.tests import TransactionCase, tagged
from odoo.tools import SQL
from odoo.tools.float_utils import float_compare


@tagged("post_install", "-at_install", "l10n_ve_pos_sale", "l10n_ve_sale_report")
class TestPosSaleReport(TransactionCase):
    """Company in Bs (VEF) with USD as foreign currency, as in production."""

    FOREIGN_RATE = 0.025  # 40 Bs / USD

    @classmethod
    def _get_currency(cls, name):
        currency = (
            cls.env["res.currency"]
            .with_context(active_test=False)
            .search([("name", "=", name)], limit=1)
        )
        if currency and not currency.active:
            currency.active = True
        return currency

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env["res.company"].create(
            {
                "name": "Test VE POS Sale Report Co",
                "currency_id": cls._get_currency("VEF").id,
                "country_id": cls.env.ref("base.ve").id,
            }
        )
        cls.foreign_currency = cls._get_currency("USD")
        cls.company.write({"foreign_currency_id": cls.foreign_currency.id})

        Account = cls.env["account.account"]
        cls.account_income = Account.create(
            {
                "name": "SR Income",
                "code": "400000SR",
                "account_type": "income",
                "company_ids": [Command.set(cls.company.ids)],
            }
        )
        cls.account_cash = Account.create(
            {
                "name": "SR Cash",
                "code": "101000SR",
                "account_type": "asset_cash",
                "company_ids": [Command.set(cls.company.ids)],
            }
        )
        cls.account_pos_receivable = Account.create(
            {
                "name": "SR POS Receivable",
                "code": "120001SR",
                "account_type": "asset_receivable",
                "company_ids": [Command.set(cls.company.ids)],
                "reconcile": True,
            }
        )
        cls.company.write(
            {"account_default_pos_receivable_account_id": cls.account_pos_receivable.id}
        )

        tax_group = cls.env["account.tax.group"].create(
            {"name": "SR Tax Group", "company_id": cls.company.id}
        )
        cls.tax = cls.env["account.tax"].create(
            {
                "name": "SR Tax",
                "amount": 16.0,
                "type_tax_use": "sale",
                "tax_group_id": tax_group.id,
                "company_id": cls.company.id,
            }
        )
        purchase_tax = cls.env["account.tax"].create(
            {
                "name": "SR Purchase Tax",
                "amount": 16.0,
                "type_tax_use": "purchase",
                "tax_group_id": tax_group.id,
                "company_id": cls.company.id,
            }
        )
        cls.company.write(
            {"account_sale_tax_id": cls.tax.id, "account_purchase_tax_id": purchase_tax.id}
        )
        category = cls.env["product.category"].create(
            {
                "name": "SR Category",
                "property_account_income_categ_id": cls.account_income.id,
                "property_account_expense_categ_id": cls.account_income.id,
            }
        )
        cls.product = cls.env["product.product"].with_company(cls.company).create(
            {
                "name": "SR Product",
                "lst_price": 100.0,
                "available_in_pos": True,
                "company_id": cls.company.id,
                "categ_id": category.id,
                "taxes_id": [Command.set(cls.tax.ids)],
                "supplier_taxes_id": [Command.set(purchase_tax.ids)],
            }
        )

        Journal = cls.env["account.journal"]
        cash_journal = Journal.create(
            {
                "name": "SR Cash",
                "type": "cash",
                "type": "cash",
                "code": "SRC",
                "company_id": cls.company.id,
                "default_account_id": cls.account_cash.id,
            }
        )
        sale_journal = Journal.create(
            {"name": "SR Sale", "type": "sale", "code": "SRS", "company_id": cls.company.id}
        )
        invoice_journal = Journal.create(
            {"name": "SR Invoice", "type": "sale", "code": "SRI", "company_id": cls.company.id}
        )
        cash_method = cls.env["pos.payment.method"].create(
            {
                "name": "SR Cash",
                "type": "cash",
                "company_id": cls.company.id,
                "receivable_account_id": cls.account_pos_receivable.id,
                "journal_id": cash_journal.id,
            }
        )
        cls.config = cls.env["pos.config"].create(
            {
                "name": "SR Config",
                "company_id": cls.company.id,
                "default_partner_id": cls.company.partner_id.id,
                "journal_id": invoice_journal.id,
                "closing_journal_id": sale_journal.id,
                "payment_method_ids": [Command.set(cash_method.ids)],
            }
        )
        cls.session = cls.env["pos.session"].create(
            {
                "config_id": cls.config.id,
                "user_id": cls.env.ref("base.user_admin").id,
            }
        )

    def _create_pos_order(self, lines_spec, rate=None):
        """Create a POS order with lines in Bs and a frozen ``foreign_currency_rate``.

        ``lines_spec`` is a list of dicts with ``qty``, ``price_unit``,
        ``tax_amount``, and optional ``refunded_line`` / ``sale_line``.
        """
        rate = self.FOREIGN_RATE if rate is None else rate
        line_commands = []
        amount_total = 0.0
        amount_tax = 0.0
        for spec in lines_spec:
            qty = spec["qty"]
            price_unit = spec["price_unit"]
            tax_amount = spec.get("tax_amount", 0.0)
            subtotal = qty * price_unit
            total = subtotal + tax_amount
            amount_total += total
            amount_tax += tax_amount
            vals = {
                "product_id": self.product.id,
                "qty": qty,
                "price_unit": price_unit,
                "price_subtotal": subtotal,
                "price_subtotal_incl": total,
                "tax_ids": [Command.set(self.tax.ids)],
            }
            if spec.get("refunded_line"):
                vals["refunded_orderline_id"] = spec["refunded_line"].id
            if spec.get("sale_line"):
                vals["sale_order_line_id"] = spec["sale_line"].id
                vals["sale_order_origin_id"] = spec["sale_line"].order_id.id
            line_commands.append(Command.create(vals))

        return self.env["pos.order"].create(
            {
                "company_id": self.company.id,
                "session_id": self.session.id,
                "partner_id": self.company.partner_id.id,
                "pricelist_id": self.company.partner_id.property_product_pricelist.id,
                "foreign_currency_rate": rate,
                "foreign_amount_total": amount_total * rate,
                "amount_total": amount_total,
                "amount_tax": amount_tax,
                "amount_paid": amount_total,
                "amount_return": 0.0,
                "lines": line_commands,
            }
        )

    def _report_rows(self, orders):
        self.env.flush_all()
        refs = [f"{order._name},{order.id}" for order in orders]
        return self.env["sale.report"].search([("order_reference", "in", refs)])

    def _assert_amount(self, value, expected, label):
        self.assertEqual(
            float_compare(value, expected, precision_digits=2),
            0,
            f"{label}: expected {expected}, got {value}",
        )

    def test_pos_sale_reports_foreign_currency_and_amounts(self):
        order = self._create_pos_order([{"qty": 2.0, "price_unit": 2000.0, "tax_amount": 640.0}])
        row = self._report_rows(order)

        self.assertEqual(len(row), 1)
        self.assertEqual(row.foreign_currency_id, self.company.foreign_currency_id)
        self._assert_amount(row.foreign_untaxed_total, 100.0, "Foreign untaxed total")
        self._assert_amount(row.foreign_total_billed, 116.0, "Foreign total billed")

    def test_pos_refund_at_different_rate_uses_original_sale_rate(self):
        """A POS refund on another day cancels out the original sale in USD."""
        sale = self._create_pos_order(
            [{"qty": 2.0, "price_unit": 2000.0, "tax_amount": 640.0}],
            rate=0.025,
        )
        refund = self._create_pos_order(
            [
                {
                    "qty": -2.0,
                    "price_unit": 2000.0,
                    "tax_amount": -640.0,
                    "refunded_line": sale.lines,
                }
            ],
            rate=0.02,
        )
        refund_row = self._report_rows(refund)
        self.assertEqual(refund_row.foreign_currency_id, self.company.foreign_currency_id)
        self._assert_amount(refund_row.foreign_untaxed_total, -100.0, "Refund untaxed USD")
        self._assert_amount(refund_row.foreign_total_billed, -116.0, "Refund total USD")

        refs = [f"pos.order,{o.id}" for o in (sale | refund)]
        [(net_untaxed, net_total)] = self.env["sale.report"]._read_group(
            [("order_reference", "in", refs)],
            aggregates=["foreign_untaxed_total:sum", "foreign_total_billed:sum"],
        )
        self._assert_amount(net_untaxed, 0.0, "Net untaxed USD")
        self._assert_amount(net_total, 0.0, "Net total USD")

    def test_mixed_pos_refund_uses_each_original_line_rate(self):
        """One refund order returning lines from two orders keeps per-line original rates."""
        sale_a = self._create_pos_order(
            [{"qty": 1.0, "price_unit": 2000.0, "tax_amount": 0.0}],
            rate=0.025,  # 50 USD
        )
        sale_b = self._create_pos_order(
            [{"qty": 1.0, "price_unit": 2000.0, "tax_amount": 0.0}],
            rate=0.020,  # 40 USD
        )
        refund = self._create_pos_order(
            [
                {"qty": -1.0, "price_unit": 2000.0, "tax_amount": 0.0, "refunded_line": sale_a.lines},
                {"qty": -1.0, "price_unit": 2000.0, "tax_amount": 0.0, "refunded_line": sale_b.lines},
            ],
            rate=0.010,
        )
        refs = [f"pos.order,{o.id}" for o in (sale_a | sale_b | refund)]
        [(net_untaxed, net_total)] = self.env["sale.report"]._read_group(
            [("order_reference", "in", refs)],
            aggregates=["foreign_untaxed_total:sum", "foreign_total_billed:sum"],
        )
        self._assert_amount(net_untaxed, 0.0, "Mixed refund net untaxed USD")
        self._assert_amount(net_total, 0.0, "Mixed refund net total USD")

    def test_pos_order_and_refund_without_rate_report_zero_not_bs_as_usd(self):
        """Orders without ``foreign_currency_rate`` must report 0 USD, never 1:1 Bs."""
        order = self._create_pos_order(
            [{"qty": 1.0, "price_unit": 50000.0, "tax_amount": 8000.0}],
            rate=0.0,
        )
        refund = self._create_pos_order(
            [{"qty": -1.0, "price_unit": 50000.0, "tax_amount": -8000.0, "refunded_line": order.lines}],
            rate=0.0,
        )
        for row in self._report_rows(order | refund):
            self.assertEqual(row.foreign_currency_id, self.company.foreign_currency_id)
            self._assert_amount(row.foreign_untaxed_total, 0.0, "Zero rate untaxed USD")
            self._assert_amount(row.foreign_total_billed, 0.0, "Zero rate total USD")

    def test_pos_in_foreign_currency_defaults_rate_to_one(self):
        """When POS config currency matches company foreign currency, missing rate uses 1.0."""
        usd_journal = self.env["account.journal"].create(
            {
                "name": "USD POS Journal",
                "type": "sale",
                "code": "UPOS",
                "company_id": self.company.id,
                "currency_id": self.foreign_currency.id,
            }
        )
        usd_pricelist = self.env["product.pricelist"].create(
            {
                "name": "USD Pricelist",
                "company_id": self.company.id,
                "currency_id": self.foreign_currency.id,
            }
        )
        usd_config = (
            self.env["pos.config"]
            .with_company(self.company)
            .create(
                {
                    "name": "USD POS",
                    "company_id": self.company.id,
                    "default_partner_id": self.company.partner_id.id,
                    "journal_id": usd_journal.id,
                    "closing_journal_id": usd_journal.id,
                    "pricelist_id": usd_pricelist.id,
                    "available_pricelist_ids": [Command.set([usd_pricelist.id])],
                    "payment_method_ids": [Command.clear()],
                }
            )
        )
        usd_session = self.env["pos.session"].create(
            {"config_id": usd_config.id, "user_id": self.env.ref("base.user_admin").id}
        )
        order = self.env["pos.order"].create(
            {
                "company_id": self.company.id,
                "session_id": usd_session.id,
                "partner_id": self.company.partner_id.id,
                "pricelist_id": usd_pricelist.id,
                "foreign_currency_rate": 0.0,
                "foreign_amount_total": 50.0,
                "amount_total": 50.0,
                "amount_tax": 0.0,
                "amount_paid": 50.0,
                "amount_return": 0.0,
                "lines": [
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "qty": 1.0,
                            "price_unit": 50.0,
                            "price_subtotal": 50.0,
                            "price_subtotal_incl": 50.0,
                        }
                    )
                ],
            }
        )
        row = self._report_rows(order)
        self.assertEqual(row.foreign_currency_id, self.foreign_currency)
        self._assert_amount(row.foreign_total_billed, 50.0, "USD POS total billed")

    def test_sale_order_without_foreign_currency_falls_back_to_company(self):
        """A sale.order with NULL foreign_currency_id still reports company foreign currency."""
        self.env["res.currency.rate"].create(
            {
                "name": fields.Date.context_today(self),
                "currency_id": self.foreign_currency.id,
                "company_id": self.company.id,
                "rate": self.FOREIGN_RATE,
            }
        )
        service = self.env["product.product"].create(
            {"name": "Servicio Reporte", "type": "service", "list_price": 100.0}
        )
        sale = (
            self.env["sale.order"]
            .with_company(self.company)
            .create(
                {
                    "partner_id": self.company.partner_id.id,
                    "company_id": self.company.id,
                    "order_line": [
                        Command.create(
                            {
                                "product_id": service.id,
                                "product_uom_qty": 1.0,
                                "price_unit": 100.0,
                            }
                        )
                    ],
                }
            )
        )
        sale.action_confirm()
        self.env.flush_all()
        self.env.cr.execute(
            SQL("UPDATE sale_order SET foreign_currency_id = NULL WHERE id = %s", sale.id)
        )
        sale.invalidate_recordset(["foreign_currency_id"])
        row = self._report_rows(sale)
        self.assertEqual(row.foreign_currency_id, self.company.foreign_currency_id)
