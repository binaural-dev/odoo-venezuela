from odoo import models
from odoo.tools import float_round


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    def _mf_foreign_unit_price(self):
        """Net unit price in Bs of a line of a company that does not work in
        Bs, rounded as the fiscal machine prints it: alternate price minus
        discount, with the decimals of its number format (Flag 21)."""
        self.ensure_one()
        price = self.foreign_price * (1 - self._get_effective_discount_percent() / 100.0)
        return float_round(price, precision_digits=self.company_id._mf_price_digits())

    def _set_foreign_amounts(self, discount):
        """The fiscal machine prints unit price x quantity, so the entry in Bs
        is valued from the same unit price."""
        if self.display_type != "product" or not self.move_id._mf_foreign_unit_valued():
            return super()._set_foreign_amounts(discount)
        self.foreign_subtotal, self.foreign_price_total = self._get_foreign_taxes()._l10n_ve_foreign_amounts(
            self._mf_foreign_unit_price(), self.quantity, 0.0, self.foreign_currency_id,
            product=self.product_id, partner=self.partner_id, is_refund=self.is_refund,
        )
