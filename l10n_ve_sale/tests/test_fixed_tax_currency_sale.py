from freezegun import freeze_time

from odoo import Command, fields
from odoo.tests import tagged

from odoo.addons.l10n_ve_accountant.tests.common_fixed_tax import QTY, FixedTaxCommon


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
