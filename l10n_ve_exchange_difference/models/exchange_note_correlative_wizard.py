"""Asignar el número de control a las notas de diferencial de proveedor (TA-89944).

Se abre desde el aviso de la factura de origen (todas sus notas pendientes) o desde
el botón de la propia nota. Al asignarlo, el aviso y el botón desaparecen.
"""
from odoo import _, fields, models
from odoo.exceptions import UserError


class ExchangeNoteCorrelativeWizard(models.TransientModel):
    _name = 'l10n_ve.exchange.note.correlative.wizard'
    _description = 'Assign control number to exchange difference notes'

    line_ids = fields.One2many('l10n_ve.exchange.note.correlative.wizard.line', 'wizard_id')

    def action_assign(self):
        self.ensure_one()
        lines = self.line_ids.filtered(lambda line: (line.correlative or '').strip())
        if not lines:
            raise UserError(_("Enter the control number of at least one note."))
        for line in lines:
            line.note_id._l10n_ve_exchange_set_correlative(line.correlative)
        return {'type': 'ir.actions.act_window_close'}


class ExchangeNoteCorrelativeWizardLine(models.TransientModel):
    _name = 'l10n_ve.exchange.note.correlative.wizard.line'
    _description = 'Exchange difference note pending its control number'

    wizard_id = fields.Many2one('l10n_ve.exchange.note.correlative.wizard', required=True, ondelete='cascade')
    note_id = fields.Many2one('account.move', string="Note", required=True, readonly=True, ondelete='cascade')
    move_type = fields.Selection(related='note_id.move_type')
    invoice_date = fields.Date(related='note_id.invoice_date', string="Date")
    amount_total = fields.Monetary(related='note_id.amount_total', currency_field='currency_id')
    currency_id = fields.Many2one(related='note_id.currency_id')
    correlative = fields.Char(string="Control number")
