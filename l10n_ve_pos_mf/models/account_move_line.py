from odoo import models

from .account_tax import MF_UNIT_BASE_KEY


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    def _price_included_split(self):
        """`l10n_ve_accountant` rehace la base de cada línea con IVA incluido
        como precio × cantidad ÷ (1 + tasa). En la factura de una orden valorada
        como la MF los montos ya vienen fijos en `extra_tax_data`
        (`pos.order._get_invoice_lines_values`) y los usa el core: no se rehacen.
        Si alguien cambia el precio, la cantidad o el impuesto, el core descarta
        esos montos y la línea vuelve al cálculo normal."""
        if self._mf_has_pos_unit_amounts():
            return None
        return super()._price_included_split()

    def _mf_has_pos_unit_amounts(self):
        self.ensure_one()
        extra_tax_data = self.extra_tax_data
        if not extra_tax_data or not extra_tax_data.get(MF_UNIT_BASE_KEY):
            return False
        imported = self.env["account.tax"]._import_base_line_extra_tax_data(
            {
                "tax_ids": self.tax_ids,
                "currency_id": self.currency_id,
                "price_unit": self.price_unit,
                "discount": self.discount,
                "quantity": self.quantity,
                "rate": 1.0,
            },
            extra_tax_data,
        )
        return "manual_total_excluded" in imported
