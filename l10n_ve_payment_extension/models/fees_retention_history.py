from odoo import fields, models


class FeesRetentionHistory(models.Model):
    """Subtrahend of a tariff over time. Rows are only added: the values are
    copied, so later changes of the tariff or the tax unit do not rewrite them.
    """

    _name = "fees.retention.history"
    _description = "Subtrahend History"
    _order = "date desc, id desc"

    tariff_id = fields.Many2one(
        "fees.retention", string="Tariff", required=True, readonly=True,
        index=True, ondelete="cascade",
    )
    date = fields.Date(string="Applies From", required=True, readonly=True)
    tax_unit_value = fields.Float(string="Tax Unit Value", digits=(16, 4), readonly=True)
    tax_unit_date = fields.Date(string="Tax Unit Date", readonly=True)
    currency_id = fields.Many2one("res.currency", string="Rate Currency", readonly=True)
    tier = fields.Char(string="Tier", readonly=True)
    percentage = fields.Float(string="Fees percentage", readonly=True)
    amount_subtract = fields.Float(string="Subtrahend (Bs)", digits=(16, 2), readonly=True)
