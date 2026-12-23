from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    pos_use_debit_note = fields.Boolean(
        related="pos_config_id.use_debit_note", readonly=False
    )
    pos_debit_note_journal_id = fields.Many2one(
        related="pos_config_id.debit_note_journal_id", readonly=False
    )
    pos_debit_note_product_id = fields.Many2one(
        related="pos_config_id.debit_note_product_id", readonly=False
    )
