"""Autopago con máquina fiscal: total con IVA incluido igual al papel (ticket 17390).

El autopago no manda montos: el servidor los recalcula con ``recompute_prices``.
"""

import uuid

from odoo import Command
from odoo.tests import tagged

from odoo.addons.l10n_ve_pos_mf.tests.test_pos_order_unit_amounts import PosUnitAmountsCommon


@tagged("post_install", "-at_install", "l10n_ve_pos_mf_self_order", "mf_unit_amounts")
class TestSelfOrderUnitAmounts(PosUnitAmountsCommon):
    def _kiosk_order(self, lines):
        for key, price, _qty in lines:
            self.products[key].lst_price = price
        return self.env["pos.order"].create(
            {
                "uuid": str(uuid.uuid4()),
                "company_id": self.company.id,
                "session_id": self._session().id,
                "partner_id": self.partner.id,
                "pricelist_id": self.config.pricelist_id.id,
                "amount_total": 1.0,
                "amount_tax": 0.0,
                "amount_paid": 0.0,
                "amount_return": 0.0,
                "last_order_preparation_change": "{}",
                "lines": [
                    Command.create(
                        {
                            "uuid": str(uuid.uuid4()),
                            "product_id": self.products[key].id,
                            "price_unit": 1.0,
                            "qty": qty,
                            "price_subtotal": 0.0,
                            "price_subtotal_incl": 0.0,
                            "tax_ids": [Command.set(self.taxes[key].ids)],
                        }
                    )
                    for key, price, qty in lines
                ],
            }
        )

    def test_recompute_prices_matches_paper(self):
        """MF 747 y 748 impresas en una HKA."""
        for lines, base, tax, total in (
            ([("8", 4.25, 1000)], 3935.20, 314.82, 4250.02),
            ([("16", 4.26, 5000)], 18362.00, 2937.92, 21299.92),
        ):
            with self.subTest(total=total):
                order = self._kiosk_order(lines)
                order.recompute_prices()
                self.assertAmounts(order, base, tax, total)
                self.assertAlmostEqual(order.lines.price_subtotal, base, 2)
                self.assertAlmostEqual(order.lines.price_subtotal_incl, total, 2)
                # El alterno sale del mismo total.
                self.assertAlmostEqual(
                    order.foreign_amount_total,
                    self.config._convert(total, order.currency_id, self.foreign_currency),
                    2,
                )
                self.assertTrue(order.lines.extra_tax_data["mf_unit_base"])

    def test_recompute_prices_of_a_mixed_order_adds_up(self):
        order = self._kiosk_order([("8", 4.25, 1000), ("16", 4.26, 5000), ("0", 1.11, 3)])
        order.recompute_prices()
        self.assertAmounts(order, 22300.53, 3252.74, 25553.27)
        self.assertAlmostEqual(sum(order.lines.mapped("price_subtotal_incl")), 25553.27, 2)

    def test_kiosk_without_fiscal_machine_does_not_change(self):
        """Autopago con la máquina apagada: precio × cantidad, sin marca."""
        self.config.write(
            {"payment_method_ids": [Command.clear()], "self_ordering_mode": "kiosk"}
        )
        self.config.access_button_mf = False
        self.assertFalse(self.config.mf_unit_base)
        order = self._kiosk_order([("8", 4.25, 1000)])
        order.lines.extra_tax_data = {"mf_unit_base": True}
        order.recompute_prices()
        self.assertFalse(order.lines.extra_tax_data)
        self.assertAmounts(order, 3935.19, 314.81, 4250.00)

    def test_field_reaches_the_kiosk(self):
        self.assertIn("mf_unit_base", self.env["pos.config"]._load_pos_self_data_fields(self.config))
        self.assertIn(
            "extra_tax_data", self.env["pos.order.line"]._load_pos_self_data_fields(self.config)
        )
