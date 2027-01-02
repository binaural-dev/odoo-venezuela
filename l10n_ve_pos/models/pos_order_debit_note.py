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
    debit_rate = fields.Float(
        string="Tasa de la factura afectada", digits=(16, 15), readonly=True, copy=False
    )
    debit_affected_number = fields.Char(
        string="Factura afectada", readonly=True, copy=False
    )

    def _get_debit_origin_data(self):
        """Check that a debit note can be issued over ``self`` and return the
        data it inherits from its invoice. The debit note is valued at the rate
        of the invoice it affects, not at the one of the day.

        Odoo 20 also links the orders without an invoice to the closing entry
        of their session, which is an ``out_invoice``: that is not an invoice of
        the customer, so those orders are rejected as not invoiced.
        """
        self.ensure_one()
        invoice = self.account_move
        if not invoice or invoice.state != "posted" or self.is_globally_invoiced:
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
            "rate": invoice.foreign_inverse_rate or self.foreign_currency_rate,
            "number": invoice.name,
            "partner_id": invoice.partner_id.id,
        }

    @api.model
    def get_debit_note_data(self, order_id):
        return self.browse(order_id)._get_debit_origin_data()

    @api.model
    def _complete_values_from_session(self, session, values):
        """Take the rate and the affected number of a debit note from its
        origin invoice, never from what the register sends."""
        values = super()._complete_values_from_session(session, values)
        origin = self.browse(values.get("debit_origin_order_id") or [])
        if origin:
            data = origin._get_debit_origin_data()
            values["debit_rate"] = data["rate"]
            values["debit_affected_number"] = data["number"]
            values["foreign_currency_rate"] = data["rate"]
            values["foreign_amount_total"] = (values.get("amount_total") or 0.0) * data["rate"]
        return values

    def write(self, vals):
        """Keep the inherited rate when the register syncs the debit note again."""
        res = super().write(vals)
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

    def _prepare_account_move_line_data_from_base_line(self, base_lines):
        """Write the concept typed by the cashier on the lines of the debit note.

        Odoo 19 named every invoice line after ``full_product_name``; Odoo 20
        only uses the sales description of the product, so the concept would
        not reach the invoice. Lines that keep the name of their product are
        left as core names them.
        """
        to_create = super()._prepare_account_move_line_data_from_base_line(base_lines)
        for entry in to_create:
            line = entry["metadata"].get("line")
            values = entry["account.move.line"]
            if (
                not line
                or not line.order_id.debit_origin_order_id
                or values.get("display_type") != "product"
            ):
                continue
            concept = line.full_product_name
            product = line.product_id
            if concept and concept not in (product.name, product.display_name):
                values["name"] = "\n".join(filter(None, [concept, values.get("name")]))
        return to_create

    def _prepare_invoice_vals(self):
        """Link the debit note to the invoice it affects. ``invoice_date`` is
        the date of the rate, so it is the one of the origin; the document
        itself is dated today."""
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
                "invoice_date": invoice.invoice_date or invoice.invoice_date_display,
                "invoice_date_display": today,
                "date": today,
            }
        )
        vals.update(self.config_id._get_move_foreign_rate_vals(self.debit_rate))
        return vals
