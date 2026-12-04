from odoo import fields, models


class AccountFiscalyearClosingResetWizard(models.TransientModel):
    _name = "account.fiscalyear.closing.reset.wizard"
    _description = "Reset Fiscal Year Closing to Draft"

    closing_id = fields.Many2one(
        comodel_name="account.fiscalyear.closing",
        string="Closing",
        required=True,
        readonly=True,
        ondelete="cascade",
    )
    reason = fields.Text(required=True)

    def action_confirm(self):
        self.ensure_one()
        self.closing_id.action_reset_to_draft(self.reason)
        return {"type": "ir.actions.act_window_close"}
