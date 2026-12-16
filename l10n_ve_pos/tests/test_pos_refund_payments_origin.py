"""Foreign amount of the original payments in "View Payments Origin" (task 88776).

``pos.order.get_payments_order_refund`` feeds the popup of the refund payment
screen. A payment of a few Bs. (or the change of a few Bs.) is worth 0,00 in
foreign currency; the popup used to fall back to the amount in Bs. and show it
with the foreign symbol ("$ 3,51"). The RPC returns the stored
``foreign_amount`` and, only when a payment has none, the one derived from its
order's rate (same fallback as ``pos.payment._create_payment_moves``).
"""

from odoo import Command
from odoo.tests import tagged

from .test_pos_session_accounting_common import TestPosSessionAccountingBase


@tagged("post_install", "-at_install", "l10n_ve_pos", "pos_refund_payments_origin")
class TestPosRefundPaymentsOrigin(TestPosSessionAccountingBase):
    """Company in Bs (VEF) with USD as foreign currency and the POS and its
    journals in Bs, as the real client."""

    company_currency_name = "VEF"
    foreign_currency_name = "USD"
    sales_in_foreign = False
    # ``foreign_currency_rate`` of the order: dollars per bolivar
    # (924,3534 Bs./$, the rate of the consultant's case).
    FOREIGN_RATE = 1 / 924.3534

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.session = cls.env["pos.session"].create(
            {
                "config_id": cls.config.id,
                "user_id": cls.env.ref("base.user_admin").id,
            }
        )

    def _draft_order(self, amount=9983.01, tax_amount=739.48, rate=None):
        """A draft order with one line: payments can still be added to it."""
        rate = self.FOREIGN_RATE if rate is None else rate
        return self.env["pos.order"].create(
            {
                "company_id": self.company.id,
                "session_id": self.session.id,
                "partner_id": self.company.partner_id.id,
                "pricelist_id": self.company.partner_id.property_product_pricelist.id,
                "foreign_currency_rate": rate,
                "foreign_amount_total": amount * rate,
                "amount_total": amount,
                "amount_tax": tax_amount,
                "amount_paid": 0.0,
                "amount_return": 0.0,
                "last_order_preparation_change": "{}",
                "lines": [
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "qty": 1.0,
                            "price_unit": amount - tax_amount,
                            "price_subtotal": amount - tax_amount,
                            "price_subtotal_incl": amount,
                            "tax_ids": [Command.set(self.tax.ids)],
                        }
                    )
                ],
            }
        )

    def _add_payment(self, order, amount, foreign_amount, is_change=False):
        order.add_payment(
            {
                "name": "CHANGE" if is_change else False,
                "pos_order_id": order.id,
                "amount": amount,
                "payment_method_id": self.combined_cash_method.id,
                "payment_date": order.date_order,
                "is_change": is_change,
                "foreign_amount": foreign_amount,
                "foreign_rate": order.foreign_currency_rate,
            }
        )
        return order.payment_ids.sorted("id")[-1:]

    def _origin_foreign_amounts(self, orders):
        result = self.env["pos.order"].get_payments_order_refund(orders.ids)
        return {values["id"]: values["foreign_amount"] for values in result}

    def test_few_bs_payment_shows_zero_not_the_bs_amount(self):
        """3,51 Bs. at 924,3534 Bs./$ is $ 0,0038: the popup gets 0,00."""
        order = self._draft_order()
        few_bs = self._add_payment(order, 3.51, 0.0)
        dollars = self._add_payment(order, 10278.89, 11.12)

        amounts = self._origin_foreign_amounts(order)

        self.assertEqual(amounts[few_bs.id], 0.0)
        self.assertEqual(amounts[dollars.id], 11.12)

    def test_few_bs_change_shows_zero_not_the_bs_amount(self):
        """The change (vuelto) of 3,51 Bs. is worth $ -0,0038: 0,00 as well."""
        order = self._draft_order()
        self._add_payment(order, 10286.40, 11.13)
        change = self._add_payment(order, -3.51, 0.0, is_change=True)

        amounts = self._origin_foreign_amounts(order)

        self.assertEqual(amounts[change.id], 0.0)

    def test_payment_without_foreign_amount_derives_it_from_order_rate(self):
        """An older payment saved without foreign amount gets the order's one."""
        order = self._draft_order(amount=116.0, tax_amount=16.0, rate=0.025)
        legacy = self._add_payment(order, 116.0, 0.0)

        amounts = self._origin_foreign_amounts(order)

        self.assertEqual(amounts[legacy.id], order._amount_to_foreign(116.0))
        self.assertEqual(amounts[legacy.id], 2.9)

    def test_stored_foreign_amount_is_kept(self):
        """A stored foreign amount is returned as is, not recomputed."""
        order = self._draft_order(amount=116.0, tax_amount=16.0, rate=0.025)
        # 116 Bs. at the order rate would be $ 2,90: the stored $ 2,95 wins.
        payment = self._add_payment(order, 116.0, 2.95)

        amounts = self._origin_foreign_amounts(order)

        self.assertEqual(amounts[payment.id], 2.95)

    def test_each_payment_uses_its_own_order_rate(self):
        """Two original orders with different rates in one call."""
        order_a = self._draft_order(amount=116.0, tax_amount=16.0, rate=0.025)
        order_b = self._draft_order(amount=116.0, tax_amount=16.0, rate=0.02)
        payment_a = self._add_payment(order_a, 116.0, 0.0)
        payment_b = self._add_payment(order_b, 116.0, 0.0)

        amounts = self._origin_foreign_amounts(order_a | order_b)

        self.assertEqual(amounts[payment_a.id], 2.9)
        self.assertEqual(amounts[payment_b.id], 2.32)

    def test_payment_without_foreign_amount_nor_order_rate_shows_zero(self):
        """An order without rate (older than the module) cannot derive it:
        0,00, never the amount in Bs."""
        order = self._draft_order(amount=116.0, tax_amount=16.0, rate=0.0)
        payment = self._add_payment(order, 116.0, 0.0)

        amounts = self._origin_foreign_amounts(order)

        self.assertEqual(amounts[payment.id], 0.0)

    def test_no_or_missing_orders_return_empty(self):
        self.assertEqual(self.env["pos.order"].get_payments_order_refund([]), [])
        missing_id = self.env["pos.order"].search([], order="id desc", limit=1).id + 1
        self.assertEqual(
            self.env["pos.order"].get_payments_order_refund([missing_id]), []
        )
