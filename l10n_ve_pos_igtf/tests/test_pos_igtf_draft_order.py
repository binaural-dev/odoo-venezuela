"""Pay with IGTF an order that was already a draft on the server (tasks 90234
and 90239).

Core compares what was paid with the total of the lines of a synchronized order
and keeps it in draft when they differ, because another device changed its
lines. The IGTF is paid but is in no line.
"""

from uuid import uuid4

from odoo import Command
from odoo.tests import tagged

from odoo.addons.l10n_ve_pos.tests.test_pos_session_accounting_common import (
    TestPosSessionAccountingBase,
)

RATE = 36.5


@tagged("post_install", "-at_install", "l10n_ve_pos_igtf")
class TestPosIgtfDraftOrder(TestPosSessionAccountingBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.customer_account_igtf_id = cls.env["account.account"].create(
            {
                "name": "C IGTF payable",
                "code": "210000D",
                "account_type": "liability_current",
                "company_ids": [Command.set(cls.company.ids)],
            }
        )
        cls._create_rate_of_day(1.0)
        cls.product.type = "service"
        cls.session = cls.env["pos.session"].create(
            {"config_id": cls.config.id, "user_id": cls.env.ref("base.user_admin").id}
        )

    def _draft(self, qty=1.0):
        order = self.env["pos.order"].create(
            {
                "company_id": self.company.id,
                "session_id": self.session.id,
                "partner_id": self.company.partner_id.id,
                "pricelist_id": self.company.partner_id.property_product_pricelist.id,
                "foreign_currency_rate": RATE,
                "lines": [Command.create(self._line(qty))],
                "amount_total": 100.0 * qty,
                "amount_tax": 0.0,
                "amount_paid": 0.0,
                "amount_return": 0.0,
            }
        )
        return order.with_company(self.company)

    def _line(self, qty):
        return {
            "name": "Draft line",
            "product_id": self.product.id,
            "price_unit": 100.0,
            "qty": qty,
            "tax_ids": [Command.clear()],
            "price_subtotal": 100.0 * qty,
            "price_subtotal_incl": 100.0 * qty,
        }

    def _pay(self, order, amount, igtf=0.0):
        self.env["pos.order"].with_company(self.company)._process_order(
            {
                "uuid": order.uuid,
                "session_id": self.session.id,
                "company_id": self.company.id,
                "state": "paid",
                "amount_paid": amount + igtf,
                "amount_total": amount,
                "amount_tax": 0.0,
                "amount_return": 0.0,
                "igtf_amount": igtf,
                "bi_igtf": amount if igtf else 0.0,
                "payment_ids": [
                    Command.create(
                        {
                            "uuid": str(uuid4()),
                            "amount": amount + igtf,
                            "payment_method_id": self.combined_cash_method.id,
                            "foreign_rate": RATE,
                            "foreign_amount": (amount + igtf) * RATE,
                            "include_igtf": bool(igtf),
                            "igtf_amount": igtf,
                            "foreign_igtf_amount": igtf * RATE,
                        }
                    )
                ],
            },
            order,
        )

    def test_draft_order_paid_with_igtf_is_paid(self):
        order = self._draft()
        self._pay(order, 100.0, igtf=3.0)
        self.assertEqual(order.state, "paid")
        self.assertAlmostEqual(order.amount_total, 100.0)
        self.assertAlmostEqual(order.amount_paid, 103.0)
        self.assertNotIn("another device", "".join(order.message_ids.mapped("body")))

    def test_draft_order_paid_without_igtf_is_paid(self):
        order = self._draft()
        self._pay(order, 100.0)
        self.assertEqual(order.state, "paid")

    def test_lines_added_on_another_device_keep_the_draft(self):
        order = self._draft()
        order.write({"lines": [Command.create(self._line(1.0))]})
        self._pay(order, 100.0, igtf=3.0)
        self.assertEqual(order.state, "draft")
        self.assertIn("another device", order.message_ids[0].body)

    def test_added_line_worth_the_igtf_keeps_the_draft(self):
        order = self._draft()
        order.write({"lines": [Command.create({**self._line(1.0), "price_unit": 3.0})]})
        self._pay(order, 100.0, igtf=3.0)
        self.assertEqual(order.state, "draft")
