import json

from odoo import _, models, fields
from odoo.exceptions import UserError

from ..services.tfhka_dispatch_guide_service import DOCUMENT_TYPE


class StockPicking(models.Model):
    _inherit = ['stock.picking', 'tfhka.digitalization.mixin']

    is_digitalized = fields.Boolean(string="Digitized", default=False, copy=False, tracking=True)
    show_digital_dispatch_guide = fields.Boolean(string="Show Digital Dispatch Guide", compute="_compute_visibility_button", copy=False)
    control_number_tfhka = fields.Char(string="Control Number", copy=False)

    def button_validate(self):
        res = super(StockPicking, self).button_validate()
        for record in self:
            if record.state == 'done' and record.company_id.dispatch_guide_digital_tfhka and not record.is_digitalized and record.is_dispatch_guide and record.picking_type_id.code != "incoming":
                record._tfhka_enqueue_digitalization()
        return res

    def generate_document_digital(self):
        return self.env["tfhka.dispatch.guide.service"].send_document(self)

    def _tfhka_reconcile_success_from_log(self, log_entry):
        """See ``tfhka.digitalization.mixin._tfhka_recover_stuck_processing``.
        No document number needs to be read back here -- the dispatch guide
        service's success bookkeeping doesn't depend on it."""
        self.ensure_one()
        response = json.loads(log_entry.response_payload)
        self.env["tfhka.dispatch.guide.service"]._register_success(self, response)

    def _tfhka_document_identity(self):
        return DOCUMENT_TYPE, ""

    def action_cancel(self):
        self._tfhka_leave_queue()
        return super().action_cancel()

    def _tfhka_register_issued(self, control_number, document_number):
        self.ensure_one()
        # La guía toma su número de la secuencia al registrarse: si ya no
        # coincide con el emitido, quedaría registrada con otro número.
        sequence = self.env["ir.sequence"].sudo().search(
            [("code", "=", "guide.number"), ("company_id", "=", self.company_id.id)]
        )
        if str(sequence.number_next_actual) != str(document_number):
            raise UserError(
                _("Set the next dispatch guide number to %s before registering this document.")
                % document_number
            )
        self.env["tfhka.dispatch.guide.service"]._register_success(
            self, {"resultado": {"numeroControl": control_number}}
        )

    def _compute_visibility_button(self):
        for record in self:
            record.show_digital_dispatch_guide = True
            if record.company_id.dispatch_guide_digital_tfhka:
                record.show_digital_dispatch_guide = False

    def _set_guide_number(self):
        for picking in self:
            if picking.dispatch_guide_controls:
                if not picking.company_id.dispatch_guide_digital_tfhka:
                    picking.guide_number = picking.get_sequence_guide_num()
                elif picking.is_digitalized:
                    picking.guide_number = picking.get_sequence_guide_num()
