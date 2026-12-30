from math import copysign

from odoo import api, models, fields, _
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
        con qué métodos se reembolse. Con estos datos se revisa el tope del IGTF
        de un reembolso (``_check_refund_igtf_cap``).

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
        refunded = originals._get_refunded_igtf_amounts(exclude_order_ids)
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

    def _get_refunded_igtf_amounts(self, exclude_order_ids=None):
        """What the validated refunds of each order already gave back.

        Only place that shares the IGTF of a refund among the orders it
        refunds: the PoS (``get_refund_igtf_data``) and the cap of
        ``_check_refund_igtf_cap`` read it, so both see the same pending IGTF.
        Positive amounts, not rounded, by order id. ``foreign_igtf_amount`` is
        in the alternate currency and ``company_igtf_amount`` in the currency of
        the company.
        """
        refund_lines = self.env["pos.order.line"].search(
            [
                ("refunded_orderline_id.order_id", "in", self.ids),
                ("order_id.state", "not in", ("draft", "cancel")),
                ("order_id", "not in", list(exclude_order_ids or [])),
            ]
        )
        refunded = {
            order.id: {
                "amount_total": 0.0,
                "igtf_amount": 0.0,
                "bi_igtf": 0.0,
                "foreign_igtf_amount": 0.0,
                "company_igtf_amount": 0.0,
            }
            for order in self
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
                    values["foreign_igtf_amount"] += (
                        refund._get_foreign_igtf_amount() * ratio
                    )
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
                    values["foreign_igtf_amount"] += (
                        original._get_foreign_igtf_amount() * ratio
                    )
                    values["company_igtf_amount"] += (
                        abs(original.company_igtf_amount) * ratio
                    )
        return refunded

    def _get_foreign_igtf_amount(self):
        """IGTF of the payments of the order in the alternate currency, positive."""
        self.ensure_one()
        return abs(
            sum(self.payment_ids.filtered("include_igtf").mapped("foreign_igtf_amount"))
        )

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

    @api.model
    def _process_order(self, order, existing_order):
        """Settle an order that was already on the server against its total with
        the IGTF.

        When a synchronized order is paid, core compares what was paid with the
        total of the lines on the server and, if they differ, leaves the order
        in draft because another device changed its lines. The IGTF is paid but
        is in no line, so every order that was already a draft on the server
        stayed open once paid with IGTF. ``_get_order_tax_totals`` adds the IGTF
        to that total; lines changed on another device still differ.
        """
        if existing_order:
            existing_order = existing_order.with_context(l10n_ve_pos_igtf_settlement=True)
        return super()._process_order(order, existing_order)

    def _get_order_tax_totals(self):
        """With the IGTF only for the comparison of ``_process_order``, the one
        that asks for the archived records too (``active_test=False``): the
        prices of the order and its receipt never include it."""
        totals = super()._get_order_tax_totals()
        context = self.env.context
        if (
            context.get("l10n_ve_pos_igtf_settlement")
            and context.get("active_test") is False
            and not self.currency_id.is_zero(self.igtf_amount)
        ):
            total = totals["total_amount_currency"]
            totals["total_amount_currency"] = total + copysign(self.igtf_amount, total)
        return totals

    def action_pos_order_paid(self):
        self.ensure_one()

        if self.currency_id.is_zero(self.igtf_amount):
            return super().action_pos_order_paid()

        self._check_refund_igtf_cap()

        # Copia deliberada de point_of_sale/models/pos_order.py::
        # action_pos_order_paid (Odoo 20). El core compara amount_total contra
        # amount_paid con su propia lógica inline y no expone ningún hook
        # factorizado (_get_rounded_amount / _is_pos_order_paid NO participan),
        # así que la única forma de comparar contra el total CON IGTF es
        # replicar el método. Las órdenes sin IGTF delegan en super() arriba,
        # de modo que un cambio del core solo puede afectar a esta rama.
        # REVISAR EN CADA UPGRADE.
        total_with_igtf = self._get_total_with_igtf()

        if not self.config_id.cash_rounding \
           or self.config_id.only_round_cash_method \
           and not any(p.payment_method_id.type == "cash" for p in self.payment_ids):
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

    @api.model
    def get_refund_igtf_data(self, order_ids):
        """IGTF that the original orders of a refund can still give back.

        A refund gives back the IGTF the customer paid on the sale, in
        proportion to what it refunds, whatever methods it is paid with: the
        PoS computes its share from the amounts returned here
        (``l10n_ve_pos_igtf`` order_model.js, ``_igtfRefundShare``). Each
        amount is what the original order charged minus what its previous
        refunds already gave back, so successive partial refunds add up to the
        IGTF of the sale and the last one takes the exact remainder. A refund
        of several orders takes, of each, the part of its lines that refunds
        that order.

        Returns one dict per original order, with positive amounts: ``id``,
        ``amount_total`` (invoice total still to refund), ``igtf_amount``,
        ``bi_igtf``, ``foreign_igtf_amount`` (IGTF in the alternate currency)
        and ``company_igtf_amount`` (IGTF in the currency of the company, 0 when
        the sale did not store it).
        """
        if not order_ids:
            return []
        if isinstance(order_ids, int):
            order_ids = [order_ids]
        result = []
        for order in self.browse(order_ids).exists():
            result.append(order._get_refund_igtf_remaining())
        return result

    def _get_refund_igtf_remaining(self):
        self.ensure_one()
        currency = self.currency_id
        foreign_currency = self.company_id.foreign_currency_id or currency
        company_currency = self.company_id.currency_id
        charged = {
            "amount_total": abs(self.amount_total),
            "igtf_amount": abs(self.igtf_amount),
            "bi_igtf": abs(self.bi_igtf),
            "foreign_igtf_amount": self._get_foreign_igtf_amount(),
            "company_igtf_amount": abs(self.company_igtf_amount),
        }
        refunded = self._get_refunded_igtf_amounts()[self.id]
        remaining = {"id": self.id}
        for key, value in charged.items():
            if key == "foreign_igtf_amount":
                rounding = foreign_currency
            elif key == "company_igtf_amount":
                rounding = company_currency
            else:
                rounding = currency
            remaining[key] = max(rounding.round(value - refunded[key]), 0.0)
        return remaining

    def _prepare_account_move_line_data_for_payments(self, partner=None):
        """Add the IGTF of the payments each entry groups to its metadata and,
        on an invoice, take it out of its ``payment_term`` line.

        The payments of an order that pays IGTF add up to the invoice total
        plus the IGTF (``pos.payment.amount`` is base + IGTF), but the invoice
        only owes its total: the IGTF is not a tax line of the invoice, it is
        settled apart (``pos.payment.method._create_payment_line``). Closing
        entries (no partner) are left as core builds them.
        """
        result = super()._prepare_account_move_line_data_for_payments(partner)
        for entry in result:
            metadata = entry["metadata"]
            payments = metadata.get("payments", self.env["pos.payment"]).filtered(
                "include_igtf"
            )
            igtf = self.currency_id[:1].round(sum(payments.mapped("igtf_amount")))
            metadata["igtf_amount"] = igtf
            metadata["foreign_igtf_amount"] = sum(payments.mapped("foreign_igtf_amount"))
            metadata["company_igtf_amount"] = sum(payments.mapped("company_igtf_amount"))
            if igtf and partner:
                entry["account.move.line"]["amount_currency"] -= igtf
        return result
