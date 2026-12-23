import uuid
from datetime import date, datetime

from odoo import Command, api, fields, models, _
from odoo.exceptions import UserError

from odoo.addons.l10n_ve_accountant.models.exchange_preview import REHEARSAL_ATTR

EXCHANGE_NOTE_TYPES = ('out_invoice', 'out_refund', 'in_invoice', 'in_refund')
VENDOR_NOTE_TYPES = ('in_invoice', 'in_refund')


class AccountMove(models.Model):
    _inherit = 'account.move'

    l10n_ve_exchange_diff_entry = fields.Boolean(
        string='Is Exchange Difference Note/Entry',
        default=False,
        copy=False,
    )
    l10n_ve_exchange_original_id = fields.Many2one(
        'account.move',
        string='Reversed Exchange Difference Debit Note',
        copy=False,
        check_company=True,
        help="Credit Note that reverses the original exchange difference "
             "Debit Note. Only set on automatically generated reversal "
             "entries.",
    )
    l10n_ve_exchange_is_credit_note = fields.Boolean(
        string='Is Direct Exchange Difference Credit Note',
        default=False,
        copy=False,
        help="Set when this note was created directly as a Credit Note "
             "(exchange gain), as opposed to being the reversal of a Debit "
             "Note (see `l10n_ve_exchange_original_id`).",
    )
    l10n_ve_exchange_invoice_id = fields.Many2one(
        'account.move',
        string='Source Customer Invoice (Exchange Difference)',
        copy=False,
        check_company=True,
        index='btree_not_null',
        help="Original CUSTOMER invoice/note whose residual (in company "
             "currency) this exchange difference Debit/Credit Note "
             "settles.",
    )
    l10n_ve_exchange_line_id = fields.Many2one(
        'account.move.line',
        string='Source Invoice Line (Exchange Difference)',
        copy=False,
        ondelete='set null',
        index='btree_not_null',
        help="Receivable/payable line of the source invoice (its "
             "installment) whose reconciliation originated this note. Like "
             "Odoo's native exchange difference entry, one note is issued PER "
             "installment with a residual, whichever side -- invoice or "
             "payment -- holds it: breaking a partial reverses only the notes "
             "of its installment.",
    )
    l10n_ve_exchange_correlative_pending = fields.Boolean(
        string='Exchange Difference Note Pending Control Number',
        compute='_compute_l10n_ve_exchange_correlative_pending',
        help="Posted vendor exchange difference note without the vendor's control number yet.",
    )
    l10n_ve_exchange_pending_note_count = fields.Integer(
        string='Exchange Difference Notes Pending Control Number',
        compute='_compute_l10n_ve_exchange_pending_note_count',
    )
    l10n_ve_exchange_payment_id = fields.Many2one(
        'account.move',
        string='Settled Payment (Exchange Difference)',
        copy=False,
        check_company=True,
        help="Payment entry whose reconciliation against the source "
             "invoice originated this exchange difference Debit/Credit "
             "Note. Used to tell apart the note from a SPECIFIC partial "
             "payment from a note already issued for the same invoice "
             "from an EARLIER partial payment -- an invoice paid in "
             "several installments can accrue a distinct exchange "
             "difference note per installment.",
    )


    def _l10n_ve_exchange_side(self):
        """`customer` para facturas y notas de cliente, `vendor` para las de
        proveedor; `False` para cualquier otro asiento (TA-89944)."""
        self.ensure_one()
        if self.move_type in ('out_invoice', 'out_refund'):
            return 'customer'
        if self.move_type in ('in_invoice', 'in_refund'):
            return 'vendor'
        return False

    def _l10n_ve_exchange_is_source_document(self):
        """Factura o nota original de cliente o de proveedor, sobre la que se
        puede emitir una nota de diferencial: nunca una nota derivada (ND con
        `debit_origin_id`, NC con `reversed_entry_id`, ND de IGTF) ni un
        documento de este propio módulo o su reversión."""
        self.ensure_one()
        return bool(
            self._l10n_ve_exchange_side()
            and not self.debit_origin_id
            and not self.reversed_entry_id
            and not getattr(self, 'l10n_ve_igtf_note_debit_origin', False)
            and not self.l10n_ve_exchange_diff_entry
            and not self.l10n_ve_exchange_original_id
        )

    def _l10n_ve_exchange_wants_note(self):
        """Si el diferencial de este documento se registra con nota de
        débito/crédito. Lo decide el usuario al pagar (`l10n_ve_exchange_mode`
        en el contexto: `note` o `entry`); sin elección, el ajuste de la
        compañía para clientes o proveedores. La nota además exige que el
        contacto la permita cuando la compañía lo valida."""
        self.ensure_one()
        side = self._l10n_ve_exchange_side()
        if not side:
            return False
        company = self.company_id
        mode = self.env.context.get('l10n_ve_exchange_mode') or company._l10n_ve_exchange_default_mode(side)
        return mode == 'note' and company._l10n_ve_exchange_note_allowed_for_partner(self.partner_id)

    # --- Número de control de la nota de proveedor (TA-89944) -----------------------------------
    # La nota de proveedor se publica al momento, pero su número de control lo da el documento del
    # proveedor. Se carga en la revisión del pago (opcional) o después, desde la factura de origen
    # (aviso) o desde la propia nota (botón), con `l10n_ve.exchange.note.correlative.wizard`.
    @api.depends('l10n_ve_exchange_diff_entry', 'l10n_ve_exchange_invoice_id', 'move_type', 'state',
                 'correlative', 'reversal_move_ids')
    def _compute_l10n_ve_exchange_correlative_pending(self):
        for move in self:
            move.l10n_ve_exchange_correlative_pending = (
                move.l10n_ve_exchange_diff_entry
                and bool(move.l10n_ve_exchange_invoice_id)
                and move.move_type in VENDOR_NOTE_TYPES
                and move.state == 'posted'
                and not move.correlative
                and not move.reversal_move_ids
            )

    def _compute_l10n_ve_exchange_pending_note_count(self):
        pending = self.filtered('id')._l10n_ve_exchange_pending_correlative_notes()
        for move in self:
            move.l10n_ve_exchange_pending_note_count = len(
                pending.filtered(lambda note: note.l10n_ve_exchange_invoice_id == move))

    def _l10n_ve_exchange_pending_correlative_notes(self):
        """Notas de diferencial de proveedor de estas facturas que esperan su número de control."""
        if not self.ids:
            return self.browse()
        return self.search([
            ('l10n_ve_exchange_invoice_id', 'in', self.ids),
            ('l10n_ve_exchange_diff_entry', '=', True),
            ('move_type', 'in', VENDOR_NOTE_TYPES),
            ('state', '=', 'posted'),
            ('correlative', '=', False),
        ]).filtered('l10n_ve_exchange_correlative_pending')

    def _l10n_ve_exchange_set_correlative(self, correlative):
        """Asigna el número de control a esta nota de proveedor. Las validaciones de número repetido
        son las de `l10n_ve_invoice` (`_check_correlative`)."""
        self.ensure_one()
        correlative = (correlative or '').strip()
        if not correlative:
            return
        if not self.l10n_ve_exchange_correlative_pending:
            raise UserError(_("%(note)s is not a vendor exchange difference note pending its control number.",
                              note=self.display_name))
        self.correlative = correlative

    @api.model
    def _l10n_ve_exchange_assign_new_note_correlative(self, invoices, correlative, after_move_id):
        """El número de control cargado al pagar va a la nota de proveedor que creó ese pago (ids
        posteriores a `after_move_id`). Si el pago creó más de una nota (varias cuotas), no se adivina:
        quedan pendientes y se asignan desde la factura."""
        correlative = (correlative or '').strip()
        if not correlative:
            return
        notes = invoices._l10n_ve_exchange_pending_correlative_notes().filtered(
            lambda note: note.id > after_move_id)
        if len(notes) == 1:
            notes._l10n_ve_exchange_set_correlative(correlative)

    def action_l10n_ve_exchange_assign_correlative(self):
        """Desde la nota: esa nota. Desde la factura de origen: todas sus notas pendientes."""
        self.ensure_one()
        notes = self if self.l10n_ve_exchange_correlative_pending else self._l10n_ve_exchange_pending_correlative_notes()
        if not notes:
            raise UserError(_("There are no exchange difference notes pending their control number."))
        wizard = self.env['l10n_ve.exchange.note.correlative.wizard'].create({
            'line_ids': [Command.create({'note_id': note.id}) for note in notes],
        })
        return {
            'type': 'ir.actions.act_window',
            'name': _("Assign control number"),
            'res_model': wizard._name,
            'res_id': wizard.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
        }

    def _l10n_ve_allows_future_date(self):
        """Exchange difference notes are generated automatically from a
        payment and take its date, which can be a future one, so they may
        skip the date guard when the caller requests it."""
        self.ensure_one()
        return bool(
            super()._l10n_ve_allows_future_date()
            or (
                self.l10n_ve_exchange_diff_entry
                and self.l10n_ve_exchange_payment_id
                and self.is_invoice()
            )
        )

    def _check_draftable(self):
        """Exchange difference Debit/Credit Notes (and their automatic
        reversals) work like Odoo's own exchange difference entry: they
        can never be reset to draft. This guard was missing from the original
        implementation: these notes are generated by the reconciliation (not
        typed by the user), so breaking it is what reverses them."""
        if self.filtered(
            lambda m: m.l10n_ve_exchange_diff_entry and m.move_type in EXCHANGE_NOTE_TYPES
        ):
            raise UserError(_('You cannot reset to draft an exchange difference Debit/Credit Note.'))
        return super()._check_draftable()

    def _is_exchange_debit_note(self):
        """True if this document is an exchange difference Debit Note
        issued by this module -- never a native Odoo generic entry tagged
        with `l10n_ve_exchange_diff_entry`."""
        return (
            self.move_type in ('out_invoice', 'in_invoice')
            and self.l10n_ve_exchange_diff_entry
            and not self.l10n_ve_exchange_original_id
            and not self.l10n_ve_exchange_is_credit_note
        )

    def _is_exchange_credit_note(self):
        """True if this document is an exchange difference Credit Note
        (issued directly, or as the reversal of our own Debit Note)."""
        return self.move_type in ('out_refund', 'in_refund') and (
            bool(self.l10n_ve_exchange_original_id) or bool(self.l10n_ve_exchange_is_credit_note)
        )

    def _is_exchange_difference_note_document(self):
        """True para una ND/NC de diferencial cambiario (propia, o la
        reversión de una) -- nunca el asiento genérico nativo (`entry`)."""
        self.ensure_one()
        return bool(
            self.l10n_ve_exchange_diff_entry
            and self.move_type in EXCHANGE_NOTE_TYPES
        )

    def _get_all_reconciled_invoice_partials(self):
        """Muestra las ND/NC de diferencial en el widget de pagos como fila de diferencial (`is_exchange`).
        Su parcial lleva monto en divisa 0 del lado del documento, así que la fila usa
        `partial.amount` (en moneda de la compañía). El `sudo()` solo lee ese monto,
        igual que el compute del core.

        Una nota que cierra contra la línea del PAGO (pago de más valor en Bs) no es parcial de la factura, así
        que el SQL del core no la encuentra. El diferencial nativo sí se ve porque el core lo busca a través de
        `exchange_move_id`; las notas no se enlazan ahí (el módulo las revierte por su cuenta), así que se agregan
        aquí las que cierran contra una línea contraparte de la factura."""
        res = super()._get_all_reconciled_invoice_partials()
        Partial = self.env['account.partial.reconcile']
        for partial_values in res:
            counterpart = partial_values['aml'].move_id
            if not partial_values.get('partial_id') or not counterpart._is_exchange_difference_note_document():
                continue
            partial_values['is_exchange'] = True
            partial_values['currency'] = self.company_id.currency_id
            partial_values['amount'] = abs(Partial.sudo().browse(partial_values['partial_id']).amount)
        if not res:
            # El core devuelve `{}` (no una lista) si el asiento no tiene líneas por cobrar/pagar.
            return res
        res.extend(self._get_exchange_note_partials_against_counterparts(res))
        return res

    def _get_exchange_note_partials_against_counterparts(self, partial_values_list):
        """Filas de diferencial de las notas ligadas a esta factura cuyo parcial es contra una de las líneas
        contraparte ya listadas (la del pago), sin repetir las que ya salen."""
        self.ensure_one()
        listed_partial_ids = {values['partial_id'] for values in partial_values_list if values.get('partial_id')}
        counterpart_ids = [values['aml'].id for values in partial_values_list if values.get('aml')]
        if not self.id or not counterpart_ids:
            return []
        note_lines = self.env['account.move'].sudo().search([
            ('l10n_ve_exchange_invoice_id', '=', self.id),
            ('state', '=', 'posted'),
            ('reversal_move_ids', '=', False),
        ]).line_ids.filtered(lambda line: line.account_type in ('asset_receivable', 'liability_payable'))
        if not note_lines:
            return []
        partials = self.env['account.partial.reconcile'].sudo().search([
            '|',
            '&', ('debit_move_id', 'in', note_lines.ids), ('credit_move_id', 'in', counterpart_ids),
            '&', ('credit_move_id', 'in', note_lines.ids), ('debit_move_id', 'in', counterpart_ids),
        ])
        rows = []
        for partial in partials:
            if partial.id in listed_partial_ids:
                continue
            note_line = partial.debit_move_id if partial.debit_move_id in note_lines else partial.credit_move_id
            rows.append({
                'aml_id': note_line.id,
                'aml': note_line,
                'partial_id': partial.id,
                'amount': abs(partial.amount),
                'currency': self.company_id.currency_id,
                'is_exchange': True,
            })
        return rows

    def _compute_payment_state(self):
        """Corrects core's `'reversed'` verdict when our own exchange-diff
        Credit Note is the only reason the counterpart set matched core's
        reversal pattern; re-derives the verdict excluding our notes."""
        super()._compute_payment_state()
        for move in self:
            if move.payment_state != 'reversed':
                continue
            rp_lines = move.line_ids.filtered(
                lambda l: l.account_type in ('asset_receivable', 'liability_payable')
            )
            counterparts = (
                rp_lines.matched_debit_ids.debit_move_id
                | rp_lines.matched_credit_ids.credit_move_id
            ).move_id
            flagged = counterparts.filtered('l10n_ve_exchange_diff_entry')
            # `l10n_ve_exchange_diff_entry=True` SOLO tiene dos usos
            # legítimos en todo el módulo: nuestras propias ND/NC
            # (`out_invoice`/`out_refund`) y el etiquetado de
            # trazabilidad sobre el asiento GENÉRICO nativo de Odoo
            # (siempre `move_type='entry'`, ver
            # `_prepare_exchange_difference_move_vals`,
            # `account_move_line.py`). Cualquier otro `move_type` con
            # ese flag es un estado que este módulo NUNCA debería poder
            # producir -- si aparece, es porque algo (una extensión
            # futura, propia o de terceros, o un bug) está marcando un
            # documento con nuestro flag sin ser ninguna de esas dos
            # cosas. Dejarlo pasar en silencio (tratándolo simplemente
            # como "no es una nota nuestra") escondería ese problema y
            # podría romper esta misma lógica más adelante, de una forma
            # mucho más difícil de diagnosticar que un error acá mismo,
            # en el momento exacto en que se detecta la inconsistencia.
            unexpected = flagged.filtered(lambda c: c.move_type not in ('entry',) + EXCHANGE_NOTE_TYPES)
            if unexpected:
                raise UserError(_(
                    "Internal consistency error: found %(count)s move(s) "
                    "tagged with 'l10n_ve_exchange_diff_entry' whose "
                    "move_type ('%(types)s') is neither one this module "
                    "issues (customer or vendor invoices/refunds) nor the native "
                    "generic entry it tags for traceability ('entry'). "
                    "This flag must never be set on any other document "
                    "type -- aborting instead of silently miscomputing "
                    "payment_state.",
                    count=len(unexpected),
                    types=", ".join(sorted(set(unexpected.mapped('move_type')))),
                ))
            our_notes = flagged.filtered(lambda c: c.move_type in EXCHANGE_NOTE_TYPES)
            if not our_notes:
                continue
            remaining_types = set((counterparts - our_notes).mapped('move_type'))
            in_reverse = move.move_type in ('in_invoice', 'in_receipt') and remaining_types in (
                {'in_refund'}, {'in_refund', 'entry'},
            )
            out_reverse = move.move_type in ('out_invoice', 'out_receipt') and remaining_types in (
                {'out_refund'}, {'out_refund', 'entry'},
            )
            misc_reverse = (
                move.move_type in ('entry', 'out_refund', 'in_refund')
                and remaining_types == {'entry'}
            )
            if remaining_types and not (in_reverse or out_reverse or misc_reverse):
                move.payment_state = 'paid'

    @api.depends(
        'posted_before', 'state', 'journal_id', 'date', 'move_type',
        'origin_payment_id', 'l10n_ve_exchange_diff_entry',
        'l10n_ve_exchange_original_id',
    )
    def _l10n_ve_exchange_note_sequence_date(self):
        """The datetime an exchange note is numbered with: its own (backdated) date."""
        self.ensure_one()
        if isinstance(self.date, date) and not isinstance(self.date, datetime):
            return datetime.combine(self.date, datetime.min.time())
        return fields.Datetime.to_datetime(self.date)

    def _l10n_ve_exchange_note_preview_name(self, sequence):
        """The number `sequence` will give this note, without taking it: for a rehearsal that may be rolled back.
        Odoo dates a later note of the same journal from the last number, so the rehearsal must see the real
        one. Each note of the same rehearsal takes the next number."""
        self.ensure_one()
        rehearsal = getattr(self.env.cr, REHEARSAL_ATTR, None)
        if not sequence or not self.date or rehearsal is None:
            return 'PREVIEW/%s' % uuid.uuid4().hex[:12]
        sequence_date = self._l10n_ve_exchange_note_sequence_date()
        day = sequence_date.date()
        sequence = sequence.with_context(ir_sequence_date=fields.Datetime.to_string(sequence_date))
        if sequence.use_date_range:
            date_range = self.env['ir.sequence.date_range'].search([
                ('sequence_id', '=', sequence.id), ('date_from', '<=', day), ('date_to', '>=', day)], limit=1)
            # Without a range for that date, `ir.sequence` creates one that starts at 1.
            number = date_range.number_next_actual if date_range else 1
            sequence = sequence.with_context(ir_sequence_date_range=fields.Date.to_string(
                date_range.date_from if date_range else day))
            key = (sequence.id, date_range.id or day.year)
        else:
            number = sequence.number_next_actual
            key = (sequence.id,)
        taken = rehearsal.setdefault('exchange_note_numbers', {})
        taken[key] = taken.get(key, -1) + 1
        name = sequence.get_next_char(number + taken[key])
        if self.sudo().search_count([('journal_id', '=', self.journal_id.id), ('name', '=', name)], limit=1):
            # The number is already used in the journal (a note numbered another way): keep a neutral name.
            return 'PREVIEW/%s' % uuid.uuid4().hex[:12]
        return name

    def _compute_name_by_sequence(self):
        """Numbers exchange difference Debit/Credit Notes with their own
        sequence (`l10n_ve_exchange_debit_note_sequence_id` for Debit
        Notes, native `refund_sequence_id` for Credit Notes) instead of
        the journal's normal sequence -- hooked here, not in
        `_compute_name`, because `od_journal_sequence` already replaced
        that native compute."""
        # OJO: filtro deliberadamente MÁS AMPLIO que
        # `_is_exchange_debit_note()`/`_is_exchange_credit_note()` --
        # esos dos excluyen a propósito cualquier documento con
        # `l10n_ve_exchange_original_id` ya seteado (para no confundir
        # la REVERSIÓN de una nota con una ND/NC genuina en la lógica de
        # negocio, ver sus propios docstrings). Pero eso significa que la
        # reversión de una NC directa (`out_invoice`,
        # `l10n_ve_exchange_diff_entry=True`, con `original_id` seteado
        # por `_reverse_moves` más abajo) no matchea NINGUNO de los dos
        # helpers y caía al numerador normal del diario -- consumiendo un
        # correlativo de FACTURA real (bug real, confirmado en runtime).
        # Para efectos de NUMERACIÓN (a diferencia de clasificación de
        # negocio), lo único que importa es el `move_type`: cualquier
        # documento propio (nota directa O reversión) tipo `out_invoice`
        # se numera con la secuencia de ND; tipo `out_refund`, con la de
        # NC -- exactamente simétrico a como ya se trataba la reversión
        # de una ND (sale `out_refund`, y sí matcheaba
        # `_is_exchange_credit_note()` porque esa NO excluye
        # `original_id`).
        # ND de proveedor (`in_invoice`, TA-89944): también con la secuencia
        # propia de diferencial de su diario de compras «Débito», igual que en
        # clientes. Las NC de proveedor (`in_refund`) siguen con la numeración
        # de NC nativa de su diario.
        exchange_moves = self.filtered(
            lambda m: m.l10n_ve_exchange_diff_entry
            and m.move_type in ('out_invoice', 'out_refund', 'in_invoice')
        )
        other_moves = self - exchange_moves
        # Vendor exchange Credit Notes (`in_refund`) keep the journal's own numbering, but in a rehearsal that
        # may be rolled back they must not take its number either (`nextval` is not undone): they get the
        # number they will take, like the notes above.
        rehearsed = other_moves.filtered(
            lambda m: m.l10n_ve_exchange_diff_entry and m.move_type == 'in_refund' and m.state == 'posted'
            and (not m.name or m.name == '/') and m.journal_id.sequence_id
        )
        if rehearsed and self._l10n_ve_skip_external():
            for move in rehearsed:
                move.name = move._l10n_ve_exchange_note_preview_name(move._od_numbering_sequence())
            other_moves -= rehearsed
        if other_moves:
            super(AccountMove, other_moves)._compute_name_by_sequence()

        for move in exchange_moves:
            if move.state != 'posted':
                move.name = move.name or '/'
                continue
            if move.name and move.name != '/':
                continue
            is_debit_note = move.move_type in ('out_invoice', 'in_invoice')
            sequence = (
                move.journal_id.l10n_ve_exchange_debit_note_sequence_id
                if is_debit_note
                else move.journal_id.refund_sequence_id
            )

            if self._l10n_ve_skip_external():
                # Rehearsal that may be rolled back: a sequence number taken now would be lost
                # (`nextval` is not undone). The note is numbered in the real run; here it gets the number
                # it will take, so the date of a later note in the same journal is the real one.
                move.name = move._l10n_ve_exchange_note_preview_name(sequence)
                continue

            if sequence and move.date:
                # `sequence_date` explícito -- estas notas se emiten con
                # `date`/`invoice_date` BACKDATEADO a la fecha del pago
                # (nunca la de hoy, ver `account_move_line.py`), y
                # `ir.sequence.next_by_id()` sin `sequence_date` usa la
                # fecha de HOY para decidir el rango vigente cuando la
                # secuencia tiene `use_date_range=True` (el caso normal,
                # ver `od_journal_sequence._prepare_sequence`) -- sin
                # esto, una nota backdateada a un mes/año anterior
                # tomaría el correlativo del rango de HOY, no el del mes
                # al que en realidad pertenece. Mismo patrón que
                # `od_journal_sequence.account_move._compute_name_by_sequence`.
                sequence_date = move._l10n_ve_exchange_note_sequence_date()
                # El kwarg `sequence_date` de `next_by_id()` SOLO afecta
                # la rama `use_date_range=True` de `ir.sequence._next()`
                # (`odoo/addons/base/models/ir_sequence.py`): si la
                # secuencia NO usa rangos por fecha (el caso normal
                # cuando el usuario crea la secuencia dedicada de ND a
                # mano por la UI, sin pasar por
                # `od_journal_sequence._prepare_sequence`, que sí fuerza
                # `use_date_range=True`), cae a `_next_do()`, que ignora
                # el kwarg por completo y arma el prefijo (`%(year)s`)
                # con `datetime.now()` salvo que la fecha venga por
                # CONTEXTO (`ir_sequence_date`) -- sin esto, una ND
                # backdateada seguía saliendo con el año de HOY en el
                # prefijo aunque el kwarg estuviera bien pasado.
                move.name = sequence.with_context(
                    ir_sequence_date=fields.Datetime.to_string(sequence_date),
                ).next_by_id(sequence_date=sequence_date)
                # `od_journal_sequence` (`models/account_move.py`) ya
                # reemplazó el compute NATIVO de `name` -- en core,
                # `payment_reference` depende de `name` vía la cadena de
                # `@api.depends` nativa, así que asignar `move.name`
                # DIRECTO acá (sin pasar por ningún compute que lo
                # dispare) nunca recalcula `payment_reference`. Mismo
                # patrón que ya usa `od_journal_sequence` para sus
                # propias asignaciones directas: sin esto, toda ND/NC de
                # este módulo quedaba con `payment_reference` vacío
                # (relevante para conciliación bancaria/matching).
                move._compute_payment_reference()
            else:
                # NUNCA caer al numerador normal del diario para un
                # documento que es NUESTRO (`exchange_moves`, filtrado
                # arriba): ese numerador es el de facturas/NC del propio
                # diario -- consumir un correlativo de ahí para una ND/NC
                # de diferencial es exactamente el bug que este módulo
                # existe para evitar (confirmado en runtime: una
                # reversión de ND cayendo acá salía numerada con la
                # secuencia PRINCIPAL del diario dedicado de ND, la misma
                # que usa `l10n_ve_invoice`/`l10n_ve_iot_mf` para
                # identificar Notas de Débito reales de cliente vía
                # `journal_id.is_debit`). Si llegamos aquí es porque la
                # secuencia dedicada esperada (`l10n_ve_exchange_debit_note_sequence_id`
                # para ND, `refund_sequence_id` para NC) no está
                # configurada en el diario de este `move` -- un fallo de
                # configuración que debe abortar la conciliación, no
                # numerar en silencio con un correlativo ajeno.
                raise UserError(_(
                    "Cannot number this exchange difference Debit/Credit "
                    "Note: journal %(journal)s has no dedicated sequence "
                    "configured for %(kind)s (date=%(date)s). Configure "
                    "the journal before reconciling foreign-currency "
                    "invoices with the exchange difference Debit/Credit "
                    "Note mode enabled.",
                    journal=move.journal_id.display_name,
                    kind=_("Debit Notes") if is_debit_note else _("Credit Notes"),
                    date=move.date,
                ))

    def _sequence_matches_date(self):
        """Exchange difference Debit/Credit Notes (and their reversals)
        use their own dedicated sequence, unrelated to the journal's --
        validating them against the native sequence's date makes no
        sense.

        Scoped to `move_type in ('out_invoice', 'out_refund')` -- without
        it, this also matched Odoo's own GENERIC exchange-difference
        entries that `_prepare_exchange_difference_move_vals`
        (`account_move_line.py`) tags with `l10n_ve_exchange_diff_entry`
        purely for traceability (vendor bills, misc entries, any line
        that fell to `remaining_lines`), which are NOT ND/NC and DO still
        use the journal's normal sequence -- skipping Odoo's native
        sequence-date validation for those was never correct."""
        if (
            self.move_type in ('out_invoice', 'out_refund')
            and (self.l10n_ve_exchange_diff_entry or self.l10n_ve_exchange_original_id)
        ):
            return True
        return super()._sequence_matches_date()

    def js_remove_outstanding_partial(self, partial_id):
        """Blocks breaking the note<->invoice/payment reconciliation
        DIRECTLY from the payments widget (that should only be undone as
        a consequence of breaking the invoice<->payment one). The actual
        reversal of the note when the invoice<->payment reconciliation
        IS broken doesn't happen here anymore -- see
        `account.partial.reconcile.unlink()`
        (`models/account_partial_reconcile.py`), the lower level where
        this delegates via `super()`."""
        self.ensure_one()
        partial = self.env['account.partial.reconcile'].browse(partial_id)
        related_moves = partial.debit_move_id.move_id | partial.credit_move_id.move_id

        if any(related_moves.mapped('l10n_ve_exchange_diff_entry')):
            raise UserError(_(
                "You cannot directly unreconcile an exchange difference "
                "Debit/Credit Note. To undo it, break the original "
                "reconciliation between the invoice and the payment -- the "
                "note will be reversed automatically."
            ))

        # Solo se necesita ANTES de romper la conciliación (para el
        # `UserError` de arriba): la búsqueda/reversión de la nota en sí
        # ya no ocurre acá -- ver `account.partial.reconcile.unlink()`
        # (`models/account_partial_reconcile.py`), que engancha la
        # reversión al nivel donde de verdad convergen TODAS las formas
        # de romper una conciliación (este botón, pero también
        # `remove_move_reconcile()` usado directo por otros módulos, ej.
        # `l10n_ve_igtf` para cancelar pagos anticipados -- antes de ese
        # cambio, romper la conciliación por esa otra vía dejaba la nota
        # huérfana: posteada, con folio fiscal consumido, sin revertir).
        return super().js_remove_outstanding_partial(partial_id)

    @api.model
    def _l10n_ve_exchange_note_for_partial(self, partial):
        """Devuelve las ND/NC de diferencial de la cuota de la factura que cruza `partial`.
        Incluye las anteriores a `l10n_ve_exchange_line_id` (sin línea), que cubren el par
        factura/pago. Vacío si el parcial no une una factura con un pago o no hay nota
        vigente. Lo usa `account.partial.reconcile.unlink()` para revertirlas."""
        related_moves = partial.debit_move_id.move_id | partial.credit_move_id.move_id
        candidates = related_moves.filtered(
            lambda m: m.move_type in EXCHANGE_NOTE_TYPES and not m.l10n_ve_exchange_diff_entry
        )
        # Crossing two invoice-like documents (an invoice and a credit note), either one may
        # be the note's invoice: on the vendor side the credit note is the debit of the
        # payable, but the note is created with the bill as its invoice.
        notes = self.browse()
        for invoice in candidates:
            notes |= self._l10n_ve_exchange_note_for_pair(partial, invoice, related_moves - invoice)
        return notes

    @api.model
    def _l10n_ve_exchange_note_for_pair(self, partial, invoice, payment):
        """Live notes of `partial` created with `invoice` as their invoice and `payment` as their payment."""
        invoice_lines = (partial.debit_move_id | partial.credit_move_id).filtered(
            lambda line: line.move_id == invoice
        )
        # Buscada por (factura, pago) y no solo por factura: una misma
        # factura pagada en varias cuotas puede acumular una ND/NC
        # distinta por cada pago parcial (ver `l10n_ve_exchange_payment_id`)
        # -- al romper la conciliación de UN pago puntual, solo debe
        # revertirse la nota de ESE pago.
        #
        # `.sudo()` -- mismo motivo que ya justifica el `.sudo()` en las
        # búsquedas de `account.journal` (C3): `account.move` también
        # tiene reglas multi-compañía que filtran por las compañías
        # PERMITIDAS del usuario/proceso que rompe la conciliación, no
        # por la compañía de la factura.
        #
        # A propósito, el `sudo()` acá NO se acota solo al `search()`
        # (a diferencia del de C3/las búsquedas de diario) -- se
        # propaga al recordset devuelto, y de ahí a TODA la reversión
        # que el caller dispara sobre él (`_reverse_exchange_note()`,
        # `account_partial_reconcile.unlink()`). Probado primero acotado
        # (`.with_env(self.env)` después del `search()`): el resultado
        # era peor que el bug original -- el `search()` SÍ encontraba la
        # nota, pero la reversión corría con los permisos normales de
        # quien rompe la conciliación (que son justo los que no le
        # alcanzan), y el `AccessError` resultante abortaba el
        # `unlink()` COMPLETO -- cambiando "la nota queda huérfana en
        # silencio" por "nadie puede desconciliar", peor para el usuario
        # legítimo y sin resolver tampoco el caso del cron.
        #
        # Revertir una ND/NC de diferencial es una operación de
        # INTEGRIDAD DEL SISTEMA, no una acción del usuario accediendo a
        # datos de otra compañía a propósito: se dispara automáticamente
        # como consecuencia de romper la conciliación factura-pago
        # (`account.partial.reconcile.unlink()`), nunca porque alguien
        # pidió ver o tocar esa nota directamente. Es coherente con que
        # este módulo ya crea y postea la nota sin pedirle permisos
        # extra al usuario en primer lugar.
        return self.sudo().search([
            ('l10n_ve_exchange_invoice_id', '=', invoice.id),
            ('l10n_ve_exchange_payment_id', '=', payment.id),
            ('l10n_ve_exchange_line_id', 'in', invoice_lines.ids + [False]),
            ('state', '!=', 'cancel'),
            ('reversal_move_ids', '=', False),
        ], order='id desc')

    def _reverse_exchange_note(self):
        """Reverses this exchange difference Debit/Credit Note because the
        invoice/payment reconciliation that originated it is being broken
        -- an already posted fiscal document (with a real sequence number)
        gets reversed, never cancelled or deleted."""
        self.ensure_one()
        if self.state == 'draft':
            self.unlink()
            return
        if self.state != 'posted':
            return
        # `l10n_ve_skip_refund_origin_validation` -- todavía un no-op (ver
        # nota completa en `_create_exchange_difference_note`,
        # `account_move_line.py`): reversar una ND produce una NC
        # (`out_refund`) que tampoco debe validarse contra el producto de
        # su ND de origen cuando esa validación externa exista.
        self.with_context(
            move_reverse_cancel=True,
            l10n_ve_skip_refund_origin_validation=True,
        )._reverse_moves(
            default_values_list=[{
                'ref': _('Reversal of: %s', self.name),
                'l10n_ve_exchange_diff_entry': True,
                'l10n_ve_exchange_invoice_id': self.l10n_ve_exchange_invoice_id.id,
            }],
            cancel=True,
        )

    def _reverse_moves(self, default_values_list=None, cancel=False):
        """When reversing any of this module's own exchange difference
        notes -- a Debit Note (ND) OR a Credit Note (NC, whether issued
        directly or itself already a reversal of a ND) -- links the
        reversal via `l10n_ve_exchange_original_id` instead of letting it
        be numbered with the normal sequence.

        Checked via `l10n_ve_exchange_diff_entry` (true for ANY of our
        own notes), not `_is_exchange_debit_note()` alone: reversing a
        NC produces an `out_invoice` reversal that, without
        `l10n_ve_exchange_original_id` set, would satisfy
        `_is_exchange_debit_note()` on its own merits (right `move_type`,
        no `original_id`/`is_credit_note` set) -- misclassifying a mere
        reversal as a genuine new ND, consuming the (already scarce)
        dedicated ND sequence for a document that isn't actually one."""
        if default_values_list is None:
            default_values_list = [{} for _ in self]

        for move, default_values in zip(self, default_values_list):
            if move.l10n_ve_exchange_diff_entry and move.move_type in ('in_invoice', 'in_refund'):
                # Nota de proveedor (TA-89944): se enlaza a la original. Revertir
                # una NC da una ND, que va al diario de compras «Débito», como
                # toda ND de diferencial; revertir una ND da una NC en su mismo
                # diario, que debe numerar aparte sus NC.
                default_values.update({
                    'l10n_ve_exchange_diff_entry': True,
                    'l10n_ve_exchange_original_id': move.id,
                })
                if move.move_type == 'in_refund':
                    default_values['journal_id'] = move.company_id._l10n_ve_exchange_check_debit_journal('vendor').id
                elif not move.journal_id._l10n_ve_exchange_has_refund_sequence('vendor'):
                    raise UserError(_(
                        "Configure a dedicated 'Refund Sequence' (Credit "
                        "Note sequence) on journal %(journal)s before "
                        "reversing this exchange difference Debit Note "
                        "-- the reversal must never be numbered with "
                        "that journal's own main sequence.",
                        journal=move.journal_id.display_name,
                    ))
                continue
            # SIN gate por `move.company_id.l10n_ve_exchange_use_nd_nc`
            # (el estado ACTUAL del toggle) -- ya se corrigió este mismo
            # patrón en `account.partial.reconcile.unlink()`
            # (`models/account_partial_reconcile.py`, B1/B2): una nota
            # emitida mientras el toggle estaba activo debe poder
            # revertirse correctamente aunque el toggle se desactive
            # DESPUÉS. Gatear por el toggle actual aquí dejaba la
            # reversión SIN el flag/numeración propios -- cayendo al
            # numerador normal del diario -- exactamente el mismo bug,
            # solo que por esta otra vía (`_reverse_moves`, no
            # `unlink()`). `l10n_ve_exchange_diff_entry` (`copy=False`,
            # nunca seteado fuera de este módulo) ya identifica de forma
            # confiable "es una nota nuestra", sin necesitar el toggle.
            if (
                move.l10n_ve_exchange_diff_entry
                and move.move_type in ('out_invoice', 'out_refund')
            ):
                # `l10n_ve_exchange_diff_entry` FORZADO acá, no asumido
                # "copiado" -- el campo tiene `copy=False`, y core arma
                # la reversión con `move.copy(default_values)`
                # (`account/models/account_move.py`), así que sin
                # pasarlo explícito la reversión nace con el flag en
                # `False`. Nuestro propio `_reverse_exchange_note` YA lo
                # pasa en su propio `default_values_list`, así que hasta
                # acá nunca se notó -- pero cualquier otro camino que
                # llame `_reverse_moves()` sobre una de nuestras notas
                # (ej. el wizard estándar de Odoo, "Reverse Entry" desde
                # la UI, disponible en cualquier factura posteada)
                # producía una reversión con `diff_entry=False`, que el
                # filtro de `_compute_name_by_sequence` (más abajo) ya no
                # reconocía como propia -- bug real, confirmado en
                # runtime: la reversión caía al numerador normal del
                # diario, consumiendo un correlativo ajeno.
                #
                # OJO con `'name'`: a propósito NO se fuerza acá (a
                # diferencia de antes). `name` (núcleo,
                # `account/models/account_move.py`) tiene
                # `inverse='_inverse_name'` además de `compute` -- pasar
                # un valor explícito para él en `default_values` (como
                # `'/'`) dispara el inverse, y Odoo entonces trata ese
                # valor como una escritura MANUAL del usuario: lo saca
                # para siempre de la cola de recómputo automático por
                # dependencia (mismo mecanismo que respeta un número de
                # factura tipeado a mano en el form, para no pisarlo
                # solo porque cambió el diario). Confirmado en runtime:
                # con `'name': '/'` explícito acá, `_compute_name_by_sequence`
                # NUNCA se volvía a invocar para la reversión al
                # postearla (ni una sola vez, ver log de depuración),
                # así que se quedaba en '/' para siempre. Sin pasarlo,
                # el propio compute de acá abajo (`move.name = move.name
                # or '/'`) le da el mismo '/' de exhibición mientras está
                # en borrador, pero por la vía de COMPUTE normal -- que
                # SÍ se re-dispara cuando `state` cambia a `posted`.
                default_values.update({
                    'l10n_ve_exchange_diff_entry': True,
                    'l10n_ve_exchange_original_id': move.id,
                })
                if move.move_type == 'out_refund':
                    # Revertir una NC DIRECTA produce un `out_invoice` --
                    # ese documento se numera con la secuencia DEDICADA
                    # de ND (ver el ternario en
                    # `_compute_name_by_sequence`), que solo puede
                    # resolverse si el documento vive en el diario que
                    # tiene esa secuencia asignada
                    # (`l10n_ve_exchange_debit_note_sequence_id` es un
                    # campo de `account.journal`, no de la nota). Sin
                    # esto, la reversión hereda por copia el diario de
                    # venta NORMAL de la NC original (el mismo de la
                    # factura de origen) y cae al numerador de FACTURAS
                    # de ese diario -- bug real, confirmado en runtime
                    # (reversión de NC saliendo `INV/.../0001`). Mismo
                    # lookup que usa `_create_exchange_difference_note`
                    # al emitir una ND nueva.
                    #
                    # `.sudo()` -- `journal_comp_rule` (núcleo) filtra
                    # `account.journal` por las compañías PERMITIDAS del
                    # usuario/proceso que dispara la reversión, no por
                    # `move.company_id`. Sin esto, un cron o un usuario
                    # de otra sucursal sin esa compañía en
                    # `allowed_company_ids` encuentra el diario vacío en
                    # SILENCIO (`if debit_journal and ...`, sin
                    # `UserError`), y la reversión de la NC queda
                    # numerada con el diario de venta normal en vez del
                    # dedicado -- exactamente el bug que este bloque
                    # existe para evitar, solo que por una vía distinta.
                    debit_journal = move.company_id._l10n_ve_exchange_debit_journal('customer')
                    # Explícito acá, no confiar en que
                    # `_compute_name_by_sequence` lo atrape después: si
                    # no se redirige `journal_id`, la reversión hereda
                    # por copia el diario de venta NORMAL de la factura
                    # -- y como ese diario típicamente SÍ tiene su propio
                    # `refund_sequence_id` (numera sus propias NC de
                    # negocio con normalidad), `_compute_name_by_sequence`
                    # encontraría una secuencia "válida" ahí y numeraría
                    # la reversión con el correlativo de NC de ese
                    # diario -- consumiendo un folio de NC de NEGOCIO en
                    # silencio, sin lanzar ningún error (a diferencia del
                    # caso donde ese diario tampoco tiene refund_sequence,
                    # que sí queda cubierto por el `UserError` de
                    # `_compute_name_by_sequence`). Ese fallback silencioso
                    # es exactamente el tipo de bug que este bloque existe
                    # para evitar -- fallar acá mismo, en el punto exacto
                    # donde se detecta, en vez de confiar en que otro
                    # método más abajo en la cadena lo atrape (y solo lo
                    # atrapa a medias).
                    if not debit_journal or not debit_journal.l10n_ve_exchange_debit_note_sequence_id:
                        raise UserError(_(
                            "Configure a sale journal with 'Is Debit' "
                            "enabled and its dedicated Exchange Difference "
                            "Debit Note sequence assigned before reversing "
                            "this exchange difference Credit Note -- the "
                            "reversal must never be numbered with the "
                            "invoice journal's own Credit Note sequence."
                        ))
                    default_values['journal_id'] = debit_journal.id
                else:
                    # Revertir una ND (`out_invoice`) produce un
                    # `out_refund` que -- a diferencia del caso de arriba
                    # -- NO necesita redirigirse de diario: por
                    # construcción, una ND siempre vive YA en el diario
                    # dedicado (`is_debit=True`, ver
                    # `_create_exchange_difference_note`,
                    # `account_move_line.py`), así que la reversión lo
                    # hereda por copia sin más. Lo que sí falta puede ser
                    # que ESE diario tenga su propia `refund_sequence_id`
                    # configurada -- el `UserError` de pre-vuelo al crear
                    # la ND solo exige `l10n_ve_exchange_debit_note_sequence_id`
                    # (la secuencia de ND), nunca la de NC de ese mismo
                    # diario.
                    #
                    # NO se autoprovisiona acá -- a propósito, a
                    # diferencia de una versión anterior de este mismo
                    # bloque: ese diario `is_debit=True` NO es exclusivo
                    # de este módulo, es infraestructura fiscal REAL que
                    # `l10n_ve_invoice`/`l10n_ve_iot_mf` usan para
                    # identificar Notas de Débito de NEGOCIO genuinas
                    # (`journal_id.is_debit`) -- exactamente el mismo
                    # riesgo que ya se corrigió en la rama de NC directa
                    # de `_create_exchange_difference_note`
                    # (`account_move_line.py`): autoprovisionar con
                    # `sudo()` sería un cambio PERMANENTE y silencioso en
                    # la numeración fiscal de un diario de negocio real,
                    # disparado por quien sea que rompa una conciliación.
                    # Ser simétrico con esa decisión: `UserError`
                    # explícito pidiendo configuración, en vez de
                    # numerar en silencio o mutar el diario.
                    debit_journal = move.journal_id
                    if debit_journal.is_debit and not debit_journal.refund_sequence_id:
                        raise UserError(_(
                            "Configure a dedicated 'Refund Sequence' (Credit "
                            "Note sequence) on journal %(journal)s before "
                            "reversing this exchange difference Debit Note "
                            "-- the reversal must never be numbered with "
                            "that journal's own main sequence.",
                            journal=debit_journal.display_name,
                        ))

        return super()._reverse_moves(default_values_list, cancel=cancel)
