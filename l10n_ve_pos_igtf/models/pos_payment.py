from odoo import api, fields, models, _
from odoo.tools import formatLang, float_is_zero, float_compare
from odoo.tools.float_utils import float_round

import logging

_logger = logging.getLogger(__name__)


class PosPayment(models.Model):
    _inherit = "pos.payment"

    include_igtf = fields.Boolean()
    igtf_amount = fields.Float()
    foreign_igtf_amount = fields.Float()
    # IGTF del pago en la moneda de la COMPAÑÍA (Bs.), firmado como
    # `igtf_amount`. Solo lo llena el PdV en cajas cuya moneda no es la de la
    # compañía, donde el IGTF se calcula en Bs. igual que la máquina fiscal
    # (tarea 88203). 0 = «no calculado en Bs.»: el asiento convierte
    # `igtf_amount` con la tasa del pago, como siempre.
    company_igtf_amount = fields.Float(string="IGTF Amount in Company Currency")

    # NO declarar include_igtf / igtf_amount / foreign_igtf_amount /
    # company_igtf_amount en
    # _load_pos_data_fields: los volvería campos REACTIVOS y update_igtf() los
    # reescribe en cada recálculo, marcando los pagos `_dirty` y colgando el
    # POS en un bucle de render/sync. Los inyecta `PosOrder.serializeForORM`
    # (order_model.js) en los comandos de payment_ids, porque las líneas hijas
    # se serializan por recursión directa (``deepSerialization``) y nunca pasan
    # por el `serializeForORM` del modelo JS de pos.payment.

    def _create_payment_moves(self, is_reverse=False):
        # Reimplementa el metodo completo de l10n_ve_pos en vez de llamar a
        # super(): el split IGTF necesita una linea de credito extra (hacia
        # customer_account_igtf_id) con montos calculados aparte, que no
        # encaja en como l10n_ve_pos/el core arman sus lineas sin una
        # reescritura mayor. Ver openspec/changes/
        # l10n-ve-pos-igtf-payment-moves-foreign-rate-fix/proposal.md para el
        # analisis completo (incluye el bug que esto causo con foreign_rate).
        result = self.env["account.move"]
        for payment in self:
            order = payment.pos_order_id
            add_credit_line_vals = False
            payment_method = payment.payment_method_id
            if payment_method.type == "pay_later" or float_is_zero(
                payment.amount, precision_rounding=order.currency_id.rounding
            ):
                continue
            accounting_partner = self.env["res.partner"]._find_accounting_partner(
                payment.partner_id
            )
            pos_session = order.session_id
            journal = pos_session.config_id.journal_id
            payment_move = (
                self.env["account.move"]
                .with_context(default_journal_id=journal.id, from_pos=True)
                .create(
                    {
                        "journal_id": journal.id,
                        "date": fields.Date.context_today(order, order.date_order),
                        "ref": _("Invoice payment for %s (%s) using %s")
                        % (order.name, order.account_move.name, payment_method.name),
                        "pos_payment_ids": payment.ids,
                    }
                )
            )
            result |= payment_move
            payment.write({"account_move_id": payment_move.id})
            amounts = pos_session._update_amounts(
                {"amount": 0, "amount_converted": 0},
                {"amount": payment.amount},
                payment.payment_date,
            )
            # El IGTF del pago (`igtf_amount`) viene en la moneda de la caja
            # (la del pago, como `payment.amount`). Se convierte con la misma
            # tasa que el pago: usar el monto de la caja tal cual en la columna
            # de la compañía mezclaba monedas en cajas que no están en Bs.
            amount_igtf = float_round(
                payment.igtf_amount,
                precision_rounding=payment.currency_id.rounding,
            )
            igtf_amounts = pos_session._update_amounts(
                {"amount": 0, "amount_converted": 0},
                {"amount": amount_igtf},
                payment.payment_date,
            )
            # Caja en otra moneda con el IGTF ya calculado en Bs. (88203): la
            # línea del IGTF lleva ese monto exacto y la CxC el resto, para que
            # el asiento cuadre con lo que cobra la máquina fiscal. Redondear la
            # conversión del IGTF de la caja daba hasta 1 Bs. de diferencia. Con
            # 0 (órdenes viejas, caja en Bs.) se convierte como siempre.
            if (
                payment.include_igtf
                and not order.company_id.currency_id.is_zero(payment.company_igtf_amount)
                and payment.currency_id != order.company_id.currency_id
            ):
                igtf_amounts["amount_converted"] = payment.company_igtf_amount
            if payment.include_igtf:
                if not order.currency_id.is_zero(amounts["amount"] - igtf_amounts["amount"]):
                    amount_without_igtf = float_round(
                        payment.foreign_amount - payment.foreign_igtf_amount,
                        precision_rounding=payment.currency_id.rounding,
                    )
                    add_credit_line_vals = pos_session._credit_amounts(
                        {
                            "account_id": accounting_partner.with_company(
                                order.company_id
                            ).property_account_receivable_id.id,
                            "partner_id": accounting_partner.id,
                            "move_id": payment_move.id,
                            "not_foreign_recalculate": True,
                            "foreign_debit": abs(amount_without_igtf)
                            if amount_without_igtf < 0
                            else 0,
                            "foreign_credit": abs(amount_without_igtf)
                            if amount_without_igtf > 0
                            else 0,
                        },
                        amounts["amount"] - igtf_amounts["amount"],
                        amounts["amount_converted"] - igtf_amounts["amount_converted"],
                    )

                credit_line_vals = pos_session._credit_amounts(
                    {
                        "account_id": order.company_id.customer_account_igtf_id.id,
                        "partner_id": accounting_partner.id,
                        "move_id": payment_move.id,
                        "not_foreign_recalculate": True,
                        "foreign_debit": abs(payment.foreign_igtf_amount)
                        if payment.foreign_igtf_amount < 0
                        else 0,
                        "foreign_credit": abs(payment.foreign_igtf_amount)
                        if payment.foreign_igtf_amount > 0
                        else 0,
                    },
                    igtf_amounts["amount"],
                    igtf_amounts["amount_converted"],
                )
            else:
                credit_line_vals = pos_session._credit_amounts(
                    {
                        "account_id": accounting_partner.with_company(
                            order.company_id
                        ).property_account_receivable_id.id,  # The field being company dependant, we need to make sure the right value is received.
                        "partner_id": accounting_partner.id,
                        "move_id": payment_move.id,
                        "not_foreign_recalculate": True,
                        "foreign_debit": abs(payment.foreign_amount)
                        if payment.foreign_amount < 0
                        else 0,
                        "foreign_credit": abs(payment.foreign_amount)
                        if payment.foreign_amount > 0
                        else 0,
                    },
                    amounts["amount"],
                    amounts["amount_converted"],
                )

            is_split_transaction = payment.payment_method_id.split_transactions
            if is_split_transaction and is_reverse:
                reversed_move_receivable_account_id = accounting_partner.with_company(
                    order.company_id
                ).property_account_receivable_id.id
            elif is_reverse:
                reversed_move_receivable_account_id = (
                    payment.payment_method_id.receivable_account_id.id
                    or self.company_id.account_default_pos_receivable_account_id.id
                )
            else:
                reversed_move_receivable_account_id = (
                    self.company_id.account_default_pos_receivable_account_id.id
                )
            debit_line_vals = pos_session._debit_amounts(
                {
                    "account_id": reversed_move_receivable_account_id,
                    "move_id": payment_move.id,
                    "partner_id": accounting_partner.id
                    if is_split_transaction and is_reverse
                    else False,
                    "not_foreign_recalculate": True,
                    "foreign_debit": abs(payment.foreign_amount)
                    if payment.foreign_amount > 0
                    else 0,
                    "foreign_credit": abs(payment.foreign_amount)
                    if payment.foreign_amount < 0
                    else 0,
                },
                amounts["amount"],
                amounts["amount_converted"],
            )

            if add_credit_line_vals:
                self.env["account.move.line"].with_context(check_move_validity=False).create(
                    [add_credit_line_vals]
                )

            self.env["account.move.line"].with_context(check_move_validity=False).create(
                [credit_line_vals, debit_line_vals]
            )
            payment_move._post()

            # Sin esto, manually_set_rate queda en False y el create() de
            # l10n_ve_accountant (account_move.py) dispara _compute_rate(),
            # que sobreescribe foreign_rate/foreign_inverse_rate con la tasa
            # del dia en vez de la tasa realmente pactada en el pago. Mismo
            # write que hace l10n_ve_pos/models/pos_payment.py, que aqui no
            # se hereda porque este metodo no llama a super().
            rate_vals = order.config_id._get_move_foreign_rate_vals(payment.foreign_rate)
            if rate_vals:
                payment_move.write(rate_vals)
        return result
