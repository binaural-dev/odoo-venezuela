from freezegun import freeze_time

from odoo import Command, fields
from odoo.tests import tagged

from odoo.addons.l10n_ve_accountant.tests.common_fixed_tax import FIXED, QTY, FixedTaxCommon
from odoo.addons.l10n_ve_accountant.tests.common_rates import set_rate


@tagged("post_install", "-at_install", "l10n_ve_fixed_tax_currency")
@freeze_time("2026-06-15 12:00:00")
class TestFixedTaxCurrencySale(FixedTaxCommon):
    """Fixed taxes on sale orders and their invoices (ticket #17379)."""

    def setUp(self):
        super().setUp()
        # Take the rate of the order date: the creation date is not frozen.
        self.company.update_sale_order_rate_using_date_order = True

    def test_sale_order_and_its_invoice(self):
        for currency, price, doc, ves, usd in (
            (self.vef, 1000.0, (10000, 1600, 1000), (10000, 1600, 1000), (20, 3.2, 2)),
            (self.usd, 2.0, (20, 3.2, 2), (10000, 1600, 1000), (20, 3.2, 2)),
            (self.eur, 5.0, (50, 8, 1.67), (30000, 4800, 1000), (60, 9.6, 2)),
        ):
            with self.subTest(currency=currency.name):
                pricelist = self.env["product.pricelist"].create({
                    "name": currency.name, "currency_id": currency.id,
                })
                order = self.env["sale.order"].create({
                    "partner_id": self.partner.id,
                    "pricelist_id": pricelist.id,
                    "date_order": fields.Datetime.now(),
                    "order_line": [Command.create({
                        "product_id": self.product.id,
                        "product_uom_qty": QTY,
                        "price_unit": price,
                        "tax_ids": [Command.set((self.vat | self.fixed).ids)],
                    })],
                })
                self.assertEqual(order.currency_id, currency)
                self.assertAlmostEqual(order.amount_total, sum(doc), 2)
                totals = order.tax_totals
                self.assertAlmostEqual(totals["total_amount_currency"], sum(doc), 2)
                self.assertAlmostEqual(totals["tax_amount_foreign_currency"], usd[1] + usd[2], 2)
                self.assertAlmostEqual(totals["total_amount_foreign_currency"], sum(usd), 2)
                order.action_confirm()
                invoice = order._create_invoices()
                invoice.with_context(move_action_post_alert=True).action_post()
                self._check(invoice, doc, ves, usd)

    def test_order_company_amounts_match_invoice_with_cents(self):
        """A rate that does not divide exactly: the order keeps the fixed tax in
        company currency, the same as its invoice (ticket 17264)."""
        set_rate(self.env, self.usd, fields.Date.today(), self.company, 950.0484)
        for method in ("round_per_line", "round_globally"):
            with self.subTest(method=method):
                self.company.tax_calculation_rounding_method = method
                pricelist = self.env["product.pricelist"].create({
                    "name": method, "currency_id": self.usd.id,
                })
                order = self.env["sale.order"].create({
                    "partner_id": self.partner.id,
                    "pricelist_id": pricelist.id,
                    "order_line": [Command.create({
                        "product_id": self.product.id,
                        "product_uom_qty": 7,
                        "price_unit": 12.37,
                        "tax_ids": [Command.set((self.vat | self.fixed).ids)],
                    })],
                })
                order.action_confirm()
                invoice = order._create_invoices()
                invoice.with_context(move_action_post_alert=True).action_post()
                fixed = invoice.line_ids.filtered(lambda l: l.tax_line_id == self.fixed)
                self.assertAlmostEqual(abs(fixed.balance), 7 * FIXED, 2)
                for key in ("base_amount", "tax_amount", "total_amount"):
                    self.assertAlmostEqual(order.tax_totals[key], invoice.tax_totals[key], 2, key)
                self.assertAlmostEqual(
                    order.tax_totals["total_amount"], abs(invoice.amount_total_signed), 2)
