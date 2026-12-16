from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    closing_result_account_id = fields.Many2one(
        related="company_id.closing_result_account_id",
        readonly=False,
    )
