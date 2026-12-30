from odoo import models


class AccountMove(models.Model):
    _inherit = "account.move"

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
