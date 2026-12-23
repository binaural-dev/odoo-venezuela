from odoo import models

class MoveActionPostAlertWizard(models.TransientModel):
    _inherit = 'move.action.post.alert.wizard'

    def action_confirm(self):
        res = super(MoveActionPostAlertWizard, self).action_confirm()

        if self.move_id and self.move_id.company_id.invoice_digital_tfhka:
            self.move_id._tfhka_enqueue_eligible_for_digitalization()

        return res

