"""Aviso antes de crear un pago desde la factura (TA-88008).

Dos cosas que Odoo hace sin avisar al publicar el pago:

* **cambia la fecha** si cae en un período bloqueado (`account.move._post`:
  `_get_violated_lock_dates` / `_get_accounting_date`). El wizard la muestra en
  vivo (`l10n_ve_posting_date`), con los permisos del usuario: una excepción de
  bloqueo suya cuenta, igual que al publicar.
* **crea un diferencial cambiario** al conciliar el pago con la factura.

Al pulsar «Crear pago» (el botón pasa `l10n_ve_payment_review` en el contexto)
el pago se crea DE VERDAD dentro de un savepoint. Si no hubo diferencial ni
cambio de fecha, se conserva tal cual: el caso normal cuesta lo mismo que antes.
Si lo hubo, se deshace todo y el wizard se vuelve a abrir con el monto exacto,
el diario y las fechas, y pide confirmarlo. Al pulsar «Confirmar pago» (pasa además
`l10n_ve_payment_confirm`) se crea otra vez y
solo se conserva si el resultado es idéntico al mostrado; si cambió (otra tasa,
otro usuario concilió algo) se vuelve a mostrar, sin guardar nada.

Las llamadas sin ese contexto (código, pruebas, importaciones) no cambian.
"""
from odoo import _, api, fields, models

REVIEW_CONTEXT_KEY = 'l10n_ve_payment_review'
# Set by the "Confirm Payment" button: the user accepts the review on screen.
CONFIRM_CONTEXT_KEY = 'l10n_ve_payment_confirm'


class AccountPaymentRegister(models.TransientModel):
    _inherit = 'account.payment.register'

    # --- Fecha de publicación (en vivo) --------------------------------------------------------
    l10n_ve_posting_date = fields.Date(
        string="Posting date",
        compute='_compute_l10n_ve_posting_date',
        help="Date on which the payment will be posted. It differs from the payment date when "
             "that date falls in a locked period.",
    )
    l10n_ve_date_message = fields.Char(compute='_compute_l10n_ve_posting_date')

    # --- Resultado de la revisión (se guarda al pulsar el botón) --------------------------------
    l10n_ve_review_needed = fields.Boolean(readonly=True)
    l10n_ve_review_key = fields.Char(readonly=True)
    l10n_ve_review_changed = fields.Boolean(readonly=True)
    l10n_ve_review_posted_date = fields.Date(string="Payment posted on", readonly=True)
    l10n_ve_review_amount = fields.Monetary(
        string="Posted amount", currency_field='company_currency_id', readonly=True,
        help="Amount of the payment in the company currency, as it is posted.")
    l10n_ve_exchange_native = fields.Monetary(
        string="Exchange difference (company currency)", currency_field='company_currency_id', readonly=True)
    l10n_ve_exchange_foreign = fields.Monetary(
        string="Exchange difference (alternate currency)", currency_field='foreign_currency_id', readonly=True)
    l10n_ve_exchange_date = fields.Date(string="Exchange difference date", readonly=True)
    l10n_ve_exchange_journal_id = fields.Many2one(
        'account.journal', string="Exchange difference journal", readonly=True)
    l10n_ve_exchange_document = fields.Char(string="Exchange difference document", readonly=True)
    l10n_ve_exchange_message = fields.Char(readonly=True)
    l10n_ve_review_date_message = fields.Text(string="Moved posting dates", readonly=True)

    @api.depends('payment_date', 'journal_id', 'company_id', 'amount', 'currency_id')
    def _compute_l10n_ve_posting_date(self):
        for wizard in self:
            posting_date, lock_dates = wizard._l10n_ve_locked_posting(
                wizard.payment_date, wizard.journal_id, wizard.company_id)
            wizard.l10n_ve_posting_date = posting_date
            wizard.l10n_ve_date_message = wizard._l10n_ve_lock_message(
                wizard.payment_date, posting_date, lock_dates, wizard.amount, wizard.currency_id, wizard.company_id,
                # Los Bs exactos salen en la revisión, del pago real: un pago no indexado
                # paga los Bs de emisión, no los de la tasa del día.
                show_company_amount=False)

    # --- Creación con revisión -----------------------------------------------------------------
    def action_create_payments(self):
        if not self.env.context.get(REVIEW_CONTEXT_KEY) or len(self) != 1:
            return super().action_create_payments()
        wizard = self.with_context(**{REVIEW_CONTEXT_KEY: False})
        Move = self.env['account.move']
        company = self.company_id
        invoices = self.line_ids.move_id
        payment_date = self.payment_date
        confirmed_key = self.env.context.get(CONFIRM_CONTEXT_KEY) and self.l10n_ve_review_key
        snapshot = Move._l10n_ve_exchange_snapshot()

        def run():
            return super(AccountPaymentRegister, wizard).action_create_payments()

        def review(_action, shifts):
            payments = self.env['account.payment'].search([('move_id', '>', snapshot[0])])
            documents = invoices | payments.move_id
            if 'advanced_move_ids' in payments._fields:
                documents |= payments.advanced_move_ids
            rows = Move._l10n_ve_exchange_rows_since(snapshot, documents)
            summary = Move._l10n_ve_exchange_preview_summary({'rows': rows, 'error': False}, company)
            posted = sorted(set(payments.move_id.mapped('date')))
            liquidity = self.env['account.move.line']
            for payment in payments.filtered('move_id'):
                liquidity |= payment._seek_for_lines()[0]
            posted_date = posted[-1] if posted else payment_date
            has_exchange = not company.currency_id.is_zero(summary['native']) or bool(
                company.foreign_currency_id and not company.foreign_currency_id.is_zero(summary['foreign']))
            date_shifted = any(date != payment_date for date in posted)
            info = dict(summary, posted_date=posted_date, has_exchange=has_exchange,
                        amount=company.currency_id.round(abs(sum(liquidity.mapped('balance')))))
            # El pago ya nace con la fecha movida (el wizard la ajusta antes de publicar): se anota aquí.
            for move in payments.move_id.filtered(lambda m: m.date != payment_date):
                lock_dates = company._get_violated_lock_dates(payment_date, False, move.journal_id)
                shifts = [{
                    'journal_id': move.journal_id.id, 'date': payment_date, 'posted': move.date,
                    'lock_dates': self.env['res.company']._format_lock_dates(lock_dates) if lock_dates else False,
                }] + [s for s in shifts if (s['journal_id'], s['posted']) != (move.journal_id.id, move.date)]
            info['shifts'] = shifts
            info['key'] = '%s|%s|%s|%s|%s|%s' % (
                info['amount'], summary['native'], summary['foreign'], summary['date'], ','.join(map(str, posted)),
                Move._l10n_ve_date_shift_key(shifts))
            needed = has_exchange or date_shifted or bool(shifts)
            return (not needed or info['key'] == confirmed_key), info

        kept, action, info = Move._l10n_ve_exchange_attempt(run, review, documents=invoices)
        if kept:
            return action
        self.write(self._l10n_ve_review_values(info))
        return self._l10n_ve_reopen_action()

    def _l10n_ve_review_values(self, info):
        """Lo que se muestra al volver a abrir el wizard."""
        company = self.company_id
        return {
            'l10n_ve_review_needed': True,
            'l10n_ve_review_changed': bool(self.l10n_ve_review_key) and self.l10n_ve_review_key != info['key'],
            'l10n_ve_review_key': info['key'],
            'l10n_ve_review_posted_date': info['posted_date'],
            'l10n_ve_review_amount': info['amount'],
            'l10n_ve_review_date_message': self.env['account.move']._l10n_ve_date_shift_text(info['shifts']) or False,
            'l10n_ve_exchange_native': info['native'] if info['has_exchange'] else 0.0,
            'l10n_ve_exchange_foreign': info['foreign'] if info['has_exchange'] else 0.0,
            'l10n_ve_exchange_date': info['date'] if info['has_exchange'] else False,
            'l10n_ve_exchange_journal_id': info['journal_id'] if info['has_exchange'] else False,
            'l10n_ve_exchange_document': (
                (_("Debit/credit note") if info['has_note'] else _("Journal entry"))
                if info['has_exchange'] else False
            ),
            'l10n_ve_exchange_message': self.env['account.move']._l10n_ve_exchange_review_message(
                _("This payment will record an exchange difference: %s."), info, company,
            ) if info['has_exchange'] else False,
        }

    def _l10n_ve_reopen_action(self):
        return {
            'type': 'ir.actions.act_window',
            'name': _("Pay"),
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            'context': {k: v for k, v in self.env.context.items() if k != CONFIRM_CONTEXT_KEY},
        }
