"""Conciliar desde Contabilidad > Apuntes contables con las reglas de la factura.

El botón «Conciliar» de la lista de apuntes llama al asistente nativo de
`account_accountant`, que cruza las líneas directo (`_reconcile_plan`): no pasa
por `account.move.js_assign_outstanding_line`, así que no aplica lo que los
módulos agregan ahí (tasa del widget, cruce de anticipos, nota de débito de
IGTF, nota de diferencial) y acepta cruces que la factura nunca ofrece (otro
contacto, una cuenta de anticipos cargada a mano...).

Cuando la selección incluye la línea por cobrar o por pagar de una factura,
se abre este asistente:

* Los créditos son los que la factura ofrece en su widget, con sus filtros
  (`account.move._l10n_ve_reconcile_candidates`). Los módulos agregan los suyos
  por herencia (los anticipos los agrega `l10n_ve_igtf`).
* Cada crédito se aplica con `js_assign_outstanding_line` de la factura, lo
  mismo que hace «Agregar»: todo lo que cada módulo hace ahí pasa igual.
* Lo que no se puede cruzar queda fuera con su motivo
  (`account.move.line._l10n_ve_reconcile_reject_reason`, extensible).
* «Verificar» ensaya el cruce real con `_l10n_ve_exchange_attempt` (TA-88008)
  y lo muestra en una ventana encima del plan; cerrarla vuelve al plan. Solo
  se ensaya ahí y al «Conciliar», que guarda solo si sale igual a lo mostrado.

Sin ninguna factura en la selección se usa el asistente nativo.
"""
from functools import partial

from odoo import _, api, fields, models
from odoo.tools.misc import clean_context
from odoo.exceptions import UserError

from ..models.exchange_preview import DATE_SHIFTS_ATTR

RECEIVABLE_PAYABLE = ('asset_receivable', 'liability_payable')
# Context key set while this wizard applies its credits. Lets other code know the credit comes
# from Journal Items and keeps a test reroute of `js_assign_outstanding_line` from looping.
FROM_JOURNAL_ITEMS = 'l10n_ve_reconcile_from_journal_items'


class AccountMove(models.Model):
    _inherit = 'account.move'

    def _l10n_ve_reconcile_is_document(self):
        """Documento que recibe créditos: factura, nota o recibo publicado que aún adeuda."""
        self.ensure_one()
        return (
            self.state == 'posted'
            and self.is_invoice(include_receipts=True)
            and self.payment_state in ('not_paid', 'partial')
        )

    def _l10n_ve_reconcile_candidates(self):
        """Créditos que ofrece la factura, en orden: [(línea, monto en la moneda del documento)].

        Se leen del mismo widget que muestra la factura, así se aplican sus filtros (contacto,
        cuenta, publicado, sin conciliar, del lado contrario) y los que agregue cada módulo."""
        self.ensure_one()
        # The widget does not depend on other entries' lines: a payment posted after it was read
        # would be missing from the cache. The invoice form always reads it fresh.
        self.invalidate_recordset(['invoice_outstanding_credits_debits_widget'])
        widget = self.invoice_outstanding_credits_debits_widget or {}
        return [
            (self.env['account.move.line'].browse(entry['id']), entry['amount'])
            for entry in widget.get('content', [])
        ]

    def _l10n_ve_reconcile_pay_term_lines(self):
        self.ensure_one()
        return self.line_ids.filtered(
            lambda line: line.account_id.account_type in RECEIVABLE_PAYABLE and not line.reconciled
        )


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    def action_reconcile(self):
        """«Conciliar» de la lista de apuntes: con una factura en la selección, el asistente
        con las reglas de la factura; si no, el nativo."""
        documents = self.move_id.filtered(lambda move: move._l10n_ve_reconcile_is_document())
        if not (self.filtered(lambda line: line.move_id in documents and line.account_type in RECEIVABLE_PAYABLE)):
            return super().action_reconcile()
        return self.env['l10n_ve.reconcile.wizard']._l10n_ve_open(self)

    def _l10n_ve_reconcile_reject_reason(self, documents):
        """Por qué este apunte no se puede cruzar con `documents` (facturas elegidas), o False.

        Solo se llama para apuntes que ninguna de esas facturas ofrece. Los módulos agregan sus
        motivos antes de llamar a `super()`."""
        self.ensure_one()
        if self.move_id in documents:
            return _("It is not a receivable or payable line of the document.")
        if self.reconciled:
            return _("Already reconciled.")
        if self.parent_state != 'posted':
            return _("The entry is not posted.")
        if self.account_id.account_type not in RECEIVABLE_PAYABLE and not self.account_id.reconcile:
            return _("The account does not allow reconciliation.")
        if not documents:
            return _("Select the invoice or bill that receives it.")
        if self.company_id.root_id not in documents.company_id.root_id:
            return _("It belongs to another company.")
        if self.partner_id.commercial_partner_id not in documents.commercial_partner_id:
            return _("Another contact: an invoice only takes credits of its own contact.")
        pay_term_accounts = documents.line_ids.filtered(
            lambda line: line.account_id.account_type in RECEIVABLE_PAYABLE).account_id
        if self.account_id not in pay_term_accounts:
            return _("Another account: %(account)s does not cross with the invoice's account.",
                     account=self.account_id.display_name)
        if self._l10n_ve_reconcile_same_side(documents):
            return self._l10n_ve_reconcile_same_side_reason()
        return _("The selected invoices do not offer it as a credit.")

    def _l10n_ve_reconcile_same_side(self, documents):
        """True if this line is on the same side as the documents' debt (a debit for a customer invoice)."""
        self.ensure_one()
        return (self.balance > 0) in {move.is_inbound() for move in documents}

    @api.model
    def _l10n_ve_reconcile_same_side_reason(self):
        return _("Same side: two debts or two credits do not cross.")


class L10nVeReconcileWizard(models.TransientModel):
    _name = 'l10n_ve.reconcile.wizard'
    _inherit = 'l10n_ve.exchange.review.mixin'
    _description = "Reconcile journal items with the invoice's rules"

    move_line_ids = fields.Many2many(
        'account.move.line', 'l10n_ve_reconcile_wizard_aml_rel', string="Selected journal items", readonly=True)
    available_document_ids = fields.Many2many(
        'account.move', 'l10n_ve_reconcile_wizard_available_rel', readonly=True)
    document_ids = fields.Many2many(
        'account.move', 'l10n_ve_reconcile_wizard_document_rel', string="Invoices and bills",
        compute='_compute_document_ids', store=True, readonly=False,
        domain="[('id', 'in', available_document_ids)]",
        help="Documents that receive the credits, as if you applied them from each one.")
    credits_selected = fields.Boolean(compute='_compute_plan', store=True)
    plan_ids = fields.One2many('l10n_ve.reconcile.wizard.plan', 'wizard_id', compute='_compute_plan', store=True,
                               readonly=False)
    rejected_ids = fields.One2many('l10n_ve.reconcile.wizard.rejected', 'wizard_id', compute='_compute_plan',
                                   store=True)
    summary_ids = fields.One2many('l10n_ve.reconcile.wizard.summary', 'wizard_id', readonly=True,
                                  string="How each invoice ends up")
    exchange_native_shown = fields.Boolean(readonly=True)
    exchange_foreign_shown = fields.Boolean(readonly=True)

    # The rehearsal of the real cross (TA-88008) is shown with the fields of `l10n_ve.exchange.review.mixin`.

    # ------------------------------------------------------------------ open

    @api.model
    def _l10n_ve_open(self, lines):
        lines = lines.filtered(lambda line: line.balance or line.amount_currency)
        documents = lines.move_id.filtered(lambda move: move._l10n_ve_reconcile_is_document() and (
            lines & move._l10n_ve_reconcile_pay_term_lines()))
        wizard = self.create({
            'company_id': (documents.company_id or lines.company_id)[:1].id,
            'move_line_ids': [fields.Command.set(lines.ids)],
            'available_document_ids': [fields.Command.set(documents.ids)],
        })
        return wizard._l10n_ve_action()

    def _l10n_ve_action(self):
        return {
            'type': 'ir.actions.act_window',
            'name': _("Reconcile"),
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            # Wide: one row per invoice and credit, plus the summary of each invoice.
            'context': dict(clean_context(self.env.context), dialog_size='extra-large'),
        }

    @api.depends('available_document_ids')
    def _compute_document_ids(self):
        """Por defecto, las facturas, notas de débito y recibos; una nota de crédito o una
        factura que otra factura elegida ofrece como crédito queda como crédito."""
        for wizard in self:
            # In an onchange the documents come as new records: the invoice's widget only reads real ones.
            documents = wizard.available_document_ids._origin.sorted(lambda m: (m.invoice_date or m.date, m.id))
            debts = documents.filtered(lambda m: m.move_type not in ('out_refund', 'in_refund'))
            chosen = self.env['account.move']
            offered = self.env['account.move.line']
            for move in debts or documents:
                if move._l10n_ve_reconcile_pay_term_lines() & offered:
                    continue
                chosen |= move
                for line, _amount in move._l10n_ve_reconcile_candidates():
                    offered |= line
            wizard.document_ids = chosen

    # ------------------------------------------------------------------ plan

    @api.depends('document_ids', 'move_line_ids')
    def _compute_plan(self):
        for wizard in self:
            documents = wizard.document_ids._origin.sorted(lambda m: (m.invoice_date or m.date, m.id))
            anchors = self.env['account.move.line'].concat(
                *[move._l10n_ve_reconcile_pay_term_lines() for move in documents])
            selected = wizard.move_line_ids._origin
            credits = selected - anchors
            wizard.credits_selected = bool(credits)
            plan = []
            planned = self.env['account.move.line']
            for move in documents:
                for line, amount in move._l10n_ve_reconcile_candidates():
                    if line.move_id == move or (credits and line not in credits):
                        continue
                    if line.company_id.root_id != move.company_id.root_id:
                        continue  # Never across independent companies, whatever a widget offers.
                    plan.append(fields.Command.create({
                        'sequence': len(plan) + 1,
                        'document_id': move.id,
                        'line_id': line.id,
                        'amount': amount,
                        'apply': bool(credits),
                    }))
                    planned |= line
            rejected = []
            for line in (credits - planned).sorted(lambda l: (l.date, l.id)):
                rejected.append(fields.Command.create({
                    'line_id': line.id,
                    'reason': line._l10n_ve_reconcile_reject_reason(documents),
                }))
            wizard.plan_ids = [fields.Command.clear()] + plan
            wizard.rejected_ids = [fields.Command.clear()] + rejected

    def _l10n_ve_plan_to_apply(self):
        return self.plan_ids.filtered('apply').sorted('sequence')

    def _l10n_ve_apply_context(self):
        """Contexto con el que se aplica cada crédito. Los módulos agregan sus elecciones
        (nota o asiento del diferencial, revalorización del anticipo)."""
        return {FROM_JOURNAL_ITEMS: True}

    def _l10n_ve_plan_context(self, plan):
        """Context for one credit only (a choice made per row, such as the amount of a Bs advance)."""
        return {}

    def _l10n_ve_apply_credit(self, plan, apply):
        """Applies one credit of the plan (`apply()`). A module wraps it with what that credit needs (the
        control number of its note)."""
        return apply()

    def _l10n_ve_review_choices_key(self):
        """What the user chose that changes the result (nota o asiento, monto del anticipo): part of
        the key of what was shown, so changing it after the preview shows the result again."""
        return ''

    def _l10n_ve_apply_plan(self):
        """Aplica cada crédito como «Agregar» en su factura. Devuelve (último resultado, montos
        aplicados por línea del plan en la moneda del documento, {lo que queda de cada crédito por línea
        del plan, cómo queda cada factura})."""
        Move = self.env['account.move']
        company = self.company_id
        result = None
        applied = {}
        exchange = {}
        credit_left = {}
        available = {}
        documents = self.document_ids._origin
        residual_before = {move.id: move.amount_residual for move in documents}
        # Without the list's `default_*` keys, as the invoice's widget does: a `default_move_type`
        # would turn an advance cross entry into a sales document.
        env_context = dict(clean_context(self.env.context), **self._l10n_ve_apply_context())
        for plan in self._l10n_ve_plan_to_apply():
            move, line = plan.document_id, plan.line_id
            # What the invoice offers for this credit at this point, after the rows before it.
            available[plan.id] = dict(move._l10n_ve_reconcile_candidates()).get(line, 0.0)
            if line.reconciled or move.payment_state not in ('not_paid', 'partial'):
                applied[plan.id] = 0.0
                credit_left[plan.id] = abs(line.amount_residual_currency)
                continue
            before = move.amount_residual
            # Each payment or advance records its own exchange difference, with its own posting date: kept per row.
            snapshot = Move._l10n_ve_exchange_snapshot()
            shifts = getattr(self.env.cr, DATE_SHIFTS_ATTR, None)
            shifts_before = len(shifts or [])
            result = self._l10n_ve_apply_credit(plan, partial(
                move.with_context(env_context, **self._l10n_ve_plan_context(plan)).js_assign_outstanding_line,
                line.id))
            exchange[plan.id] = dict(
                Move._l10n_ve_exchange_since(company, move | line.move_id, snapshot),
                shifts=Move._l10n_ve_kept_shifts(
                    shifts[shifts_before:], Move._l10n_ve_created_targets(snapshot)) if shifts else [],
            )
            applied[plan.id] = before - move.amount_residual
            credit_left[plan.id] = abs(line.amount_residual_currency)
        self._l10n_ve_recompute_states(documents)
        summary = [{
            'document_id': move.id,
            'residual_before': residual_before[move.id],
            'residual_after': move.amount_residual,
            'residual_after_company': abs(move.amount_residual_signed),
            'payment_state': move.payment_state,
        } for move in documents]
        return result, applied, {
            'credit_left': credit_left, 'available': available, 'exchange': exchange, 'summary': summary}

    # ------------------------------------------------------------------ rehearsal

    def _l10n_ve_documents(self):
        return self.document_ids | self._l10n_ve_plan_to_apply().line_id.move_id

    def _l10n_ve_run(self, acknowledged_key):
        """Ensaya el plan de verdad (`_l10n_ve_exchange_attempt`). Se conserva si no hay nada que
        avisar o si coincide con lo ya mostrado y aceptado; si no, se deshace y se guarda lo que
        hay que mostrar."""
        self.ensure_one()
        Move = self.env['account.move']
        documents = self._l10n_ve_documents()
        snapshot = Move._l10n_ve_exchange_snapshot()
        company = self.company_id

        def review(result, shifts):
            # The amounts applied per credit are part of what was shown.
            applied = result[1]
            needed, info = Move._l10n_ve_exchange_review_info(
                company, documents, snapshot, shifts,
                extra_key='|%s|%s' % (sorted(applied.items()), self._l10n_ve_review_choices_key()))
            info['applied'] = applied
            info.update(result[2])
            return acknowledged_key is not None and (not needed or info['key'] == acknowledged_key), info

        kept, result, info = Move._l10n_ve_exchange_attempt(self._l10n_ve_apply_plan, review, documents=documents)
        if kept:
            # A kept cross can come from a rehearsal that was rolled back and run again (a step that
            # takes a number): recompute the documents' residual and payment state from the database,
            # so the result does not depend on the order the pending computes ran in.
            self._l10n_ve_recompute_states(documents)
        else:
            self._l10n_ve_show(info)
        return kept, result and result[0]

    def _l10n_ve_recompute_states(self, documents):
        """Residual and payment state of `documents` read again from the database. A cross can come from
        a rehearsal that was rolled back and run again (a step that takes a number): without this the result
        could depend on the order the pending computes ran in."""
        Move = self.env['account.move']
        self.env.flush_all()
        self.env.invalidate_all()
        moves = documents.exists()
        for field in ('amount_residual', 'payment_state'):
            self.env.add_to_compute(Move._fields[field], moves)
        self.env.flush_all()

    def _l10n_ve_show(self, info):
        company = self.company_id
        credit_left = info.get('credit_left', {})
        for plan in self.plan_ids:
            plan.applied = info['applied'].get(plan.id, 0.0)
            plan.credit_left = credit_left.get(plan.id, abs(plan.line_id.amount_residual_currency))
            plan.available = info.get('available', {}).get(plan.id, plan.amount)
            exchange = info.get('exchange', {}).get(plan.id)
            recorded = exchange and (not company.currency_id.is_zero(exchange['native']) or bool(
                company.foreign_currency_id and not company.foreign_currency_id.is_zero(exchange['foreign'])))
            plan.exchange_native = exchange['native'] if recorded else 0.0
            plan.exchange_foreign = exchange['foreign'] if recorded else 0.0
            plan.exchange_document = self._l10n_ve_exchange_row_label(exchange) if recorded else False
            plan.exchange_date = exchange['date'] if recorded else False
            plan.exchange_date_warning = recorded and self.env['account.move']._l10n_ve_date_shift_short(
                exchange['shifts'])
        self.write(dict(
            exchange_native_shown=any(not company.currency_id.is_zero(plan.exchange_native) for plan in self.plan_ids),
            exchange_foreign_shown=bool(company.foreign_currency_id) and any(
                not company.foreign_currency_id.is_zero(plan.exchange_foreign) for plan in self.plan_ids),
            **self._l10n_ve_review_shown_values(
                company, info, _("Applying these credits will record an exchange difference: %s.")),
            summary_ids=[fields.Command.clear()] + [fields.Command.create(vals) for vals in info.get('summary', [])],
        ))

    def _l10n_ve_exchange_row_label(self, exchange):
        """What records the exchange difference of one credit. The note only carries the native amount: the
        alternate one goes apart in a journal entry."""
        label = self._l10n_ve_exchange_document_label(exchange)
        if exchange['has_note'] and exchange.get('alternate_date'):
            return _("%s (native) + journal entry (alternate)", label)
        return label

    # The buttons of the verification window answer with client actions (`check_action.js`): a button with
    # `close` or `special` would also close the plan below it.
    def _l10n_ve_check_action(self):
        """The verification window: opened on top of the plan (replacing a previous verification); closing it
        goes back to the plan."""
        self.ensure_one()
        return {
            'type': 'ir.actions.client',
            'tag': 'l10n_ve_reconcile_check',
            'params': {
                'res_model': self._name,
                'res_id': self.id,
                'view_id': self.env.ref('l10n_ve_accountant.view_l10n_ve_reconcile_wizard_check_form').id,
                'title': _("Reconcile: verification"),
            },
            'context': clean_context(self.env.context),
        }

    def action_verify(self):
        """«Verificar»: rehearses the cross once and shows how everything ends up, saving nothing.

        It is the only rehearsal before «Conciliar»: changing credits or options in the plan rehearses nothing."""
        self.ensure_one()
        if not self._l10n_ve_plan_to_apply():
            raise UserError(_("Select at least one credit to apply."))
        self.write({'acknowledged': False, 'changed': False})
        self._l10n_ve_run(acknowledged_key=None)
        return self._l10n_ve_check_action()

    def action_back(self):
        """«Volver»: closes only the verification window; the plan stays as it was."""
        return {'type': 'ir.actions.client', 'tag': 'l10n_ve_reconcile_back'}

    @api.model
    def _l10n_ve_done_action(self, next_action=None):
        """After reconciling: closes the verification window, then runs `next_action` (closing the plan)."""
        return {
            'type': 'ir.actions.client',
            'tag': 'l10n_ve_reconcile_done',
            'params': {'next': next_action or {'type': 'ir.actions.act_window_close'}},
        }

    def action_reconcile(self):
        self.ensure_one()
        if not self._l10n_ve_plan_to_apply():
            raise UserError(_("Select at least one credit to apply."))
        if (self.message or self.date_message) and not self.acknowledged:
            raise UserError(_(
                "Confirm that you have reviewed the exchange difference and the posting dates before reconciling."))
        shown = self.key or ''
        kept, result = self._l10n_ve_run(acknowledged_key=shown)
        if kept:
            return self._l10n_ve_done_action(result if isinstance(result, dict) and result.get('type') else None)
        # The result differs from what was shown (or nothing was shown yet): verify it again.
        self.write({'acknowledged': False, 'changed': bool(shown) and self.key != shown})
        return self._l10n_ve_check_action()


class L10nVeReconcileWizardPlan(models.TransientModel):
    _name = 'l10n_ve.reconcile.wizard.plan'
    _description = "Credit to apply to an invoice from Journal Items"
    _order = 'sequence, id'

    wizard_id = fields.Many2one('l10n_ve.reconcile.wizard', required=True, ondelete='cascade')
    sequence = fields.Integer()
    apply = fields.Boolean(string="Apply")
    document_id = fields.Many2one('account.move', string="Invoice or bill", readonly=True)
    line_id = fields.Many2one('account.move.line', string="Credit", readonly=True)
    credit_move_id = fields.Many2one(related='line_id.move_id', string="Credit document")
    date = fields.Date(related='line_id.date')
    currency_id = fields.Many2one(related='document_id.currency_id')
    amount = fields.Monetary(string="Offered", readonly=True,
                             help="What the invoice offers for this credit when the window opens, in the invoice's "
                                  "currency.")
    available = fields.Monetary(
        string="Available", readonly=True,
        help="What the invoice offers for this credit at this row, after the rows before it, in the invoice's "
             "currency: what you would see applying the credits invoice by invoice.")
    applied = fields.Monetary(string="Applied", readonly=True,
                              help="What the rehearsal applied, in the invoice's currency.")
    company_currency_id = fields.Many2one(related='document_id.company_currency_id')
    alternate_currency_id = fields.Many2one(related='document_id.company_id.foreign_currency_id')
    exchange_native = fields.Monetary(
        string="Exchange difference", currency_field='company_currency_id', readonly=True,
        help="Exchange difference that applying this credit records, in the company currency. Each payment or "
             "advance records its own, from its own rate: the total is shown below the list.")
    exchange_foreign = fields.Monetary(
        string="Exchange difference (alternate)", currency_field='alternate_currency_id', readonly=True,
        help="Exchange difference that applying this credit records, in the alternate currency.")
    exchange_native_text = fields.Char(string="Native difference", compute='_compute_exchange_texts')
    exchange_foreign_text = fields.Char(string="Alternate difference", compute='_compute_exchange_texts')
    exchange_document = fields.Char(
        string="Recorded as", readonly=True,
        help="What records the exchange difference of this credit: a debit/credit note or a journal entry.")
    exchange_date = fields.Date(string="Difference date", readonly=True,
                                help="Posting date of the document that records this exchange difference.")
    exchange_date_warning = fields.Char(
        string="Posting date notice", readonly=True,
        help="Why Odoo moves the posting date of this exchange difference: a locked period or the journal sequence. The date is in «Difference date».")
    credit_currency_id = fields.Many2one(related='line_id.currency_id')
    credit_left = fields.Monetary(
        string="Credit left", currency_field='credit_currency_id', readonly=True,
        help="What is left of this credit after this row, in the credit's currency. Above zero on its last row: "
             "the credit exceeds what the invoices take and the rest stays available.")


    @api.depends('exchange_native', 'exchange_foreign', 'company_currency_id', 'alternate_currency_id')
    def _compute_exchange_texts(self):
        Move = self.env['account.move']
        for plan in self:
            plan.exchange_native_text = Move._l10n_ve_exchange_amount_text(
                plan.exchange_native, plan.company_currency_id)
            plan.exchange_foreign_text = Move._l10n_ve_exchange_amount_text(
                plan.exchange_foreign, plan.alternate_currency_id)


class L10nVeReconcileWizardSummary(models.TransientModel):
    _name = 'l10n_ve.reconcile.wizard.summary'
    _description = "How an invoice ends up after the reconciliation from Journal Items"

    wizard_id = fields.Many2one('l10n_ve.reconcile.wizard', required=True, ondelete='cascade')
    document_id = fields.Many2one('account.move', string="Invoice or bill", readonly=True)
    currency_id = fields.Many2one(related='document_id.currency_id')
    company_currency_id = fields.Many2one(related='document_id.company_currency_id')
    amount_total = fields.Monetary(related='document_id.amount_total', string="Total")
    residual_before = fields.Monetary(string="Due before", readonly=True)
    applied = fields.Monetary(string="Applied", compute='_compute_applied')
    residual_after = fields.Monetary(string="Due after", readonly=True)
    residual_after_company = fields.Monetary(
        string="Due after (company currency)", currency_field='company_currency_id', readonly=True)
    payment_state = fields.Char(readonly=True)
    payment_state_label = fields.Char(string="Status after", compute='_compute_payment_state_label')

    @api.depends('residual_before', 'residual_after')
    def _compute_applied(self):
        for row in self:
            row.applied = row.residual_before - row.residual_after

    @api.depends('payment_state')
    def _compute_payment_state_label(self):
        labels = dict(self.env['account.move']._fields['payment_state']._description_selection(self.env))
        for row in self:
            row.payment_state_label = labels.get(row.payment_state, row.payment_state or '')


class L10nVeReconcileWizardRejected(models.TransientModel):
    _name = 'l10n_ve.reconcile.wizard.rejected'
    _description = "Journal item left out of the reconciliation"

    wizard_id = fields.Many2one('l10n_ve.reconcile.wizard', required=True, ondelete='cascade')
    line_id = fields.Many2one('account.move.line', string="Journal item", readonly=True)
    move_id = fields.Many2one(related='line_id.move_id', string="Entry")
    partner_id = fields.Many2one(related='line_id.partner_id')
    account_id = fields.Many2one(related='line_id.account_id')
    reason = fields.Char(readonly=True)
