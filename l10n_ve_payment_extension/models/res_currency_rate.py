from odoo import api, models

from .tax_unit import INDEXED_UT_CURRENCIES


class ResCurrencyRate(models.Model):
    _inherit = "res.currency.rate"

    def _indexed_ut_dates(self):
        """Dates of the rates in `self` that can change the indexed tax unit."""
        currencies = [self.env.ref(xmlid) for xmlid in INDEXED_UT_CURRENCIES]
        return {
            rate.name for rate in self
            if rate.currency_id in currencies
            and (rate.company_id or self.env.company).currency_id.is_venezuelan_bolivar()
        }

    def _sync_indexed_tax_unit(self, dates):
        # The earliest date also recomputes every later automatic unit.
        if dates:
            self.env.flush_all()
            self.env["tax.unit"]._sync_from_currency_rates(min(dates))

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._sync_indexed_tax_unit(records._indexed_ut_dates())
        return records

    def write(self, vals):
        dates = self._indexed_ut_dates()
        res = super().write(vals)
        self._sync_indexed_tax_unit(dates | self._indexed_ut_dates())
        return res

    def unlink(self):
        dates = self._indexed_ut_dates()
        res = super().unlink()
        self._sync_indexed_tax_unit(dates)
        return res
