"""Vista previa del diferencial cambiario (TA-88008).

Ejecuta un cruce real dentro de un savepoint para saber, antes de aplicarlo, qué
diferencial cambiario va a generar, y lo deshace. Para no bloquear a otros usuarios
mientras corre:

* no crea los asientos de diferencial (ni el nativo del núcleo ni el alterno de
  este módulo): solo recoge sus valores (`_create_exchange_difference_moves`);
* no pide número de secuencia: los asientos que se publican dentro de la vista
  previa reciben un nombre provisional único (`_post`), así no toman el bloqueo
  del siguiente número del diario (`sequence.mixin._locked_increment`);
* corre con `lock_timeout`: si otra transacción tiene una fila que necesita, se
  rinde en vez de esperar.

El marcador vive en el cursor (`cr._l10n_ve_exchange_preview`) y no en el contexto,
porque algunos flujos crean entornos nuevos y el contexto no admite listas.
"""
import logging
import uuid

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import format_date, formatLang

_logger = logging.getLogger(__name__)

PREVIEW_ATTR = '_l10n_ve_exchange_preview'
# Rehearsal or preview in progress (`_l10n_ve_skip_external`).
REHEARSAL_ATTR = '_l10n_ve_rehearsal'
# Fechas que Odoo movió (`_get_accounting_date`) durante un ensayo o una vista previa.
DATE_SHIFTS_ATTR = '_l10n_ve_date_shifts'


def _preview_rows(cr):
    """Lista donde se juntan los diferenciales de la vista previa en curso, o None."""
    return getattr(cr, PREVIEW_ATTR, None)


def _save_cursor_state(cr):
    """Lo que el rollback de un savepoint no debe llevarse: los precommit y
    postcommit ya registrados (`cr.clear()` los borra) y las colas de
    diferencial del cursor."""
    return {
        'precommit': (list(cr.precommit._funcs), dict(cr.precommit.data)),
        'postcommit': (list(cr.postcommit._funcs), dict(cr.postcommit.data)),
        'pending': list(getattr(cr, '_l10n_ve_foreign_exchange_pending', None) or []),
        'notes': list(getattr(cr, '_l10n_ve_exchange_pending_notes', None) or []),
    }


def _restore_cursor_state(cr, state):
    cr.precommit.clear()
    cr.precommit._funcs.extend(state['precommit'][0])
    cr.precommit.data.update(state['precommit'][1])
    cr.postcommit.clear()
    cr.postcommit._funcs.extend(state['postcommit'][0])
    cr.postcommit.data.update(state['postcommit'][1])
    cr._l10n_ve_foreign_exchange_pending = state['pending']
    cr._l10n_ve_exchange_pending_notes = state['notes']


class AccountMove(models.Model):
    _inherit = 'account.move'

    def _get_accounting_date(self, invoice_date, has_tax, lock_dates=None):
        """Anota, durante un ensayo o una vista previa, cada vez que Odoo mueve la
        fecha de un asiento: por un período bloqueado o porque la secuencia del
        diario reinicia cada mes o año (un asiento de un mes pasado va al último día
        de ese mes). Es el mismo cálculo que usan `_post` y `journal.accounting_date`
        (fecha del asiento de diferencial)."""
        result = super()._get_accounting_date(invoice_date, has_tax, lock_dates=lock_dates)
        shifts = getattr(self.env.cr, DATE_SHIFTS_ATTR, None)
        if shifts is not None and invoice_date and result and result != invoice_date:
            lock_dates = lock_dates or self._get_violated_lock_dates(invoice_date, has_tax)
            shifts.append({
                'journal_id': self.journal_id.id,
                'date': invoice_date,
                'posted': result,
                'lock_dates': self.env['res.company']._format_lock_dates(lock_dates) if lock_dates else False,
            })
        return result

    def _post(self, soft=True):
        if _preview_rows(self.env.cr) is not None:
            for move in self:
                if not move.name or move.name == '/':
                    # Sin año ni mes: `_sequence_matches_date` lo acepta y
                    # `_compute_name` no pide número porque ya tiene nombre.
                    move.name = 'PREVIEW/%s' % uuid.uuid4().hex[:12]
        return super()._post(soft=soft)

    @api.model
    def _l10n_ve_skip_external(self):
        """For code that does something a rollback cannot undo: sending to another
        system (payments, fiscal numbers, digital documents) or taking a sequence number
        (`nextval`). True while a rehearsal that may be rolled back is running, so that
        step must be skipped. If the rehearsal is kept, it is rolled back and run again
        for real.

        Call it right before that step and only when the step would really happen, never
        as a general filter: every call that returns True makes a kept rehearsal run a
        second time."""
        rehearsal = getattr(self.env.cr, REHEARSAL_ATTR, None)
        if rehearsal is not None:
            rehearsal['real_run'] = True
        return rehearsal is not None

    @api.model
    def _l10n_ve_exchange_preview(self, func):
        """Ejecuta `func()` (un cruce real) y devuelve sin guardar nada:

        `{'rows': [...], 'error': str | False}`; cada fila es un dict con
        `kind` ('entry' | 'note'), `native` (moneda de la compañía, positivo =
        ganancia), `foreign` (moneda alterna, positivo = ganancia), `date`,
        `journal_id` y `company_id`.
        """
        cr = self.env.cr
        if _preview_rows(cr) is not None:
            raise UserError(_("An exchange difference preview is already running."))

        self.env.flush_all()
        # El rollback de un savepoint con flush (`_FlushingSavepoint`) llama a
        # `cr.clear()`, que borra TODOS los precommit de la transacción, también
        # los registrados antes. Se guardan y se restauran al terminar. Los
        # postcommit no se borran, pero la vista previa podría agregar alguno.
        state = _save_cursor_state(cr)

        rows = []
        shifts = []
        error = False
        previous_shifts = getattr(cr, DATE_SHIFTS_ATTR, None)
        previous_rehearsal = getattr(cr, REHEARSAL_ATTR, None)
        setattr(cr, PREVIEW_ATTR, rows)
        setattr(cr, DATE_SHIFTS_ATTR, shifts)
        setattr(cr, REHEARSAL_ATTR, {'real_run': False})
        snapshot = self._l10n_ve_exchange_snapshot()
        created = []
        savepoint = cr.savepoint()
        try:
            cr.execute("SET LOCAL lock_timeout = '1s'")
            cr.execute("SET LOCAL statement_timeout = '15s'")
            func()
            self.env.flush_all()
            created = [(m.journal_id.id, m.date) for m in self.sudo().search([('id', '>', snapshot[0])])]
        except (UserError, ValidationError) as exc:
            error = exc.args[0] if exc.args else str(exc)
        except Exception:  # noqa: BLE001 -- la vista previa nunca debe romper el wizard
            _logger.info("Exchange difference preview could not run", exc_info=True)
            error = _(
                "The exchange difference could not be calculated right now "
                "(another user may be working on the same documents). "
                "It will be checked again when you apply."
            )
        finally:
            setattr(cr, PREVIEW_ATTR, None)
            setattr(cr, DATE_SHIFTS_ATTR, previous_shifts)
            setattr(cr, REHEARSAL_ATTR, previous_rehearsal)
            # Deshace todo lo escrito, también `SET LOCAL`, y suelta los bloqueos
            # tomados después del savepoint.
            savepoint.close(rollback=True)
            _restore_cursor_state(cr, state)

        targets = set(created) | {(row.get('journal_id'), row.get('date')) for row in rows}
        return {
            'rows': [] if error else rows,
            'shifts': [] if error else self._l10n_ve_kept_shifts(shifts, targets),
            'error': error,
        }

    @api.model
    def _l10n_ve_exchange_attempt(self, func, review, documents=None):
        """Ejecuta `func()` DE VERDAD dentro de un savepoint y le pasa su
        resultado a `review(result)`, que devuelve `(keep, info)` con `info`
        en valores simples (los registros creados desaparecen si se deshace).

        `review(result, shifts)` recibe también las fechas que Odoo movió en los
        asientos creados (`_l10n_ve_kept_shifts`).

        Si `keep`, se conserva lo hecho: no se repite el trabajo, así que un
        pago sin diferencial ni cambio de fecha cuesta lo mismo que antes. Si
        no, se deshace todo y se devuelve `info` para mostrarlo.

        Devuelve `(kept, result, info)`; `result` es None si se deshizo.

        `documents` (account.move) are locked before the savepoint: a lock taken before it
        survives the rollback, so nobody can change them between the rehearsal and the real
        run."""
        cr = self.env.cr
        self.env.flush_all()
        if documents:
            cr.execute("SELECT id FROM account_move WHERE id IN %s FOR UPDATE", [tuple(documents.ids)])
        state = _save_cursor_state(cr)
        snapshot = self._l10n_ve_exchange_snapshot()
        shifts = []
        previous_shifts = getattr(cr, DATE_SHIFTS_ATTR, None)
        previous_rehearsal = getattr(cr, REHEARSAL_ATTR, None)
        rehearsal = {'real_run': False}
        savepoint = cr.savepoint()
        try:
            setattr(cr, DATE_SHIFTS_ATTR, shifts)
            setattr(cr, REHEARSAL_ATTR, rehearsal)
            try:
                result = func()
                self.env.flush_all()
            finally:
                setattr(cr, DATE_SHIFTS_ATTR, previous_shifts)
                setattr(cr, REHEARSAL_ATTR, previous_rehearsal)
            keep, info = review(result, self._l10n_ve_kept_shifts(shifts, self._l10n_ve_created_targets(snapshot)))
        except BaseException:
            savepoint.close(rollback=True)
            _restore_cursor_state(cr, state)
            raise
        if keep and rehearsal['real_run']:
            # A module skipped an external call during the rehearsal: roll back and run for real.
            savepoint.close(rollback=True)
            _restore_cursor_state(cr, state)
            self.env.invalidate_all()
            return True, func(), info
        if keep:
            savepoint.close(rollback=False)
            return True, result, info
        savepoint.close(rollback=True)
        _restore_cursor_state(cr, state)
        return False, None, info

    @api.model
    def _l10n_ve_created_since(self, snapshot):
        """Entries created since `snapshot`."""
        return self.sudo().search([('id', '>', snapshot[0])])

    @api.model
    def _l10n_ve_created_targets(self, snapshot, created=None):
        """Journal and date of the entries created since `snapshot` (`created` when already searched), for
        `_l10n_ve_kept_shifts`."""
        created = self._l10n_ve_created_since(snapshot) if created is None else created
        return {(m.journal_id.id, m.date) for m in created}

    @api.model
    def _l10n_ve_kept_shifts(self, shifts, targets):
        """De las fechas movidas, las que quedaron en un asiento creado de verdad
        (`targets`: pares diario/fecha). Un cálculo cuyo resultado otro código
        descartó no se avisa. Sin repetidos, en orden de fecha."""
        kept = {}
        for shift in shifts:
            key = (shift['journal_id'], shift['date'], shift['posted'])
            if (shift['journal_id'], shift['posted']) in targets and key not in kept:
                kept[key] = shift
        return [kept[key] for key in sorted(kept, key=lambda k: (k[1], k[2], k[0]))]

    @api.model
    def _l10n_ve_date_shift_text(self, shifts):
        """Una línea por asiento cuya fecha mueve Odoo, con el motivo."""
        lines = []
        for shift in shifts:
            values = {
                'journal': self.env['account.journal'].browse(shift['journal_id']).display_name,
                'date': format_date(self.env, shift['date']),
                'posting': format_date(self.env, shift['posted']),
            }
            if shift['lock_dates']:
                lines.append(_(
                    "%(journal)s: the period is locked (%(lock_dates)s), so the entry dated %(date)s "
                    "will be posted on %(posting)s.",
                    lock_dates=shift['lock_dates'], **values))
            elif shift['posted'] < fields.Date.context_today(self):
                lines.append(_(
                    "%(journal)s: the journal sequence restarts every period, so the entry dated %(date)s "
                    "will be posted on %(posting)s, the last day of that period.",
                    **values))
            else:
                lines.append(_(
                    "%(journal)s: the journal numbers its entries in date order within the current period, "
                    "so the entry dated %(date)s will be posted today, %(posting)s.",
                    **values))
        return "\n".join(lines)

    @api.model
    def _l10n_ve_date_shift_short(self, shifts):
        """Why the posting date of one credit moved and where to, short enough for a list cell."""
        reasons = [
            (_("Locked period: posted on %(date)s", date=format_date(self.env, shift['posted']))
             if shift['lock_dates'] else
             _("Journal sequence: posted on %(date)s", date=format_date(self.env, shift['posted'])))
            for shift in shifts
        ]
        return ", ".join(dict.fromkeys(reasons)) or False

    @api.model
    def _l10n_ve_date_shift_key(self, shifts):
        return ','.join('%s:%s>%s' % (s['journal_id'], s['date'], s['posted']) for s in shifts)

    @api.model
    def _l10n_ve_exchange_text(self, native, foreign, company):
        """«nativo de 398,98 Bs (pérdida) y alterno de 0,43 $ (ganancia)»."""
        parts = []
        for kind, amount, currency in (
            (_("native"), native, company.currency_id),
            (_("alternate"), foreign, company.foreign_currency_id),
        ):
            if not currency or currency.is_zero(amount):
                continue
            parts.append(_(
                "%(kind)s of %(amount)s (%(effect)s)",
                kind=kind,
                amount=formatLang(self.env, abs(amount), currency_obj=currency),
                effect=self._l10n_ve_exchange_effect(amount),
            ))
        return _(" and ").join(parts)

    @api.model
    def _l10n_ve_exchange_effect(self, amount):
        """«gain» or «loss» of an exchange difference (positive = gain)."""
        return _("gain") if amount > 0 else _("loss")

    @api.model
    def _l10n_ve_exchange_amount_text(self, amount, currency):
        """«398,98 Bs · loss»: one exchange difference amount with its effect, empty when zero."""
        if not currency or currency.is_zero(amount):
            return False
        return "%s · %s" % (formatLang(self.env, abs(amount), currency_obj=currency), self._l10n_ve_exchange_effect(amount))

    @api.model
    def _l10n_ve_exchange_preview_summary(self, preview, company):
        """Totales de una vista previa: monto nativo y alterno (positivo =
        ganancia), fecha y diario del documento, y si hay notas de débito/crédito.

        Con nota (TA-89944) el documento es la nota: su fecha y su diario son los
        que se muestran. La nota lleva solo el monto nativo; el alterno va aparte,
        en un asiento con su propia fecha y diario (`alternate_date`,
        `alternate_journal_id`)."""
        rows = preview['rows']
        native = sum(row['native'] for row in rows)
        foreign = sum(row['foreign'] for row in rows)
        notes = [row for row in rows if row['kind'] == 'note']

        def first(selected):
            dated = sorted((row for row in selected if row.get('date')), key=lambda r: r['date'])
            return (
                dated[0]['date'] if dated else False,
                next((row['journal_id'] for row in selected if row.get('journal_id')), False),
            )

        date, journal_id = first(notes or rows)
        alternate_date, alternate_journal_id = first([row for row in rows if row['kind'] != 'note']) if notes else (False, False)
        return {
            'native': company.currency_id.round(native),
            'foreign': company.foreign_currency_id.round(foreign) if company.foreign_currency_id else foreign,
            'date': date,
            'journal_id': journal_id,
            'has_note': bool(notes),
            'alternate_date': alternate_date,
            'alternate_journal_id': alternate_journal_id,
            'error': preview['error'],
        }

    @api.model
    def _l10n_ve_exchange_review_message(self, message, summary, company):
        """Mensaje de la revisión: `message` con los montos y, si hay nota y
        diferencial alterno, en qué asiento y con qué fecha va el alterno."""
        text = message % self._l10n_ve_exchange_text(summary['native'], summary['foreign'], company)
        if summary.get('alternate_date') and company.foreign_currency_id and not company.foreign_currency_id.is_zero(summary['foreign']):
            text = "%s %s" % (text, _(
                "The debit/credit note only carries the native amount; the alternate amount is "
                "recorded apart in a journal entry of %(journal)s dated %(date)s.",
                journal=self.env['account.journal'].browse(summary['alternate_journal_id']).display_name,
                date=format_date(self.env, summary['alternate_date']),
            ))
        return text

    @api.model
    def _l10n_ve_exchange_snapshot(self):
        """Últimos ids de asiento y de parcial, para saber después qué
        diferenciales creó un cruce real (`_l10n_ve_exchange_rows_since`)."""
        self.env.flush_all()
        self.env.cr.execute("SELECT COALESCE(MAX(id), 0) FROM account_move")
        move_id = self.env.cr.fetchone()[0]
        self.env.cr.execute("SELECT COALESCE(MAX(id), 0) FROM account_partial_reconcile")
        partial_id = self.env.cr.fetchone()[0]
        return move_id, partial_id

    @api.model
    def _l10n_ve_exchange_rows_since(self, snapshot, documents):
        """Diferenciales que se crearon de verdad desde `snapshot` en cruces que
        tocan `documents` (asientos), con el mismo formato de filas que la
        vista previa. Toma los asientos de diferencial ligados a los parciales
        nuevos y las notas de débito/crédito por diferencial de esos documentos."""
        self.env.flush_all()
        max_move, max_partial = snapshot
        partials = self.env['account.partial.reconcile'].search([
            ('id', '>', max_partial),
            ('exchange_move_id', '!=', False),
            '|', ('debit_move_id.move_id', 'in', documents.ids),
            ('credit_move_id.move_id', 'in', documents.ids),
        ])
        rows = []
        for move in partials.exchange_move_id:
            company = move.company_id
            accounts = company.income_currency_exchange_account_id | company.expense_currency_exchange_account_id
            lines = move.line_ids.filtered(lambda l: l.account_id in accounts)
            native = sum(lines.mapped('credit')) - sum(lines.mapped('debit'))
            foreign = sum(lines.mapped('foreign_credit')) - sum(lines.mapped('foreign_debit'))
            if company.currency_id.is_zero(native) and (company.foreign_currency_id or company.currency_id).is_zero(foreign):
                continue
            rows.append({
                'kind': 'entry', 'native': native, 'foreign': foreign, 'date': move.date,
                'journal_id': move.journal_id.id, 'company_id': company.id,
            })
        if hasattr(self.env['account.move'], '_is_exchange_difference_note_document'):
            notes = self.env['account.move'].search([
                ('id', '>', max_move),
                '|', ('debit_origin_id', 'in', documents.ids), ('reversed_entry_id', 'in', documents.ids),
            ]).filtered(lambda m: m._is_exchange_difference_note_document())
            for note in notes:
                rows.append({
                    'kind': 'note', 'native': note.amount_total_signed, 'foreign': 0.0,
                    'date': note.date, 'journal_id': note.journal_id.id, 'company_id': note.company_id.id,
                })
        return rows


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    @api.model
    def _create_exchange_difference_moves(self, exchange_diff_values_list):
        rows = _preview_rows(self.env.cr)
        if rows is None:
            return super()._create_exchange_difference_moves(exchange_diff_values_list)

        # Vista previa: se recogen los valores en vez de crear los asientos.
        # La cola del diferencial alterno independiente (`_queue_standalone_
        # foreign_exchange_difference`) se vacía aquí, como haría el flujo real.
        pending = getattr(self.env.cr, '_l10n_ve_foreign_exchange_pending', None) or []
        self.env.cr._l10n_ve_foreign_exchange_pending = []
        for exchange_values in exchange_diff_values_list:
            rows.extend(self._l10n_ve_preview_rows_from_exchange_values(exchange_values))
        for descriptor in pending:
            rows.append(descriptor['line']._l10n_ve_preview_row_from_standalone(
                descriptor['amount_foreign'], descriptor['date'],
            ))
        return self.env['account.move']

    @api.model
    def _l10n_ve_preview_rows_from_exchange_values(self, exchange_values):
        """Filas de la vista previa a partir de los valores del asiento de
        diferencial del núcleo (con los montos alternos que ya inyectó
        `_inject_foreign_exchange_amounts`). Se leen las líneas que van a las
        cuentas de ganancia/pérdida: su haber es ganancia."""
        move_values = exchange_values.get('move_values') or {}
        journal = self.env['account.journal'].browse(move_values.get('journal_id'))
        company = journal.company_id or self.env.company
        exchange_accounts = (
            company.income_currency_exchange_account_id | company.expense_currency_exchange_account_id
        ).ids
        native = foreign = 0.0
        for command in move_values.get('line_ids') or []:
            vals = command[2] if len(command) > 2 and isinstance(command[2], dict) else {}
            if vals.get('account_id') not in exchange_accounts:
                continue
            native += (vals.get('credit') or 0.0) - (vals.get('debit') or 0.0)
            foreign += (vals.get('foreign_credit') or 0.0) - (vals.get('foreign_debit') or 0.0)
        if company.currency_id.is_zero(native) and (company.foreign_currency_id or company.currency_id).is_zero(foreign):
            return []
        return [{
            'kind': 'entry',
            'native': native,
            'foreign': foreign,
            'date': move_values.get('date'),
            'journal_id': journal.id,
            'company_id': company.id,
        }]

    def _l10n_ve_preview_row_from_standalone(self, amount_foreign, entry_date):
        """Fila del diferencial solo alterno. Igual que
        `_create_standalone_foreign_exchange_difference_entry`: un monto positivo
        va a la cuenta de pérdida (`_get_exchange_account`)."""
        self.ensure_one()
        company = self.company_id
        return {
            'kind': 'entry',
            'native': 0.0,
            'foreign': -amount_foreign,
            'date': entry_date,
            'journal_id': self._get_exchange_journal(company).id,
            'company_id': company.id,
        }


def _rehearsed_number(record, sequence):
    """The number `record` (an `ir.sequence` or its date range) would give now, without taking it, while a
    rehearsal that may be rolled back is running; None otherwise. Only `standard` sequences need it: their
    `nextval` is not undone by the rollback, while a `no_gap` one is a row update the rollback undoes. Taking
    no number marks the rehearsal so that, if it is kept, it is run again for real and the number is taken
    then. Each call of the same rehearsal gives the next number, so later documents see the real ones."""
    rehearsal = getattr(record.env.cr, REHEARSAL_ATTR, None)
    if rehearsal is None or sequence.implementation != 'standard':
        return None
    record.env['account.move']._l10n_ve_skip_external()
    taken = rehearsal.setdefault('sequence_numbers', {})
    key = (record._name, record.id)
    taken[key] = taken.get(key, -1) + 1
    return sequence.get_next_char(record.number_next_actual + taken[key] * sequence.number_increment)


class IrSequence(models.Model):
    _inherit = 'ir.sequence'

    def _next_do(self):
        name = _rehearsed_number(self, self)
        return super()._next_do() if name is None else name


class IrSequenceDateRange(models.Model):
    _inherit = 'ir.sequence.date_range'

    def _next(self):
        name = _rehearsed_number(self, self.sequence_id)
        return super()._next() if name is None else name
