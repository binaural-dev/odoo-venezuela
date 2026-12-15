from odoo import models, fields, api, _

import logging

_logger = logging.getLogger(__name__)


class ResCurrency(models.Model):
    _inherit = "res.currency"

    # TDE FIXME: move to l10n_ve_currency_rate_live
    edit_rate = fields.Boolean(
        compute="_compute_edit_rate",
    )

    def _compute_edit_rate(self):
        for record in self:
            record.edit_rate = (
                record.env.company.currency_provider == "bcv"
                and record.env.user.has_group(
                    "l10n_ve_accountant.group_fiscal_config_support"
                )
            )

    def is_venezuelan_bolivar(self):
        """True when this currency is the Venezuelan Bolívar, VEF or VES.

        Odoo keeps VEF (pre-2018 redenomination) and VES (current) as separate
        currency records, so callers that mean "the local Bolívar" must not
        hardcode either one alone or they'll misbehave for companies still on
        the other record.
        """
        return self.name in ("VEF", "VES")

    def _l10n_ve_foreign_price(self, price_unit, company, date):
        """Precio unitario de esta moneda expresado en la moneda alterna de la
        compania, sin redondear (ticket 16962).

        Igual que price_unit en Odoo 19: se guarda la conversion completa y la
        precision "Foreign Product Price" solo fija los decimales que se
        muestran (min_display_digits). Redondearlo hacia que el subtotal
        alterno (= precio alterno x cantidad) arrastrara el error multiplicado
        por la cantidad. Lo usan las lineas de factura, venta y compra.
        """
        foreign_currency = company.foreign_currency_id
        if not self or not foreign_currency:
            return 0.0
        if self == foreign_currency:
            return price_unit
        return self._convert(price_unit, foreign_currency, company, date, round=False)
