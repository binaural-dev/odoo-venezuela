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

En facturas de proveedor con la nota elegida se puede cargar, opcional, el
número de control del documento del proveedor: se asigna a la nota que cree el
pago. Si no se carga, queda pendiente en la factura y en la nota.
"""
from odoo import api, fields, models

EXCHANGE_MODES = [
    ('note', 'Debit/credit note'),
    ('entry', 'Journal entry'),
]
MODE_CONTEXT_KEY = 'l10n_ve_exchange_mode'
CORRELATIVE_CONTEXT_KEY = 'l10n_ve_exchange_note_correlative'
CORRELATIVE_HELP = ("Optional. Control number of the vendor's Debit/Credit Note. If you do not have it yet, "
                    "assign it later from the bill or from the note.")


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


def _correlative_allowed(moves):
    """El número de control se carga al pagar solo con una factura de proveedor: con varias no se
    sabe a qué nota va."""
    invoices = moves.filtered(lambda m: m._l10n_ve_exchange_is_source_document())
    return len(invoices) == 1 and invoices._l10n_ve_exchange_side() == 'vendor'


def _apply_with_correlative(invoices, correlative, func):
    """Corre `func` (crear el pago o aplicar el crédito) y asigna `correlative` a la nota de
    proveedor que haya creado."""
    Move = invoices.env['account.move']
    after_move_id = Move._l10n_ve_exchange_snapshot()[0] if correlative else 0
    result = func()
    if correlative:
        Move._l10n_ve_exchange_assign_new_note_correlative(invoices, correlative, after_move_id)
    return result


class ExchangeModeMixin(models.AbstractModel):
    """What decides «Record exchange difference as», the same in every window that shows it: the
    payment register, the review of the invoice's cross and «Conciliar» from Journal Items. Each
    window only says which documents it pays or crosses (`_l10n_ve_exchange_documents`)."""
    _name = 'l10n_ve.exchange.mode.mixin'
    _description = "Record the exchange difference as a note or as a journal entry"

    def _l10n_ve_exchange_documents(self):
        return self.env['account.move']

    def _l10n_ve_exchange_partners(self):
        """The contacts whose settings allow the note: those of the original invoices and bills."""
        return self._l10n_ve_exchange_documents().filtered(
            lambda m: m._l10n_ve_exchange_is_source_document()).partner_id

    def _l10n_ve_exchange_default_mode(self):
        self.ensure_one()
        return _default_mode(
            self.company_id, _exchange_side(self._l10n_ve_exchange_documents()), self._l10n_ve_exchange_partners())

    def _l10n_ve_exchange_note_is_available(self):
        self.ensure_one()
        side = _exchange_side(self._l10n_ve_exchange_documents())
        return bool(side) and self.company_id._l10n_ve_exchange_note_available(side, self._l10n_ve_exchange_partners())

    def _l10n_ve_exchange_correlative_is_allowed(self):
        self.ensure_one()
        return _correlative_allowed(self._l10n_ve_exchange_documents())

    @api.model
    def _l10n_ve_exchange_correlative_value(self, mode, allowed, correlative):
        """The control number to assign: only with the note and a single vendor bill."""
        return (correlative or '').strip() if mode == 'note' and allowed else ''

    def _l10n_ve_exchange_apply(self, correlative, func):
        return _apply_with_correlative(self._l10n_ve_exchange_documents(), correlative, func)


class ExchangeModeChoiceMixin(models.AbstractModel):
    """The choice itself, for the windows that show the rehearsed cross before saving it (the review
    of the invoice's cross and «Conciliar» from Journal Items). Each one says on which of its fields the
    documents depend (`_l10n_ve_exchange_mode_depends` and `_l10n_ve_exchange_documents_depends`)."""
    _name = 'l10n_ve.exchange.mode.choice.mixin'
    _inherit = 'l10n_ve.exchange.mode.mixin'
    _description = "Choice of how the exchange difference is recorded"
    # The mixin has no fields of its own to depend on: each window sets them.
    _l10n_ve_exchange_mode_depends = ()
    _l10n_ve_exchange_documents_depends = ()

    exchange_mode = fields.Selection(
        EXCHANGE_MODES,
        string="Record exchange difference as",
        compute='_compute_exchange_mode', store=True, readonly=False,
        help="How the exchange difference is recorded: a Debit/Credit Note, or Odoo's automatic exchange "
             "difference entry. The default comes from the company settings.",
    )
    exchange_note_available = fields.Boolean(compute='_compute_exchange_note_available')
    exchange_correlative_allowed = fields.Boolean(compute='_compute_exchange_correlative_allowed')
    exchange_note_correlative = fields.Char(string="Note control number", help=CORRELATIVE_HELP)

    @api.depends(lambda self: self._l10n_ve_exchange_mode_depends)
    def _compute_exchange_mode(self):
        # Shown again after a change of option: it keeps the option that was chosen.
        mode = self.env.context.get(MODE_CONTEXT_KEY)
        for wizard in self:
            wizard.exchange_mode = mode or wizard._l10n_ve_exchange_default_mode()

    @api.depends(lambda self: self._l10n_ve_exchange_documents_depends)
    def _compute_exchange_note_available(self):
        for wizard in self:
            wizard.exchange_note_available = wizard._l10n_ve_exchange_note_is_available()

    @api.depends(lambda self: self._l10n_ve_exchange_documents_depends)
    def _compute_exchange_correlative_allowed(self):
        for wizard in self:
            wizard.exchange_correlative_allowed = wizard._l10n_ve_exchange_correlative_is_allowed()

    def _l10n_ve_exchange_correlative(self):
        self.ensure_one()
        return self._l10n_ve_exchange_correlative_value(
            self.exchange_mode, self.exchange_correlative_allowed, self.exchange_note_correlative)


class AccountPaymentRegister(models.TransientModel):
    _name = 'account.payment.register'
    _inherit = ['account.payment.register', 'l10n_ve.exchange.mode.mixin']

    l10n_ve_exchange_mode = fields.Selection(
        EXCHANGE_MODES,
        string="Record exchange difference as",
        compute='_compute_l10n_ve_exchange_mode', store=True, readonly=False,
        help="How the exchange difference of this payment is recorded: a Debit/Credit Note, or Odoo's "
             "automatic exchange difference entry. The default comes from the company settings.",
    )
    l10n_ve_exchange_note_available = fields.Boolean(compute='_compute_l10n_ve_exchange_note_available')
    l10n_ve_exchange_mode_shown = fields.Selection(EXCHANGE_MODES, readonly=True)
    l10n_ve_exchange_correlative_allowed = fields.Boolean(compute='_compute_l10n_ve_exchange_correlative_allowed')
    l10n_ve_exchange_note_correlative = fields.Char(string="Note control number", help=CORRELATIVE_HELP)

    def _l10n_ve_exchange_documents(self):
        return self.line_ids.move_id

    def _l10n_ve_exchange_partners(self):
        # The register has always used the contacts of every document it pays.
        return self._l10n_ve_exchange_documents().partner_id

    @api.depends('line_ids')
    def _compute_l10n_ve_exchange_correlative_allowed(self):
        for wizard in self:
            wizard.l10n_ve_exchange_correlative_allowed = wizard._l10n_ve_exchange_correlative_is_allowed()

    def _l10n_ve_exchange_note_correlative_to_assign(self):
        return self._l10n_ve_exchange_correlative_value(
            self.l10n_ve_exchange_mode, self.l10n_ve_exchange_correlative_allowed,
            self.l10n_ve_exchange_note_correlative)

    @api.depends('line_ids', 'company_id')
    def _compute_l10n_ve_exchange_note_available(self):
        for wizard in self:
            wizard.l10n_ve_exchange_note_available = wizard._l10n_ve_exchange_note_is_available()

    @api.depends('line_ids', 'company_id')
    def _compute_l10n_ve_exchange_mode(self):
        for wizard in self:
            wizard.l10n_ve_exchange_mode = wizard._l10n_ve_exchange_default_mode()

    def action_create_payments(self):
        if len(self) != 1 or not self.l10n_ve_exchange_mode:
            return super().action_create_payments()
        if self.l10n_ve_review_needed and self.l10n_ve_exchange_mode != self.l10n_ve_exchange_mode_shown:
            # Otra opción que la mostrada: se ensaya otra vez y se muestra.
            self.write({'l10n_ve_review_key': False, 'l10n_ve_review_acknowledged': False})
        wizard = self.with_context(**{MODE_CONTEXT_KEY: self.l10n_ve_exchange_mode})
        return self._l10n_ve_exchange_apply(
            self._l10n_ve_exchange_note_correlative_to_assign(),
            lambda: super(AccountPaymentRegister, wizard).action_create_payments())

    def _l10n_ve_review_values(self, info):
        values = super()._l10n_ve_review_values(info)
        values['l10n_ve_exchange_mode_shown'] = self.l10n_ve_exchange_mode
        return values


class ExchangeReviewWizard(models.TransientModel):
    _name = 'l10n_ve.exchange.review.wizard'
    _inherit = ['l10n_ve.exchange.review.wizard', 'l10n_ve.exchange.mode.choice.mixin']
    _l10n_ve_exchange_mode_depends = ('move_id', 'line_id', 'move_line_ids', 'company_id')
    _l10n_ve_exchange_documents_depends = _l10n_ve_exchange_mode_depends

    exchange_mode_shown = fields.Selection(EXCHANGE_MODES, readonly=True)

    def _l10n_ve_exchange_documents(self):
        return self.move_id | self.line_id.move_id | self.move_line_ids.move_id

    @api.model_create_multi
    def create(self, vals_list):
        correlative = self.env.context.get(CORRELATIVE_CONTEXT_KEY)
        if correlative:
            for vals in vals_list:
                # Al volver a mostrarse (cambió la opción) se conserva lo que se cargó.
                vals.setdefault('exchange_note_correlative', correlative)
        wizards = super().create(vals_list)
        for wizard in wizards:
            wizard.exchange_mode_shown = wizard.exchange_mode
        return wizards

    def action_apply(self):
        self.ensure_one()
        if self.exchange_mode != self.exchange_mode_shown:
            # Otra opción que la mostrada: se ensaya otra vez y se muestra, sin guardar nada.
            self.write({'key': False, 'acknowledged': True})
        correlative = self._l10n_ve_exchange_correlative()
        wizard = self.with_context(**{MODE_CONTEXT_KEY: self.exchange_mode, CORRELATIVE_CONTEXT_KEY: correlative})
        return self._l10n_ve_exchange_apply(
            correlative, lambda: super(ExchangeReviewWizard, wizard).action_apply())


class L10nVeReconcileWizard(models.TransientModel):
    """«Conciliar» desde Apuntes contables: cada crédito registra su propio diferencial, así que cada fila
    elige nota o asiento (`L10nVeReconcileWizardPlan`) donde la compañía y el contacto lo permiten."""
    _inherit = 'l10n_ve.reconcile.wizard'

    exchange_choice_shown = fields.Boolean(compute='_compute_exchange_choice_shown')
    exchange_correlative_shown = fields.Boolean(compute='_compute_exchange_choice_shown')
    # «Recorded as» is only needed for a row without the choice: with the choice on every row it stays empty.
    exchange_document_shown = fields.Boolean(compute='_compute_exchange_choice_shown')

    @api.depends('plan_ids.exchange_native', 'plan_ids.exchange_note_available', 'plan_ids.exchange_mode',
                 'plan_ids.exchange_correlative_allowed', 'plan_ids.exchange_document')
    def _compute_exchange_choice_shown(self):
        for wizard in self:
            rows = wizard.plan_ids.filtered(lambda plan: plan.exchange_native and plan.exchange_note_available)
            wizard.exchange_choice_shown = bool(rows)
            wizard.exchange_document_shown = any(plan.exchange_document for plan in wizard.plan_ids - rows)
            wizard.exchange_correlative_shown = any(
                plan.exchange_mode == 'note' and plan.exchange_correlative_allowed for plan in rows)

    def _l10n_ve_review_choices_key(self):
        return '%s%s' % (super()._l10n_ve_review_choices_key(), ','.join(
            '%s:%s' % (plan.id, plan.exchange_mode or '') for plan in self._l10n_ve_plan_to_apply()))

    def _l10n_ve_plan_context(self, plan):
        context = super()._l10n_ve_plan_context(plan)
        if plan.exchange_mode:
            context[MODE_CONTEXT_KEY] = plan.exchange_mode
        return context

    def _l10n_ve_apply_credit(self, plan, apply):
        return plan._l10n_ve_exchange_apply(
            plan._l10n_ve_exchange_correlative(), lambda: super(L10nVeReconcileWizard, self)._l10n_ve_apply_credit(
                plan, apply))


class L10nVeReconcileWizardPlan(models.TransientModel):
    """«Registrar diferencial como» de un crédito, igual que en la revisión del cruce de la factura: el
    ajuste de la compañía para el lado de su factura y el contacto de esa factura. Donde no se puede elegir,
    queda lo establecido."""
    _name = 'l10n_ve.reconcile.wizard.plan'
    _inherit = ['l10n_ve.reconcile.wizard.plan', 'l10n_ve.exchange.mode.choice.mixin']
    _l10n_ve_exchange_mode_depends = ('document_id', 'line_id')
    _l10n_ve_exchange_documents_depends = _l10n_ve_exchange_mode_depends

    company_id = fields.Many2one(related='wizard_id.company_id')

    def _l10n_ve_exchange_documents(self):
        return self.document_id | self.line_id.move_id
