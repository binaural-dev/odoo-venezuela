from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class PosOrder(models.Model):
    _inherit = "pos.order"

    debit_origin_order_id = fields.Many2one(
        "pos.order",
        string="Orden afectada",
        readonly=True,
        index="btree_not_null",
        copy=False,
    )
    # Se guardan en la ND para que el PdV los tenga sin cargar la factura origen.
    debit_rate = fields.Float(
        string="Tasa de la factura afectada", digits=(16, 15), readonly=True, copy=False
    )
    debit_affected_number = fields.Char(
        string="Factura afectada", readonly=True, copy=False
    )

    def _get_debit_origin_data(self):
        """Valida que se pueda emitir una nota de débito sobre ``self`` y
        devuelve los datos que la ND hereda de su factura."""
        self.ensure_one()
        invoice = self.account_move
        if not invoice or invoice.state != "posted":
            raise UserError(_("La orden %s no tiene una factura publicada.", self.name))
        if (
            invoice.move_type != "out_invoice"
            or invoice.debit_origin_id
            or self.debit_origin_order_id
        ):
            raise UserError(
                _("No se puede emitir una nota de débito sobre una nota de crédito o de débito.")
            )
        return {
            # La ND se valora a la tasa de la factura que afecta, no a la del día.
            "rate": invoice.foreign_inverse_rate or self.foreign_currency_rate,
            "number": invoice.name,
            "partner_id": invoice.partner_id.id,
        }

    @api.model
    def get_debit_note_data(self, order_id):
        return self.browse(order_id)._get_debit_origin_data()

    @api.model
    def _complete_values_from_session(self, session, values):
        values = super()._complete_values_from_session(session, values)
        origin = self.browse(values.get("debit_origin_order_id") or [])
        if origin:
            # El servidor manda: no se confía en la tasa que envíe el PdV.
            data = origin._get_debit_origin_data()
            values["debit_rate"] = data["rate"]
            values["debit_affected_number"] = data["number"]
            values["foreign_currency_rate"] = data["rate"]
            values["foreign_amount_total"] = (values.get("amount_total") or 0.0) * data["rate"]
        return values

    def write(self, vals):
        res = super().write(vals)
        # Una re-sincronización de la ND no puede cambiar la tasa heredada.
        if "foreign_currency_rate" in vals:
            for order in self.filtered("debit_origin_order_id"):
                if order.foreign_currency_rate != order.debit_rate:
                    order.foreign_currency_rate = order.debit_rate
        return res

    @api.constrains("debit_origin_order_id", "lines", "partner_id")
    def _check_debit_note(self):
        for order in self.filtered("debit_origin_order_id"):
            origin = order.debit_origin_order_id
            if not order.config_id.use_debit_note:
                raise ValidationError(_("Este punto de venta no usa notas de débito."))
            if order.company_id != origin.company_id:
                raise ValidationError(_("La nota de débito debe ser de la misma compañía que la factura."))
            if order.partner_id != origin.account_move.partner_id:
                raise ValidationError(_("La nota de débito debe ser del mismo cliente que la factura."))
            if any(line.qty <= 0 or line.price_unit <= 0 for line in order.lines):
                raise ValidationError(_("Las líneas de una nota de débito deben ser mayores a cero."))

    def _prepare_invoice_vals(self):
        vals = super()._prepare_invoice_vals()
        origin = self.debit_origin_order_id
        if not origin:
            return vals
        journal = self.config_id.debit_note_journal_id
        if not journal:
            raise UserError(_("Configure el diario de notas de débito del punto de venta."))
        invoice = origin.account_move
        today = fields.Date.context_today(self)
        vals.update(
            {
                "debit_origin_id": invoice.id,
                "journal_id": journal.id,
                # invoice_date es la fecha de la tasa; la del documento es hoy.
                "invoice_date": invoice.invoice_date or invoice.invoice_date_display,
                "invoice_date_display": today,
                "date": today,
            }
        )
        vals.update(self.config_id._get_move_foreign_rate_vals(self.debit_rate))
        return vals
