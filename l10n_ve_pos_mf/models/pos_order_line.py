from odoo import models
from odoo.tools import float_compare, float_round

from .account_tax import MF_UNIT_BASE_KEY


class PosOrderLine(models.Model):
    _inherit = "pos.order.line"

    def _prepare_base_line_for_taxes_computation(self):
        base_line = super()._prepare_base_line_for_taxes_computation()
        base_line[MF_UNIT_BASE_KEY] = self._mf_unit_base_mode()
        return base_line

    def _mf_unit_base_mode(self):
        """Cómo valora la MF la línea: "unit" (unitario a 4 decimales ×
        cantidad), "line" (mínimo fiscal: la línea completa) o False.

        Manda la marca que dejó el PdV al cobrar, no la configuración de la
        caja: una orden cobrada antes del cambio se factura y se cierra con los
        montos con que se cobró.

        KEEP IN SYNC WITH: static/src/unit_amounts/pos_order_unit_amounts.js
        """
        self.ensure_one()
        if not (self.extra_tax_data or {}).get(MF_UNIT_BASE_KEY):
            return False
        if self._mf_matches_fiscal_min() or self.refunded_orderline_id._mf_matches_fiscal_min():
            return "line"
        return "unit"

    def _mf_matches_fiscal_min(self):
        """Línea con cantidad > 1 facturada en el mínimo fiscal (0,01), por sus
        datos: precio 0,01 y el descuento que corresponde a su cantidad.

        KEEP IN SYNC WITH: static/src/overrides/PosOrderline.js
        :: _mfMatchesFiscalMinData
        """
        if not self:
            return False
        qty = abs(self.qty)
        if qty <= 1:
            return False
        discount = min(float_round((1 - 1 / qty) * 100, precision_digits=2), 99.99)
        return (
            float_compare(self.price_unit, 0.01, precision_digits=6) == 0
            and float_compare(self.discount, discount, precision_digits=6) == 0
        )

    def _mf_stamp_unit_base(self):
        """Marca las líneas de una orden que arma el servidor (autopago) como la
        marcaría el PdV al cobrar, o les quita la marca si no corresponde."""
        for line in self:
            extra_tax_data = dict(line.extra_tax_data or {})
            stamped = bool(extra_tax_data.pop(MF_UNIT_BASE_KEY, False))
            wanted = line.order_id.config_id.mf_unit_base
            if stamped != wanted:
                if wanted:
                    extra_tax_data[MF_UNIT_BASE_KEY] = True
                line.extra_tax_data = extra_tax_data or False
