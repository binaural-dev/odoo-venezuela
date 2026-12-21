from odoo import models
from odoo.tools import SQL


class SaleReport(models.Model):
    _inherit = "sale.report"

    # Tasa (moneda alterna por unidad de la moneda del PdV) a la que se valora
    # cada línea: en reembolsos usa la tasa de la venta original (igual que
    # ``report.pos.order`` y ``pos.order._get_payment_foreign_rate``) para que
    # venta y reembolso se anulen en USD aunque ocurran en días con distinta
    # tasa. Sin tasa en las órdenes, devuelve 1.0 solo si la caja opera en la
    # propia moneda alterna, y 0.0 en otro caso (nunca 1.0 sobre bolívares).
    def _foreign_rate_sql(self, table):
        return SQL(
            "COALESCE(NULLIF(%s, 0), NULLIF(%s, 0), "
            "CASE WHEN %s = %s THEN 1.0 ELSE 0.0 END)",
            table.refunded_orderline_id.order_id.foreign_currency_rate,
            table.order_id.foreign_currency_rate,
            table.order_id.config_id.currency_id,
            table.order_id.company_id.foreign_currency_id,
        )

    def _foreign_pos_amount_sql(self, table, amount):
        return SQL(
            "SUM(ROUND((SIGN(%s) * SIGN(%s) * ABS(%s) * %s)::numeric, "
            "COALESCE(%s, 2)))::double precision",
            table.qty,
            table.price_unit,
            amount,
            self._foreign_rate_sql(table),
            table.order_id.company_id.foreign_currency_id.decimal_places,
        )

    def _select_pos_dict(self, table):
        return super()._select_pos_dict(table) | {
            "foreign_currency_id": SQL("%s", table.order_id.company_id.foreign_currency_id),
            "foreign_untaxed_total": self._foreign_pos_amount_sql(table, table.price_subtotal),
            "foreign_total_billed": self._foreign_pos_amount_sql(table, table.price_subtotal_incl),
        }

    def _groupby_pos_list(self, table):
        return super()._groupby_pos_list(table) + [
            table.order_id.company_id.foreign_currency_id,
        ]
