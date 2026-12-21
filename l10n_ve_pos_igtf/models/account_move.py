from odoo import api, models


class AccountMove(models.Model):
    _inherit = "account.move"

    @api.depends("amount_residual")
    def compute_bi_igtf(self):
        """Take the IGTF fields of the invoice of a POS order from the order.

        ``l10n_ve_igtf`` reads them from the payment entries of the invoice
        (an entry with a bank line, the receivable and the IGTF line). The POS
        settles the IGTF in its own entry (``pos.payment.method._create_igtf_move``),
        so the base and the amount the cashier charged are read from the order
        instead, the values the invoice had in Odoo 19: base taxable of the
        IGTF, IGTF charged, the base in the currency of the invoice and the
        maximum the IGTF could reach on it. The credit note of a refund takes
        them from its refund order the same way (task 88776): the IGTF it gives
        back, whatever state the core leaves the credit note in.
        """
        super().compute_bi_igtf()
        for move in self.filtered(lambda move: move.move_type in ("out_invoice", "out_refund")):
            orders = move.sudo().pos_order_ids.filtered(
                lambda order: not order.currency_id.is_zero(order.igtf_amount)
            )
            if not orders:
                continue
            company = move.company_id
            total = abs(move.amount_total_signed)
            base = min(sum(abs(order.bi_igtf) for order in orders), total)
            foreign_base = min(
                company.currency_id._convert(
                    base,
                    move.currency_id,
                    company,
                    move.invoice_date or move.date,
                ),
                abs(move.amount_total),
            )
            move.bi_igtf = base
            move.alter_bi_igtf = sum(abs(order.igtf_amount) for order in orders)
            move.foreign_bi_igtf = foreign_base
            move.igtf_top_aply = base * company.igtf_percentage / 100

    def _igtf_base_is_computable(self):
        # La NC de un reembolso del PdV nace con `reversed_entry_id` (la
        # factura de la venta) y el core la deja en payment_state 'reversed'
        # aunque se salde con el asiento de pago del reembolso, que sí lleva la
        # línea de IGTF. `l10n_ve_igtf` deja sin base toda factura en
        # 'reversed'; sin esta excepción la NC del PdV quedaría con bi_igtf en 0.
        # sudo(): el usuario puede no leer las órdenes (como en
        # binaural_pos_multicurrency).
        res = super()._igtf_base_is_computable()
        if res:
            return res
        return bool(
            self.move_type == "out_refund"
            and self.payment_state == "reversed"
            and self.sudo().pos_order_ids
        )
