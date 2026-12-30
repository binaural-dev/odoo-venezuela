from odoo.tests import tagged

from odoo.addons.l10n_ve_accountant.tests.test_indexed_payments import TestIndexedPayments


@tagged("post_install", "-at_install", "l10n_ve_igtf_purchase_order_suggested")
class TestPurchaseOrderIgtfSuggested(TestIndexedPayments):
    """
    The suggested IGTF ("IGTF (sugerido)" / "Total con IGTF (sugerido)") of a
    purchase order must follow the same rule as an unpaid vendor bill: the
    percentage over the order total, in the order currency, and only when the
    order is in a foreign currency.

    `account.tax._get_tax_totals_summary` used to recognise only
    `account.move.line` and `sale.order.line`, so for a purchase order it read
    an empty `account.move` and every amount came out as 0.00 (task 90729).

    `l10n_ve_igtf` does not depend on `purchase`: the tests are skipped when
    it is not installed.
    """

    def setUp(self):
        super().setUp()
        if "purchase.order" not in self.env:
            self.skipTest("purchase is not installed")
        self.company.igtf_percentage = 3.0
        self.purchase_tax_16 = self.env["account.tax"].create({
            "name": "Test Purchase Tax 16%",
            "amount": 16,
            "amount_type": "percent",
            "type_tax_use": "purchase",
            "company_id": self.company.id,
            "tax_group_id": self.test_tax_group.id,
        })

    def _create_order(self, currency, price_unit=150.0):
        order = self.env["purchase.order"].with_company(self.company).create({
            "partner_id": self.partner.id,
            "currency_id": currency.id,
            "order_line": [(0, 0, {
                "product_id": self.product.id,
                "product_qty": 1.0,
                "price_unit": price_unit,
                "tax_ids": [(6, 0, [self.purchase_tax_16.id])],
            })],
        })
        return order

    def test_usd_order_suggests_igtf_over_the_order_total(self):
        """150 + 16 % VAT = 174.00 USD -> IGTF 3 % = 5.22, total 179.22."""
        order = self._create_order(self.currency_usd)
        self.assertAlmostEqual(order.amount_total, 174.0, places=2)

        totals = order.tax_totals
        igtf = totals["igtf"]
        self.assertTrue(igtf["igtf_show"], "A foreign currency order shows the suggested IGTF.")
        self.assertFalse(igtf["apply_igtf"], "An order has no payments, so no IGTF is applied yet.")
        self.assertAlmostEqual(igtf["igtf_amount"], 5.22, places=2)
        self.assertAlmostEqual(totals["amount_total_igtf"], order.amount_total + 5.22, places=2)

    def test_usd_order_foreign_amounts_are_in_company_currency(self):
        """The Bs. columns use the order total converted to the company currency."""
        order = self._create_order(self.currency_usd)
        totals = order.tax_totals
        igtf = totals["igtf"]

        total_company_currency = order.amount_total * 40.0  # rate set by the fixture
        self.assertAlmostEqual(igtf["foreign_igtf_base_amount"], total_company_currency, places=2)
        self.assertAlmostEqual(igtf["foreign_igtf_amount"], total_company_currency * 0.03, places=2)
        self.assertAlmostEqual(
            totals["foreign_amount_total_igtf"], total_company_currency * 1.03, places=2
        )

    def test_company_currency_order_hides_the_suggested_igtf(self):
        """An order in Bs. does not suggest IGTF: the rows are hidden, not 0.00."""
        order = self._create_order(self.currency_vef)
        igtf = order.tax_totals["igtf"]
        self.assertFalse(igtf["igtf_show"])
        self.assertFalse(igtf["apply_igtf"])

    def test_zero_percentage_hides_the_suggested_igtf(self):
        """Without an IGTF percentage there is nothing to suggest."""
        self.company.igtf_percentage = 0.0
        order = self._create_order(self.currency_usd)
        self.assertFalse(order.tax_totals["igtf"]["igtf_show"])

    def test_suggested_igtf_follows_the_order_lines(self):
        """Changing the price recomputes the suggestion (no stale zero)."""
        order = self._create_order(self.currency_usd, price_unit=150.0)
        order.order_line.price_unit = 300.0
        # 300 + 16 % = 348.00 -> 3 % = 10.44
        self.assertAlmostEqual(order.tax_totals["igtf"]["igtf_amount"], 10.44, places=2)
        self.assertAlmostEqual(order.tax_totals["amount_total_igtf"], 358.44, places=2)

    def test_customer_invoice_igtf_is_not_changed(self):
        """Regression: the invoice branch keeps its own amounts."""
        invoice = self._create_foreign_invoice(self.currency_usd, amount=100.0)
        igtf = invoice.tax_totals["igtf"]
        self.assertTrue(igtf["igtf_show"])
        self.assertAlmostEqual(igtf["igtf_amount"], invoice.amount_total * 0.03, places=2)
