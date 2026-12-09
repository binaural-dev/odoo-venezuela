"""Pago en borrador con fecha en un período bloqueado (TA-88008).

* Aviso en el formulario (`l10n_ve_date_message`), recalculado al cambiar la
  fecha, el diario o el monto, solo en borrador.
* «Confirmar» (el botón pasa `l10n_ve_confirm_lock_date`) abre un diálogo si la
  fecha va a cambiar; «Volver» no publica nada.
* Al publicar con la fecha movida queda una nota en el chatter, venga el pago de
  donde venga (formulario, wizard de la factura, pago múltiple).

No muestra diferencial: publicar un pago solo no cruza nada.
"""
from odoo import _, api, fields, models
from odoo.tools import format_date

CONFIRM_KEY = 'l10n_ve_confirm_lock_date'
CONFIRMED_KEY = 'l10n_ve_lock_date_confirmed'


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    l10n_ve_posting_date = fields.Date(
        string="Posting date",
        compute='_compute_l10n_ve_posting_date',
        help="Date on which the payment will be posted. It differs from the payment date when "
             "that date falls in a locked period.",
    )
    l10n_ve_date_message = fields.Char(compute='_compute_l10n_ve_posting_date')

    @api.depends('date', 'journal_id', 'company_id', 'amount', 'currency_id', 'state')
    def _compute_l10n_ve_posting_date(self):
        for payment in self:
            posting_date, lock_dates = payment.date, []
            if payment.state == 'draft':
                posting_date, lock_dates = payment._l10n_ve_locked_posting(
                    payment.date, payment.journal_id, payment.company_id)
            payment.l10n_ve_posting_date = posting_date
            payment.l10n_ve_date_message = payment._l10n_ve_lock_message(
                payment.date, posting_date, lock_dates, payment.amount, payment.currency_id, payment.company_id)

    def action_post(self):
        if self.env.context.get(CONFIRM_KEY) and not self.env.context.get(CONFIRMED_KEY):
            shifted = self.filtered(lambda p: p.state == 'draft' and p.l10n_ve_date_message)
            if shifted:
                return {
                    'type': 'ir.actions.act_window',
                    'name': _("Locked period"),
                    'res_model': 'l10n_ve.payment.lock.confirm',
                    'view_mode': 'form',
                    'views': [(False, 'form')],
                    'target': 'new',
                    'context': {
                        'default_payment_ids': [fields.Command.set(self.ids)],
                        'default_message': '\n'.join(shifted.mapped('l10n_ve_date_message')),
                    },
                }
        dates = {payment.id: payment.date for payment in self}
        result = super().action_post()
        for payment in self:
            posted = payment.move_id.date
            if payment.move_id and dates.get(payment.id) and posted and posted != dates[payment.id]:
                payment.message_post(body=_(
                    "The payment date was %(date)s but the period was locked: it was posted on %(posting)s.",
                    date=format_date(self.env, dates[payment.id]),
                    posting=format_date(self.env, posted),
                ))
        return result


class PaymentLockConfirm(models.TransientModel):
    _name = 'l10n_ve.payment.lock.confirm'
    _description = "Confirm a payment in a locked period"

    payment_ids = fields.Many2many('account.payment', readonly=True)
    message = fields.Text(readonly=True)

    def action_confirm(self):
        self.ensure_one()
        return self.payment_ids.with_context(**{CONFIRMED_KEY: True}).action_post()
