import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class AccountJournal(models.Model):
    _inherit = "account.journal"

    series_correlative_sequence_id = fields.Many2one(
        "ir.sequence", string="Series control number", tracking=True
    )

    is_contingency = fields.Boolean(default=False, tracking=True)
    is_debit = fields.Boolean(default=False, tracking=True)

    digital_invoice_provider = fields.Selection(
        selection=[],
        string="Digital Invoice Provider",
        default=lambda self: self._default_digital_invoice_provider(),
        tracking=True,
        help="Digital invoice printer (imprenta digital) that processes the "
        "invoices of this journal. Each printer module adds its own option.",
    )

    @api.model
    def _default_digital_invoice_provider(self):
        """Si hay una sola imprenta instalada, es la del diario; con varias
        (o ninguna) el usuario debe elegirla."""
        options = self._fields["digital_invoice_provider"].get_values(self.env)
        return options[0] if len(options) == 1 else False
