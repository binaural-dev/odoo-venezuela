from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    closing_result_account_id = fields.Many2one(
        comodel_name="account.account",
        string="Closing Result Account",
        domain="[('account_type', '=', 'equity_unaffected'),"
        " ('company_ids', 'parent_of', id)]",
        help="Default account that receives the profit or loss of the period "
        "in the automatic fiscal year closing.",
    )
