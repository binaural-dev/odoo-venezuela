from odoo import fields, models, _
from odoo.exceptions import UserError


class AccountMove(models.Model):
    _inherit = "account.move"

    def button_draft(self):
        """
        Validate if the journal entry is linked to a POS session that is still opened

        The sessions are read with ``sudo()``: billing users without the Point of
        Sale also reset invoices to draft, and the check must hold for them too.
        """
        pos_session_opened = self.env["pos.session"].sudo().search(
            [("state", "=", "opened"), ("company_id", "=", self.env.company.id)]
        )
        for pos_session in pos_session_opened:
            all_related_moves = pos_session._get_related_account_moves()
            if (
                self.id in all_related_moves.mapped(lambda x: x.id)
                and not self.env.company.pos_move_to_draft
            ):
                raise UserError(
                    _("You cannot modify a journal entry linked to a POS session that is still opened")
                )
        return super().button_draft()

    def _post(self, soft=True):
        """Keep in ``l10n_ve_pos_payments_data`` the closing entry of a session
        that core has just posted, for ``pos.payment.method._create_payment_line``
        to stamp its alternate amounts before core reconciles it."""
        posted = super()._post(soft)
        data = self.env.context.get("l10n_ve_pos_payments_data")
        if data is not None and data.get("session_closing") and not data.get("move"):
            data["move"] = posted.filtered(
                lambda move: move.move_type in ("out_invoice", "out_refund")
            )[:1]
        return posted


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    pos_order_line_ids = fields.Many2many("pos.order.line", copy=False)
