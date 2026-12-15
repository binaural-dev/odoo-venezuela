from odoo import models


class SaleReport(models.Model):
    _inherit = "sale.report"

    # Tasa (moneda alterna por unidad de la moneda del PdV) a la que se valora
    # cada línea: en reembolsos usa la tasa de la venta original (igual que
    # ``report.pos.order`` y ``pos.order._get_payment_foreign_rate``) para que
    # venta y reembolso se anulen en USD aunque ocurran en días con distinta
    # tasa. Sin tasa en las órdenes, devuelve 1.0 solo si la caja opera en la
    # propia moneda alterna, y 0.0 en otro caso (nunca 1.0 sobre bolívares).
    _FOREIGN_RATE_SQL = """
        COALESCE(
            NULLIF(l10n_ve_refund_src_order.foreign_currency_rate, 0),
            NULLIF(pos.foreign_currency_rate, 0),
            CASE
                WHEN config.currency_id = l10n_ve_rc.foreign_currency_id THEN 1.0
                ELSE 0.0
            END
        )
    """

    def _from_pos(self):
        return (
            super()._from_pos()
            + """
                LEFT JOIN res_company l10n_ve_rc ON l10n_ve_rc.id = pos.company_id
                LEFT JOIN res_currency l10n_ve_fcu ON l10n_ve_fcu.id = l10n_ve_rc.foreign_currency_id
                LEFT JOIN pos_order_line l10n_ve_refund_src_line
                    ON l10n_ve_refund_src_line.id = l.refunded_orderline_id
                LEFT JOIN pos_order l10n_ve_refund_src_order
                    ON l10n_ve_refund_src_order.id = l10n_ve_refund_src_line.order_id
            """
        )

    def _group_by_pos(self):
        return (
            super()._group_by_pos()
            + """,
                l10n_ve_rc.foreign_currency_id,
                l10n_ve_fcu.decimal_places"""
        )

    def _foreign_pos_amount_sql(self, amount_column):
        return f"""
            SUM(
                ROUND(
                    (
                        SIGN(l.qty) * SIGN(l.price_unit) * ABS(l.{amount_column})
                        * {self._FOREIGN_RATE_SQL}
                    )::numeric,
                    COALESCE(l10n_ve_fcu.decimal_places, 2)
                )
            )::double precision
        """

    def _available_additional_pos_fields(self):
        res = super()._available_additional_pos_fields()
        res.update({
            "foreign_currency_id": "l10n_ve_rc.foreign_currency_id",
            "foreign_untaxed_total": self._foreign_pos_amount_sql("price_subtotal"),
            "foreign_total_billed": self._foreign_pos_amount_sql("price_subtotal_incl"),
        })
        return res
