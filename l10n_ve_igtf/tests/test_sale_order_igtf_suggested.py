from odoo.tests import tagged

from odoo.addons.l10n_ve_accountant.tests.test_indexed_payments import TestIndexedPayments


@tagged("post_install", "-at_install", "l10n_ve_igtf_sale_order_suggested")
class TestSaleOrderIgtfSuggested(TestIndexedPayments):
    """
    The suggested IGTF of a sales order follows the same rule as the one of a
    purchase order and of an unpaid customer invoice: the percentage over the
    order total, in the order currency, and only for a foreign currency order.

    The `sale.order.line` branch of `account.tax._get_tax_totals_summary` read
    `order_id` but never used it, so a sales order was computed over an empty
    `account.move` and every amount came out as 0.00 (task 90729).

    `l10n_ve_igtf` does not depend on `sale`: the tests are skipped when it is
    not installed.
    """

    def setUp(self):
        super().setUp()
        if "sale.order" not in self.env:
            self.skipTest("sale is not installed")
        self.company.igtf_percentage = 3.0
        self.sale_tax_16 = self.env["account.tax"].create({
            "name": "Test Sale Tax 16%",
            "amount": 16,
            "amount_type": "percent",
            "type_tax_use": "sale",
            "company_id": self.company.id,
            "tax_group_id": self.test_tax_group.id,
        })

    def _create_pricelist(self, currency):
        return self.env["product.pricelist"].create({
            "name": f"Test pricelist {currency.name}",
            "currency_id": currency.id,
            "company_id": self.company.id,
        })

    def _create_order(self, currency, price_unit=150.0):
        order = self.env["sale.order"].with_company(self.company).create({
            "partner_id": self.partner.id,
            "company_id": self.company.id,
            "pricelist_id": self._create_pricelist(currency).id,
            "order_line": [(0, 0, {
                "product_id": self.product.id,
                "product_uom_qty": 1.0,
                "price_unit": price_unit,
                "tax_ids": [(6, 0, [self.sale_tax_16.id])],
            })],
        })
        self.assertEqual(order.currency_id, currency)
        return order

    def test_usd_order_suggests_igtf_over_the_order_total(self):
        """150 + 16 % VAT = 174.00 USD -> IGTF 3 % = 5.22, total 179.22."""
        order = self._create_order(self.currency_usd)
        self.assertAlmostEqual(order.amount_total, 174.0, places=2)

        totals = order.tax_totals
        igtf = totals["igtf"]
        self.assertTrue(igtf["igtf_show"])
        self.assertFalse(igtf["apply_igtf"], "An order has no payments, so no IGTF is applied yet.")
        self.assertAlmostEqual(igtf["igtf_amount"], 5.22, places=2)
        self.assertAlmostEqual(totals["amount_total_igtf"], order.amount_total + 5.22, places=2)

    def test_company_currency_order_hides_the_suggested_igtf(self):
        """An order in Bs. does not suggest IGTF: the rows are hidden, not 0.00."""
        order = self._create_order(self.currency_vef)
        igtf = order.tax_totals["igtf"]
        self.assertFalse(igtf["igtf_show"])
        self.assertFalse(igtf["apply_igtf"])

    def test_suggested_igtf_follows_the_order_lines(self):
        """Changing the price recomputes the suggestion (no stale zero)."""
        order = self._create_order(self.currency_usd, price_unit=150.0)
        order.order_line.price_unit = 300.0
        # 300 + 16 % = 348.00 -> 3 % = 10.44
        self.assertAlmostEqual(order.tax_totals["igtf"]["igtf_amount"], 10.44, places=2)
        self.assertAlmostEqual(order.tax_totals["amount_total_igtf"], 358.44, places=2)
