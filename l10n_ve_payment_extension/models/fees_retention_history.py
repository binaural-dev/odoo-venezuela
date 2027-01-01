from odoo import api, fields, models


class FeesRetentionHistory(models.Model):
    """Subtrahend of a tariff over time, read by the withholdings. Rows always
    carry the tax unit in force on their date, and are read only on screen.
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

    @api.model
    def _follow_tax_units(self, dates):
        """Keep every row from the first of `dates` on with the unit in force on
        its date, after a tax unit was created, edited, moved or deleted.
        """
        if not dates:
            return
        TaxUnit = self.env["tax.unit"]
        for row in self.sudo().search([("date", ">=", min(dates))]):
            unit = TaxUnit._get_for_date(row.date)
            if not unit:
                continue
            tariff = row.tariff_id
            tier = tariff.accumulated_rate_ids.filtered(lambda t: t.name == row.tier)[:1]
            row.write({
                "tax_unit_value": unit.value,
                "tax_unit_date": unit.available_date,
                "currency_id": unit.rate_currency_id.id,
                "amount_subtract": tariff._get_subtrahend_amount(
                    unit.value, row.percentage, tier
                ),
            })
