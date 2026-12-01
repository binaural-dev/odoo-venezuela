from odoo import api, models


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    def _price_included_split(self):
        """En una factura que se valora como la máquina fiscal
        (`account.move._mf_company_unit_applies`), la base y el total con IVA
        en Bs de una línea con IVA incluido son los de la MF: el ítem (unitario
        en Bs × cantidad) y su parte de la base de la alícuota. Así
        `l10n_ve_accountant`, que rehace la base de estas líneas en cada
        sincronización y calcula su IVA como total − base, deja los mismos
        montos que `_mf_sync_company_unit_amounts`. Los montos en la moneda de
        la factura no cambian, salvo en una factura en Bs, donde son los
        mismos."""
        split = super()._price_included_split()
        move = self.move_id
        if split is None or not move._mf_company_unit_applies():
            return split
        groups = move._mf_company_unit_groups()
        if not groups:
            return split
        sign = move.direction_sign
        same_currency = move.currency_id == move.company_currency_id
        for group in groups.values():
            for line, base, vat in group["lines"]:
                if line == self:
                    base, included = sign * base, sign * (base + vat)
                    if same_currency:
                        return (base, base, included, included)
                    return (split[0], base, split[2], included)
        return split

    @api.model
    def _apply_product_real_portion(self, lines):
        """Una factura valorada como la máquina fiscal no reparte la
        diferencia contra Σ USD × tasa: cada línea vale su unitario en Bs ×
        cantidad (`account.move._mf_company_unit_amounts`)."""
        own = lines.move_id.filtered(lambda move: move._mf_company_unit_applies())
        return super()._apply_product_real_portion(lines.filtered(lambda l: l.move_id not in own))
