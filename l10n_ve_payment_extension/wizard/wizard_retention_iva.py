from dateutil.relativedelta import relativedelta
from odoo import api, fields, models, _
from odoo.exceptions import UserError
from datetime import date


class TxtWizard(models.TransientModel):
    _name = "wizard.retention.iva"
    _description = "File IVA taxes with the SENIAT"

    date_start = fields.Date(default=lambda self: fields.Date.context_today(self).replace(day=1))
    date_end = fields.Date(default=lambda self: fields.Date.context_today(self).replace(day=1) + relativedelta(months=1, days=-1))

    @api.model
    def _get_retention_iva_domain(self, date_start, date_end, company_id):
        """Dominio único de los comprobantes de IVA del TXT del SENIAT.

        Lo usan el asistente (validación) y el controlador (descarga) para que
        el conteo y el archivo no difieran. Incluye facturas y notas de crédito
        de proveedor.
        """
        return [
            ("date", ">=", date_start),
            ("date", "<=", date_end),
            ("state", "=", "emitted"),
            ("type_retention", "=", "iva"),
            ("type", "in", ("in_invoice", "in_refund")),
            ("company_id", "=", company_id),
        ]

    def generate_txt(self):
        company_id = self.env.company.id
        if not (self.date_start and self.date_end):
            raise UserError(_("You must enter a start and end date"))
        if not self.env.company.vat:
            raise UserError(_("No VAT number for company %s" % self.env.company.name))
        retention_count = self.env["account.retention"].search_count(
            self._get_retention_iva_domain(self.date_start, self.date_end, company_id)
        )
        if retention_count == 0:
            raise UserError(_("No retentions found for the selected period"))

        url = "/web/binary/download_retention_iva_txt?&date_start=%s&date_end=%s&company_id=%s" % (
            self.date_start,
            self.date_end,
            str(company_id),
        )
        return {"type": "ir.actions.act_url", "url": url, "target": "self"}

    def _retention_iva(self, retentions):
        document_types = {
            "in_invoice": "01",
            "in_debit": "02",
            "in_refund": "03",
        }

        data = []
        for line in retentions.mapped("retention_line_ids"):
            line_data = {}
            line_data["RIF del agente de retención"] = (
                (line.retention_id.company_id.partner_id.prefix_vat or "")
                + (line.retention_id.company_id.partner_id.vat or "")
            )
            line_data["Período impositivo"] = line.retention_id.date.strftime("%Y%m")
            line_data["Fecha de factura"] = line.move_id.invoice_date_display.strftime("%Y-%m-%d")
            line_data["Tipo de operación"] = "C"
            
            if line.move_id._is_debit_note():
                line_data["Tipo de documento"] = document_types["in_debit"]
                line_data["Número del documento afectado"] = line.move_id.debit_origin_id.name or "0"
            else:
                line_data["Tipo de documento"] = document_types[line.move_id.move_type]
                line_data["Número del documento afectado"] = line.move_id.reversed_entry_id.name or "0"
            
            line_data["RIF de proveedor"] = (
                line.retention_id.partner_id.prefix_vat + line.retention_id.partner_id.vat
            )
            line_data["Número de documento"] = line.move_id.name
            line_data["Número de control"] = line.move_id.correlative or ""
            line_data["Número de comprobante de retención"] = (
                int(line.retention_id.number) if line.retention_id.number else 0
            )
            line_data["Alícuota"] = line.aliquot
            exempt_lines = line.move_id.invoice_line_ids.filtered(
                lambda l: not any(l.tax_ids.mapped("amount"))
            )
            if not line.retention_id.base_currency_is_vef:
                exempt_amount = sum(exempt_lines.mapped("foreign_subtotal"))

                line_data["Monto total del documento"] = (
                    line.foreign_invoice_amount + line.foreign_iva_amount + exempt_amount
                )
                line_data["Base imponible"] = line.foreign_invoice_amount
                line_data["Monto del Iva Retenido"] = line.foreign_retention_amount
                line_data["Monto exento del IVA"] = exempt_amount
            else:
                # En moneda de la compañía (Bs): price_subtotal está en la moneda de la
                # factura y en una factura en $ dejaba el exento en dólares.
                exempt_amount = abs(sum(exempt_lines.mapped("balance")))
                line_data["Monto total del documento"] = (
                    line.invoice_amount + line.iva_amount + exempt_amount
                )
                line_data["Base imponible"] = line.invoice_amount
                line_data["Monto del Iva Retenido"] = line.retention_amount
                line_data["Monto exento del IVA"] = exempt_amount
            line_data["Número de Expediente"] = "0"
            data.append(line_data)
        return data
