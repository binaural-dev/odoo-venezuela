from odoo import api, fields, models
from odoo.exceptions import ValidationError


class DonationReportWizard(models.TransientModel):
    """Asks the period of the PDF «Donations summary of the period»."""

    _name = "l10n_ve_donation.report.wizard"
    _description = "Donations Summary Wizard"

    company_id = fields.Many2one("res.company", default=lambda self: self.env.company, required=True)
    date_from = fields.Date(
        string="From", required=True,
        default=lambda self: fields.Date.context_today(self).replace(day=1),
    )
    date_to = fields.Date(
        string="To", required=True,
        default=lambda self: fields.Date.end_of(fields.Date.context_today(self), "month"),
    )

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        for wizard in self:
            if wizard.date_from > wizard.date_to:
                raise ValidationError(self.env._("The start date cannot be after the end date."))

    def action_print(self):
        self.ensure_one()
        action = self.env.ref("l10n_ve_donation.action_report_donation_summary").report_action(self)
        return {**action, "close_on_report_download": True}
