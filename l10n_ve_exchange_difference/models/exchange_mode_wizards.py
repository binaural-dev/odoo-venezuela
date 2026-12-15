"""Elegir al pagar cómo se registra el diferencial cambiario (TA-89944).

El ensayo real del #1740 (TA-88008, `l10n_ve_accountant`) ya detecta, antes de
guardar, si un pago o un cruce deja diferencia en cambio, y reabre el asistente
con el monto. Ahí se muestra «Registrar diferencial como»: nota de débito/crédito
o asiento contable. El valor por defecto es el ajuste de la compañía para
clientes o proveedores; la elección viaja en el contexto
(`l10n_ve_exchange_mode`) hasta `account.move._l10n_ve_exchange_wants_note`.

Si el usuario cambia la opción, al confirmar se vuelve a ensayar con la nueva y
se muestra otra vez, sin guardar nada: lo que se confirma es siempre lo que se
vio.
"""
from odoo import api, fields, models

EXCHANGE_MODES = [
    ('note', 'Debit/credit note'),
    ('entry', 'Journal entry'),
]
MODE_CONTEXT_KEY = 'l10n_ve_exchange_mode'


def _exchange_side(moves):
    """`customer` o `vendor` si todos los documentos son del mismo lado."""
    sides = {move._l10n_ve_exchange_side() for move in moves if move._l10n_ve_exchange_is_source_document()}
    return sides.pop() if len(sides) == 1 else False


def _default_mode(company, side, partners):
    """El ajuste de la compañía para el lado de los documentos. Si es la nota y
    ningún contacto la permite, el asiento. Con la nota por defecto y la
    configuración incompleta se deja la nota: el pago falla con el error claro
    de `_create_exchange_difference_note`, como antes, en vez de cambiar a
    asiento sin avisar."""
    if not company or not side:
        return 'entry'
    mode = company._l10n_ve_exchange_default_mode(side)
    if mode == 'note' and not company._l10n_ve_exchange_note_allowed_for_any(partners):
        return 'entry'
    return mode


class AccountPaymentRegister(models.TransientModel):
    _inherit = 'account.payment.register'

    l10n_ve_exchange_mode = fields.Selection(
        EXCHANGE_MODES,
        string="Record exchange difference as",
        compute='_compute_l10n_ve_exchange_mode', store=True, readonly=False,
        help="How the exchange difference of this payment is recorded: a Debit/Credit Note, or Odoo's "
             "automatic exchange difference entry. The default comes from the company settings.",
    )
    l10n_ve_exchange_note_available = fields.Boolean(compute='_compute_l10n_ve_exchange_note_available')
    l10n_ve_exchange_mode_shown = fields.Selection(EXCHANGE_MODES, readonly=True)

    def _l10n_ve_exchange_documents(self):
        return self.line_ids.move_id

    @api.depends('line_ids', 'company_id')
    def _compute_l10n_ve_exchange_note_available(self):
        for wizard in self:
            moves = wizard._l10n_ve_exchange_documents()
            side = _exchange_side(moves)
            wizard.l10n_ve_exchange_note_available = bool(side) and wizard.company_id._l10n_ve_exchange_note_available(
                side, moves.partner_id)

    @api.depends('line_ids', 'company_id')
    def _compute_l10n_ve_exchange_mode(self):
        for wizard in self:
            moves = wizard._l10n_ve_exchange_documents()
            wizard.l10n_ve_exchange_mode = _default_mode(wizard.company_id, _exchange_side(moves), moves.partner_id)

    def action_create_payments(self):
        if len(self) != 1 or not self.l10n_ve_exchange_mode:
            return super().action_create_payments()
        if self.l10n_ve_review_needed and self.l10n_ve_exchange_mode != self.l10n_ve_exchange_mode_shown:
            # Otra opción que la mostrada: se ensaya otra vez y se muestra.
            self.write({'l10n_ve_review_key': False, 'l10n_ve_review_acknowledged': False})
        return super(AccountPaymentRegister, self.with_context(
            **{MODE_CONTEXT_KEY: self.l10n_ve_exchange_mode})).action_create_payments()

    def _l10n_ve_review_values(self, info):
        values = super()._l10n_ve_review_values(info)
        values['l10n_ve_exchange_mode_shown'] = self.l10n_ve_exchange_mode
        return values


class ExchangeReviewWizard(models.TransientModel):
    _inherit = 'l10n_ve.exchange.review.wizard'

    exchange_mode = fields.Selection(
        EXCHANGE_MODES,
        string="Record exchange difference as",
        compute='_compute_exchange_mode', store=True, readonly=False,
        help="How the exchange difference is recorded: a Debit/Credit Note, or Odoo's automatic exchange "
             "difference entry. The default comes from the company settings.",
    )
    exchange_note_available = fields.Boolean(compute='_compute_exchange_note_available')
    exchange_mode_shown = fields.Selection(EXCHANGE_MODES, readonly=True)

    def _l10n_ve_exchange_documents(self):
        return self.move_id | self.line_id.move_id | self.move_line_ids.move_id

    @api.depends('move_id', 'line_id', 'move_line_ids', 'company_id')
    def _compute_exchange_note_available(self):
        for wizard in self:
            moves = wizard._l10n_ve_exchange_documents()
            side = _exchange_side(moves)
            invoices = moves.filtered(lambda m: m._l10n_ve_exchange_is_source_document())
            wizard.exchange_note_available = bool(side) and wizard.company_id._l10n_ve_exchange_note_available(
                side, invoices.partner_id)

    @api.depends('move_id', 'line_id', 'move_line_ids', 'company_id')
    def _compute_exchange_mode(self):
        for wizard in self:
            moves = wizard._l10n_ve_exchange_documents()
            invoices = moves.filtered(lambda m: m._l10n_ve_exchange_is_source_document())
            wizard.exchange_mode = _default_mode(wizard.company_id, _exchange_side(moves), invoices.partner_id)

    @api.model_create_multi
    def create(self, vals_list):
        mode = self.env.context.get(MODE_CONTEXT_KEY)
        if mode:
            for vals in vals_list:
                vals.setdefault('exchange_mode', mode)
        wizards = super().create(vals_list)
        for wizard in wizards:
            wizard.exchange_mode_shown = wizard.exchange_mode
        return wizards

    def action_apply(self):
        self.ensure_one()
        if self.exchange_mode != self.exchange_mode_shown:
            # Otra opción que la mostrada: se ensaya otra vez y se muestra, sin guardar nada.
            self.write({'key': False, 'acknowledged': True})
        return super(ExchangeReviewWizard, self.with_context(
            **{MODE_CONTEXT_KEY: self.exchange_mode})).action_apply()
