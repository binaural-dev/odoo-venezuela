"""Aviso del diferencial cambiario en los cruces que hoy no abren wizard (TA-88008).

* «Agregar» en la factura: el widget llama a
  `account.move.l10n_ve_assign_outstanding_reviewed` en vez de
  `js_assign_outstanding_line`.
* Conciliación bancaria (enterprise): al elegir apuntes para la línea del
  extracto se llama a `account.bank.statement.line.l10n_ve_set_line_reviewed` en
  vez de `set_line_bank_statement_line`.

Los dos aplican el cruce DE VERDAD (con todo lo que agregan los módulos: IGTF,
cruces de anticipo, notas) dentro de un savepoint:

* sin diferencial, se conserva: queda hecho como siempre;
* con diferencial, se deshace y se abre este wizard con el monto exacto; al
  aplicarlo se cruza otra vez y solo se conserva si sale idéntico; si cambió, se
  vuelve a mostrar sin guardar nada.
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

ACK_KEY = 'l10n_ve_exchange_review_key'


class AccountMove(models.Model):
    _inherit = 'account.move'

    @api.model
    def _l10n_ve_exchange_review_info(self, company, documents, snapshot, shifts, extra_key=''):
        """Lo que se muestra de un cruce ensayado: diferencial, fechas movidas y la llave que
        identifica ese resultado. Devuelve (hay que mostrarlo, info)."""
        summary = self._l10n_ve_exchange_since(company, documents, snapshot)
        has_exchange = self._l10n_ve_exchange_is_recorded(company, summary)
        info = dict(summary, has_exchange=has_exchange, shifts=shifts)
        info['key'] = '%s|%s|%s|%s%s' % (
            summary['native'], summary['foreign'], summary['date'], self._l10n_ve_date_shift_key(shifts), extra_key)
        return has_exchange or bool(shifts), info

    @api.model
    def _l10n_ve_exchange_is_recorded(self, company, summary):
        """True if `summary` ({'native', 'foreign'}) records an exchange difference in either currency."""
        return not company.currency_id.is_zero(summary['native']) or bool(
            company.foreign_currency_id and not company.foreign_currency_id.is_zero(summary['foreign']))

    @api.model
    def _l10n_ve_exchange_since(self, company, documents, snapshot, created=None):
        """Exchange difference recorded since `snapshot` by the crosses that touch `documents` (or the
        moves created since, `created` when already searched), summed as the review shows it. Used for a
        whole cross and for each credit."""
        all_documents = documents | (self._l10n_ve_created_since(snapshot) if created is None else created)
        rows = self._l10n_ve_exchange_rows_since(snapshot, all_documents)
        return self._l10n_ve_exchange_preview_summary({'rows': rows, 'error': False}, company)

    def l10n_ve_assign_outstanding_reviewed(self, line_id):
        self.ensure_one()
        line = self.env['account.move.line'].browse(line_id)
        return self.env['l10n_ve.exchange.review.wizard']._l10n_ve_run_reviewed(
            company=self.company_id,
            run=lambda: self.js_assign_outstanding_line(line_id),
            documents=self | line.move_id,
            values={'move_id': self.id, 'line_id': line_id},
            message=_("Applying this credit will record an exchange difference: %s."),
        )


class AccountBankStatementLine(models.Model):
    _inherit = 'account.bank.statement.line'

    def l10n_ve_set_line_reviewed(self, move_lines_ids):
        self.ensure_one()
        lines = self.env['account.move.line'].browse(move_lines_ids)
        return self.env['l10n_ve.exchange.review.wizard']._l10n_ve_run_reviewed(
            company=self.company_id,
            run=lambda: self.set_line_bank_statement_line(move_lines_ids),
            documents=self.move_id | lines.move_id,
            values={'st_line_id': self.id, 'move_line_ids': [fields.Command.set(lines.ids)]},
            message=_("Matching this bank transaction will record an exchange difference: %s."),
        )


class ExchangeReviewMixin(models.AbstractModel):
    """What is shown of a rehearsed cross before saving it: the exchange difference, the document
    and journal that record it and the moved posting dates. The review of the invoice's cross and
    «Conciliar» from Journal Items show the same."""
    _name = 'l10n_ve.exchange.review.mixin'
    _description = "Exchange difference shown before saving a cross"

    company_id = fields.Many2one('res.company', readonly=True)
    company_currency_id = fields.Many2one(related='company_id.currency_id')
    alternate_currency_id = fields.Many2one(related='company_id.foreign_currency_id')
    key = fields.Char(readonly=True)
    changed = fields.Boolean(readonly=True)
    native = fields.Monetary(
        string="Exchange difference (company currency)", currency_field='company_currency_id', readonly=True)
    foreign = fields.Monetary(
        string="Exchange difference (alternate currency)", currency_field='alternate_currency_id', readonly=True)
    date = fields.Date(string="Entry date", readonly=True)
    journal_id = fields.Many2one('account.journal', string="Journal", readonly=True)
    document = fields.Char(string="Document", readonly=True)
    message = fields.Char(readonly=True)
    date_message = fields.Text(string="Moved posting dates", readonly=True)
    acknowledged = fields.Boolean(string="I have reviewed the exchange difference and the posting dates")

    @api.model
    def _l10n_ve_review_shown_values(self, company, info, message):
        """The values shown for a rehearsed cross (`_l10n_ve_exchange_review_info`)."""
        Move = self.env['account.move']
        return {
            'key': info['key'],
            'native': info['native'],
            'foreign': info['foreign'],
            'date': info['date'],
            'journal_id': info['journal_id'],
            'document': self._l10n_ve_exchange_document_label(info),
            'message': Move._l10n_ve_exchange_review_message(message, info, company) if info['has_exchange'] else False,
            'date_message': Move._l10n_ve_date_shift_text(info['shifts']) or False,
        }


    @api.model
    def _l10n_ve_exchange_document_label(self, summary):
        """What records the exchange difference of `summary`: a debit/credit note or a journal entry."""
        return _("Debit/credit note") if summary['has_note'] else _("Journal entry")


class ExchangeReviewWizard(models.TransientModel):
    _name = 'l10n_ve.exchange.review.wizard'
    _inherit = 'l10n_ve.exchange.review.mixin'
    _description = "Review the exchange difference before applying a credit"

    move_id = fields.Many2one('account.move', readonly=True)
    line_id = fields.Many2one('account.move.line', readonly=True)
    st_line_id = fields.Many2one('account.bank.statement.line', readonly=True)
    move_line_ids = fields.Many2many('account.move.line', 'l10n_ve_exchange_review_aml_rel', readonly=True)

    @api.model
    def _l10n_ve_run_reviewed(self, company, run, documents, values, message):
        """Hace `run()` de verdad; lo conserva si no hay diferencial o si es el ya
        confirmado (`ACK_KEY` en el contexto); si no, lo deshace y abre el wizard."""
        Move = self.env['account.move']
        acknowledged_key = self.env.context.get(ACK_KEY)
        snapshot = Move._l10n_ve_exchange_snapshot()

        def review(_result, shifts):
            needed, info = Move._l10n_ve_exchange_review_info(company, documents, snapshot, shifts)
            return (not needed or info['key'] == acknowledged_key), info

        kept, result, info = Move._l10n_ve_exchange_attempt(run, review, documents=documents)
        if kept:
            return result
        wizard = self.create(dict(
            values,
            company_id=company.id,
            changed=bool(acknowledged_key) and acknowledged_key != info['key'],
            **self._l10n_ve_review_shown_values(company, info, message),
        ))
        return {
            'type': 'ir.actions.act_window',
            'name': _("Review before applying"),
            'res_model': wizard._name,
            'res_id': wizard.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
        }

    def action_apply(self):
        self.ensure_one()
        if not self.acknowledged:
            raise UserError(_(
                "Confirm that you have reviewed the exchange difference and the posting dates before applying."))
        if self.st_line_id:
            result = self.st_line_id.with_context(**{ACK_KEY: self.key}).l10n_ve_set_line_reviewed(
                self.move_line_ids.ids)
        else:
            result = self.move_id.with_context(**{ACK_KEY: self.key}).l10n_ve_assign_outstanding_reviewed(
                self.line_id.id)
        if isinstance(result, dict) and result.get('res_model') == self._name:
            return result  # cambió desde que se mostró: se vuelve a mostrar
        return {'type': 'ir.actions.act_window_close'}
