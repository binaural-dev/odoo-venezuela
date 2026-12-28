from odoo import _, fields, models
from odoo.exceptions import UserError

from ..utils import status_message

RESOLVABLE_MODELS = ("account.move", "account.retention", "stock.picking")


class TfhkaIssuedWizard(models.TransientModel):
    _name = "tfhka.issued.wizard"
    _description = "TFHKA Issued Document Wizard"

    res_model = fields.Char(required=True)
    res_id = fields.Integer(required=True)
    document_number = fields.Char(string="Document Number", readonly=True)
    control_number = fields.Char(string="Control Number", required=True)

    def action_confirm(self):
        self.ensure_one()
        if self.res_model not in RESOLVABLE_MODELS:
            raise UserError(_("This document cannot be resolved from here."))
        record = self.env[self.res_model].browse(self.res_id)
        record._tfhka_check_can_register_issued()
        control_number = self.control_number.strip()
        if not control_number:
            raise UserError(_("Enter the control number that The Factory HKA assigned."))
        record._tfhka_register_issued(control_number, record.tfhka_sent_number)
        record.write({
            "tfhka_digitalization_state": "success",
            "tfhka_digitalization_error": False,
            "is_digitalized": True,
            "tfhka_connection_retry_count": 0,
            "tfhka_sent_number": False,
        })
        record.message_post(
            body=status_message(
                _("%(user)s registered this document as issued by TFHKA with control number "
                  "%(control)s. It was not sent again.")
                % {"user": self.env.user.name, "control": control_number},
                "success",
            ),
        )
        return {"type": "ir.actions.act_window_close"}
