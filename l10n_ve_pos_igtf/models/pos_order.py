from odoo import models, fields, api, _
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_is_zero, float_round


class PosOrder(models.Model):
    _inherit = "pos.order"

    igtf_amount = fields.Float()
    bi_igtf = fields.Float()
    # IGTF de la orden en la moneda de la COMPAÑÍA (Bs.), firmado como
    # `igtf_amount`. Lo llena el PdV en cajas de otra moneda (tarea 88203);
    # 0 = «no calculado en Bs.» y se convierte `igtf_amount` como siempre.
    company_igtf_amount = fields.Float(string="IGTF Amount in Company Currency")

    # NO declarar igtf_amount / bi_igtf / company_igtf_amount en _load_pos_data_fields: eso los
    # convierte en campos REACTIVOS del modelo JS, y update_igtf() los escribe
    # (incluso desde PosOrder.setup()). Cada escritura marca el registro
    # `_dirty`, lo que dispara el ciclo de sincronización/render del POS y
    # cuelga el navegador en un bucle. Se envían al backend desde
    # `PosOrder.serializeForORM` (order_model.js), que solo corre al sincronizar.

    def _get_total_with_igtf(self):
        """Total efectivo que el cliente debe pagar.

        ``amount_total`` es el total de la factura y NUNCA incluye el IGTF (el
        recargo no es un impuesto de línea; se factura aparte contra
        ``customer_account_igtf_id``). En cambio ``amount_paid`` sí lo incluye,
        porque el frontend fija ``pos.payment.amount = base + IGTF`` en las
        líneas con ``apply_igtf``.

        ``igtf_amount`` es un campo firmado (negativo en reembolsos), así que
        la suma vale igual para notas de crédito.
        """
        self.ensure_one()
        return self.currency_id.round(self.amount_total + self.igtf_amount)

    @api.model
    def get_refund_igtf(self, order_ids, exclude_order_ids=None):
        """IGTF cobrado en las órdenes originales y lo ya devuelto por reembolsos.

        Un reembolso devuelve el IGTF COBRADO en la orden original sin importar
        con qué métodos se reembolse. El frontend usa estos datos para fijar el
        IGTF del reembolso (``order_model.js::_getRefundIgtfTarget``).

        Todos los montos son POSITIVOS (abs) y están en la moneda de la orden,
        salvo ``company_igtf_amount`` y ``refunded_company_igtf_amount``, que
        están en la moneda de la compañía (Bs.) y valen 0 si la venta no tiene
        su IGTF calculado en Bs. (órdenes anteriores a la tarea 88203).
        ``refunded_*`` suman los reembolsos ya validados (ni borrador ni
        cancelados) de cada original; cuando un mismo reembolso toca varias
        originales, su IGTF se reparte entre ellas por monto de líneas.

        :param order_ids: ids de las órdenes originales.
        :param exclude_order_ids: reembolsos que no se cuentan (el que se está
            validando).
        :return: lista de dicts, uno por orden original.
        """
        if isinstance(order_ids, int):
            order_ids = [order_ids]
        originals = self.browse(order_ids or []).exists()
        if not originals:
            return []
        refund_lines = self.env["pos.order.line"].search(
            [
                ("refunded_orderline_id.order_id", "in", originals.ids),
                ("order_id.state", "not in", ("draft", "cancel")),
                ("order_id", "not in", list(exclude_order_ids or [])),
            ]
        )
        refunded = {
            order.id: {
                "amount_total": 0.0,
                "igtf_amount": 0.0,
                "bi_igtf": 0.0,
                "company_igtf_amount": 0.0,
            }
            for order in originals
        }
        for refund in refund_lines.order_id:
            lines = refund_lines.filtered(lambda line: line.order_id == refund)
            # Denominador: TODAS las líneas reembolsadas del reembolso, no solo
            # las de las originales consultadas. Valor absoluto de la SUMA (una
            # línea de descuento resta), igual que el frontend.
            total = abs(
                sum(refund.lines.filtered("refunded_orderline_id").mapped("price_subtotal_incl"))
            )
            for original in lines.refunded_orderline_id.order_id:
                share_lines = lines.filtered(
                    lambda line: line.refunded_orderline_id.order_id == original
                )
                amount = abs(sum(share_lines.mapped("price_subtotal_incl")))
                values = refunded[original.id]
                values["amount_total"] += amount
                if refund.amount_total < 0:
                    ratio = amount / total if total else 0.0
                    values["igtf_amount"] += abs(refund.igtf_amount) * ratio
                    values["bi_igtf"] += abs(refund.bi_igtf) * ratio
                    values["company_igtf_amount"] += (
                        abs(refund.company_igtf_amount) * ratio
                    )
                elif original.amount_total:
                    # Cambio con total neto positivo: su IGTF es el de una
                    # venta nueva, no devuelve nada. Cuenta la parte de la
                    # ORIGINAL que devolvió, para que un reembolso posterior
                    # no devuelva de más.
                    ratio = amount / abs(original.amount_total)
                    values["igtf_amount"] += abs(original.igtf_amount) * ratio
                    values["bi_igtf"] += abs(original.bi_igtf) * ratio
                    values["company_igtf_amount"] += (
                        abs(original.company_igtf_amount) * ratio
                    )
        return [
            {
                "id": order.id,
                "amount_total": abs(order.amount_total),
                "igtf_amount": abs(order.igtf_amount),
                "bi_igtf": abs(order.bi_igtf),
                "company_igtf_amount": abs(order.company_igtf_amount),
                "refunded_amount_total": order.currency_id.round(
                    refunded[order.id]["amount_total"]
                ),
                "refunded_igtf_amount": order.currency_id.round(
                    refunded[order.id]["igtf_amount"]
                ),
                "refunded_bi_igtf": order.currency_id.round(
                    refunded[order.id]["bi_igtf"]
                ),
                "refunded_company_igtf_amount": order.company_id.currency_id.round(
                    refunded[order.id]["company_igtf_amount"]
                ),
            }
            for order in originals
        ]

    def _check_refund_igtf_cap(self):
        """El IGTF de un reembolso no puede superar el IGTF pendiente de devolver
        de sus órdenes originales (cobrado menos lo ya devuelto)."""
        self.ensure_one()
        originals = self.lines.refunded_orderline_id.order_id
        # Un cambio con total neto positivo no es un reembolso de IGTF.
        if not originals or self.amount_total >= 0:
            return
        data = self.get_refund_igtf(originals.ids, exclude_order_ids=self.ids)
        pending = sum(
            max(item["igtf_amount"] - item["refunded_igtf_amount"], 0.0)
            for item in data
        )
        if abs(self.igtf_amount) > pending + self.currency_id.rounding:
            raise ValidationError(
                _(
                    "The IGTF of refund %(order)s (%(igtf)s) exceeds the IGTF "
                    "pending to be refunded from the original order (%(pending)s). "
                    "A refund only returns the IGTF that was charged on the sale.",
                    order=self.name,
                    igtf=self.currency_id.format(abs(self.igtf_amount)),
                    pending=self.currency_id.format(pending),
                )
            )

    def action_pos_order_paid(self):
        self.ensure_one()

        if self.currency_id.is_zero(self.igtf_amount):
            return super().action_pos_order_paid()

        self._check_refund_igtf_cap()

        # Copia deliberada de point_of_sale/models/pos_order.py::
        # action_pos_order_paid (Odoo 19). El core compara amount_total contra
        # amount_paid con su propia lógica inline y no expone ningún hook
        # factorizado (_get_rounded_amount / _is_pos_order_paid NO participan),
        # así que la única forma de comparar contra el total CON IGTF es
        # replicar el método. Las órdenes sin IGTF delegan en super() arriba,
        # de modo que un cambio del core solo puede afectar a esta rama.
        # REVISAR EN CADA UPGRADE.
        total_with_igtf = self._get_total_with_igtf()

        if not self.config_id.cash_rounding \
           or self.config_id.only_round_cash_method \
           and not any(p.payment_method_id.is_cash_count for p in self.payment_ids):
            total = total_with_igtf
        else:
            total = float_round(
                total_with_igtf,
                precision_rounding=self.config_id.rounding_method.rounding,
                rounding_method=self.config_id.rounding_method.rounding_method,
            )

        isPaid = float_is_zero(
            total - self.amount_paid, precision_rounding=self.currency_id.rounding
        )

        if not isPaid and not self.config_id.cash_rounding:
            raise UserError(_("Order %s is not fully paid.", self.name))
        elif not isPaid and self.config_id.cash_rounding:
            currency = self.currency_id
            if self.config_id.rounding_method.rounding_method == "HALF-UP":
                maxDiff = currency.round(self.config_id.rounding_method.rounding / 2)
            else:
                maxDiff = currency.round(self.config_id.rounding_method.rounding)

            diff = currency.round(total_with_igtf - self.amount_paid)
            if not abs(diff) <= maxDiff:
                raise UserError(_("Order %s is not fully paid.", self.name))

        self.write({"state": "paid"})

        return True

    def _is_pos_order_paid(self):
        # Usado por el asistente de pago desde backend (wizard/pos_payment.py).
        # Mismo criterio que action_pos_order_paid: el cliente debe cubrir el
        # total de la factura más el IGTF.
        if self.currency_id.is_zero(self.igtf_amount):
            return super()._is_pos_order_paid()

        amount_total = self._get_total_with_igtf()
        if float_is_zero(
            self.refunded_order_id.amount_total + amount_total,
            precision_rounding=self.currency_id.rounding,
        ):
            amount_total = -self.refunded_order_id.amount_paid
        return float_is_zero(
            self._get_rounded_amount(amount_total) - self.amount_paid,
            precision_rounding=self.currency_id.rounding,
        )

    def _create_invoice(self, move_vals):
        res = super()._create_invoice(move_vals)
        res.write({"bi_igtf": abs(self.bi_igtf)})
        return res
