from odoo import models, fields, api, _

import logging

_logger = logging.getLogger(__name__)


def _resolve_foreign_rate(rate, inverse_rate, decimals=2):
    """Tasa Bs/USD valida para una orden POS.

    Si el POS envia la tasa en 0 (por ejemplo una caja con el JS en cache o una orden
    restaurada del navegador), se reconstruye a partir de la tasa inversa de la orden:
    en base Bs la inversa es < 1 (~0,001) y la tasa Bs/USD es 1 / inversa, redondeada a
    los decimales de la moneda alterna (como hace el POS); cuando la inversa ya es >= 1
    (base USD) es la misma tasa. Sin ninguna de las dos devuelve 0.
    """
    if rate and rate > 0:
        return rate
    if inverse_rate and inverse_rate > 0:
        return round(1 / inverse_rate, decimals) if inverse_rate < 1 else inverse_rate
    return 0.0


class PosOrder(models.Model):
    _inherit = "pos.order"

    foreign_currency_id = fields.Many2one("res.currency", related="company_id.currency_foreign_id")
    foreign_amount_total = fields.Float(string="Foreign Total", readonly=True, required=True)
    foreign_currency_rate = fields.Float(readonly=True, required=False)
    foreign_inverse_rate = fields.Float(readonly=True, required=False)
    
    def _process_order(self, order, draft, existing_order):
        res = super()._process_order(order, draft, existing_order)
        order = self.browse(res)
        return res

    @api.model
    def _order_fields(self, ui_order):
        res = super()._order_fields(ui_order)
        _logger.info("UI ORDER: %s", ui_order)
        res["foreign_amount_total"] = ui_order["foreign_amount_total"]
        rate = ui_order["foreign_currency_rate"]
        inverse_rate = ui_order["foreign_inverse_rate"]
        session = self.env["pos.session"].browse(ui_order.get("pos_session_id"))
        foreign_currency = session.company_id.currency_foreign_id
        valid_rate = _resolve_foreign_rate(
            rate, inverse_rate, foreign_currency.decimal_places if foreign_currency else 2
        )
        if not rate or rate <= 0:
            _logger.warning(
                "POS order %s sent foreign_currency_rate=%s; rebuilt as %s from "
                "foreign_inverse_rate=%s",
                ui_order.get("name"), rate, valid_rate, inverse_rate,
            )
        res["foreign_currency_rate"] = valid_rate
        res["foreign_inverse_rate"] = inverse_rate
        return res

    def _payment_fields(self, order, ui_paymentline):
        res = super()._payment_fields(order,ui_paymentline)
        res["foreign_amount"] = ui_paymentline["foreign_amount"]
        # El pago hereda la tasa de la orden (ya corregida en _order_fields) si el POS la envia en 0.
        res["foreign_rate"] = ui_paymentline["foreign_rate"] or order.foreign_currency_rate
        return res

    def _get_valid_foreign_rate(self):
        """Tasa Bs/USD de la orden; si quedo guardada en 0 se reconstruye desde la inversa."""
        self.ensure_one()
        decimals = self.foreign_currency_id.decimal_places if self.foreign_currency_id else 2
        return _resolve_foreign_rate(
            self.foreign_currency_rate, self.foreign_inverse_rate, decimals
        )

    def _prepare_invoice_vals(self):
        self.ensure_one()
        res = super()._prepare_invoice_vals()
        # Ordenes ya guardadas con tasa 0: se reconstruye desde la inversa; si no hay
        # ninguna tasa valida no se fija la tasa a mano y la factura calcula la suya.
        foreign_rate = self._get_valid_foreign_rate()
        if foreign_rate:
            res.update(
                {
                    "foreign_rate": foreign_rate,
                    "foreign_inverse_rate": self.foreign_inverse_rate,
                    "manually_set_rate": True,
                }
            )
        return res

    def _export_for_ui(self, order):
        res = super()._export_for_ui(order)
        res["foreign_currency_rate"] = order.foreign_currency_rate
        return res 

    def get_payments_order_refund(self):
        return self.payment_ids.read()

    @api.model
    def _get_invoice_lines_values(self, line_values, pos_order_line):
        res = super()._get_invoice_lines_values(line_values, pos_order_line)
        res["foreign_price"] = pos_order_line.foreign_price
        return res
    @api.model
    def create_from_ui(self, orders, draft=False):
        return super(PosOrder, self.with_context(from_pos=True)).create_from_ui(orders, draft)

class PosOrderLine(models.Model):
    _inherit = "pos.order.line"

    foreign_currency_rate = fields.Float(related="order_id.foreign_currency_rate")
    foreign_price = fields.Float(readonly=True)

    def _prepare_refund_data(self, refund_order, PosOrderLineLot):
        res = super()._prepare_refund_data(refund_order, PosOrderLineLot)
        res.update({"foreign_price": self.foreign_price})
        return res 

    def _export_for_ui(self, orderline):
        res = super()._export_for_ui(orderline)
        res["foreign_price"] = orderline.foreign_price
        # Con la tasa ya resuelta: un reembolso de una orden guardada con tasa 0 no cae a la tasa del dia.
        res["foreign_currency_rate"] = orderline.order_id._get_valid_foreign_rate()
        # foreign_currency_rate es la tasa Bs/USD de la orden; el POS necesita
        # la tasa en la misma unidad que init_conversion_rate para calcular foreign_price.
        res["foreign_inverse_rate"] = orderline.order_id.foreign_inverse_rate
        return res

