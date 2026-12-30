from datetime import datetime

import xlsxwriter
from odoo import _, api, models
from odoo.fields import Domain

import logging

_logger = logging.getLogger(__name__)


class WizardAccountingReports(models.TransientModel):
    _inherit = "wizard.accounting.reports"

    def _determinate_resume_retention_books(self, moves):
        retention_resume_lines = []
        retention_moves = moves.filtered(lambda m: bool(m.retention_iva_line_ids.ids))
        credit_notes = retention_moves.filtered(
            lambda m: m.move_type in ["out_refund", "in_refund"]
        )
        retention_moves -= credit_notes

        retention_resume_lines.append(0.0)
        retention_resume_lines.append(
            sum(
                [
                    self._sum_retention_total(
                        move.retention_iva_line_ids.filtered(
                            lambda x: x.retention_id.state == "emitted"
                            and not self._check_future_retention_dates(
                                x.retention_id.date_accounting
                            )
                        )
                    )
                    for move in retention_moves
                ]
            )
        )
        retention_resume_lines.append(0.0)
        retention_resume_lines.append(
            sum(
                [
                    self._sum_retention_total(
                        move.retention_iva_line_ids.filtered(
                            lambda x: x.retention_id.state == "emitted"
                            and not self._check_future_retention_dates(
                                x.retention_id.date_accounting
                            )
                        )
                    )
                    
                    for move in credit_notes
                ]
            )
        )

        return retention_resume_lines

    def _determinate_resume_sale_retention_books(self):
        # Se usa el mismo conjunto de líneas que genera las filas RET del
        # detalle (_search_sale_retention_lines()), en lugar de derivar el
        # total desde `moves`, porque una retención puede pertenecer a una
        # factura de OTRO período (filtrada por date_accounting de la
        # retención, no por la fecha de la factura). Si se sumara a partir
        # de `moves` (que solo trae facturas del período), el total del
        # resumen no cuadraría con el detalle presentado al SENIAT.
        retention_lines = self._search_sale_retention_lines()
        credit_note_lines = retention_lines.filtered(
            lambda line: line.move_id.move_type in ["out_refund", "in_refund"]
        )
        invoice_lines = retention_lines - credit_note_lines

        # No se repite aquí el filtro de state == "emitted" /
        # _check_future_retention_dates que tenía el código de compras: ya
        # está aplicado por _get_retention_domain() al construir
        # retention_lines, por lo que volver a filtrar sería redundante.
        return [
            0.0,
            self._sum_retention_total(invoice_lines),
            0.0,
            self._sum_retention_total(credit_note_lines),
        ]

    def _resume_sale_book_fields(self, moves):
        res_book = super()._resume_sale_book_fields(moves)
        res_book.extend(
            [
                {
                    "name": "Total Retenciones",
                    "format": "number",
                    "values": self._determinate_resume_sale_retention_books(),
                }
            ]
        )

        return res_book

    def _resume_purchase_book_fields(self, moves):
        res_book = super()._resume_purchase_book_fields(moves)
        res_book.extend(
            [
                {
                    "name": "Total Retenciones",
                    "format": "number",
                    "values": self._determinate_resume_retention_books(moves),
                }
            ]
        )
        return res_book

    
    def _get_sale_book_field_groups(self):
        sale_groups = super()._get_sale_book_field_groups()

        retention_fields = [
            {"name": "Fecha Retención", "field": "retention_date", "format": "string", "size": 15},
            {"name": "N° Retención", "field": "retention_number", "format": "string", "size": 15},
            {"name": "IVA retenido", "field": "iva_withheld", "format": "number", "size": 15},
        ]
        
        sale_groups.append({
            'header': 'RETENCIONES', 
            'fields': retention_fields
        })

        return sale_groups
    
    def _fields_purchase_book_line(self, move, taxes):
        fields_purchase_book_line = super()._fields_purchase_book_line(move, taxes)

        retention_data = self.get_retention_iva_values(move.id)
        if fields_purchase_book_line:
            fields_purchase_book_line.update(
                {
                    "retention_date": retention_data.get("date_retention", "00/00/0000"),
                    "retention_number": retention_data.get("number_retention", "--"),
                    "iva_withheld": retention_data.get("iva_retained", 0),
                }
            )

        return fields_purchase_book_line
    
    def _fields_sale_book_line(self, move, taxes):
        fields_sale_book_line = super()._fields_sale_book_line(move, taxes)

        fields_sale_book_line.update(
            {
                "retention_date": "--",
                "retention_number": "--",
                "iva_withheld": 0,
            }
        )

        return fields_sale_book_line

    def _fields_retention_book_line(self, move, retention_line):
        taxes = self._determinate_amount_taxeds(move)
        fields_retention_book_line = self._fields_sale_book_line(move, taxes)

        for group in self._get_sale_book_field_groups():
            for field in group.get("fields", []):
                if (
                    field.get("format") == "number"
                    and field["field"] in fields_retention_book_line
                ):
                    fields_retention_book_line[field["field"]] = 0

        retention = retention_line.retention_id
        fields_retention_book_line.update(
            {
                "document_date": self._format_date(retention.date),
                "move_type": "RET",
                "transaction_type": "04-REG",
                "retention_date": self._format_date(retention.date),
                "retention_number": retention.number or "--",
                "iva_withheld": self._sum_retention_total(retention_line),
            }
        )

        return fields_retention_book_line

    def _search_sale_retention_lines(self):
        retention = self.env["account.retention"]
        domain = self._get_retention_domain()
        retention_ids = retention.search(domain)

        lines = retention_ids.mapped("retention_line_ids").filtered(
            lambda line: line.move_id and line.move_id.state != "cancel"
        )
        # Las filas RET y el total de retenciones del resumen salen de estas
        # líneas, que no pasan por _get_domain(): se segmentan con el mismo hook
        # que usa el libro de compras (p. ej. flujo estándar/operativo).
        allowed_moves = self._filter_retention_moves(lines.mapped("move_id"))
        return lines.filtered(lambda line: line.move_id in allowed_moves)

    def _get_purchase_book_field_groups(self):
        purchase_groups = super()._get_purchase_book_field_groups() 

        retention_fields = [
            {"name": "Fecha Retención", "field": "retention_date", "format": "string", "size": 15},
            {"name": "N° Retención", "field": "retention_number", "format": "string", "size": 15},
            {"name": "IVA retenido", "field": "iva_withheld", "format": "number", "size": 15},
        ]
        
        purchase_groups.append({
            'header': 'RETENCIONES', 
            'fields': retention_fields
        })

        return purchase_groups

    def _get_retention_domain(self):
        is_purchase = self.report == "purchase"
        field_date = "date" if is_purchase else "date_accounting"
        move_type = (
            ["out_invoice", "out_refund"] if not is_purchase else ["in_invoice", "in_refund"]
        )

        domain = [
            (field_date, ">=", self.date_from),
            (field_date, "<=", self.date_to),
            ("type", "in", move_type),
            ("type_retention", "=", "iva"),
            ("state", "=", "emitted"),
            ("company_id", "in", self.report_company_ids.ids),
        ]
        return domain

    def _filter_retention_moves(self, moves):
        """Hook para módulos que segmentan el libro (p.ej. binaural_operative)."""
        return moves

    def search_moves(self):
        res_moves = super().search_moves()

        if self.report != "sale":
            retention = self.env["account.retention"]
            domain = self._get_retention_domain()
            retention_ids = retention.search(domain)
            moves = retention_ids.mapped("retention_line_ids.move_id")
            # Las facturas que entran por su retención no pasan por
            # _get_domain(), donde los módulos que segmentan el libro (p. ej.
            # binaural_operative por flujo estándar/operativo) aplican su
            # filtro. Se pasan por el mismo hook para no saltarse esa segmentación.
            moves = self._filter_retention_moves(moves)
            res_moves |= moves

        return res_moves

    def parse_sale_book_data(self):
        data = super().parse_sale_book_data()
        for move in data:
            date = move.get("accounting_date", False)
            if move.get("vat", "") != "RESUMEN" and (
                not date
                or self._check_future_retention_dates(
                    datetime.strptime(move.get("accounting_date"), "%d/%m/%Y").date()
                )
            ):
                move.update(
                    {
                        "total_sales_iva": 0,
                        "total_sales_not_iva": 0,
                        "amount_reduced_aliquot": 0,
                        "amount_general_aliquot": 0,
                        "tax_base_reduced_aliquot": 0,
                        "tax_base_general_aliquot": 0,
                    }
                )

        for retention_line in self._search_sale_retention_lines():
            move = retention_line.move_id
            if not move:
                continue
            data.append(self._fields_retention_book_line(move, retention_line))

        data.sort(key=self._sale_book_line_sort_key)

        return data

    def _sale_book_line_sort_key(self, line):
        try:
            return datetime.strptime(line.get("document_date", ""), "%d/%m/%Y")
        except (TypeError, ValueError):
            return datetime.max

    def parse_purchase_book_data(self):
        data = super().parse_purchase_book_data()
        for move in data:
            move_date = datetime.strptime(move.get("accounting_date"), "%d/%m/%Y").date()
            if self._check_future_retention_dates(move_date):
                move.update(
                    {
                        "total_purchases_iva": 0,
                        "total_purchases_not_iva": 0,
                        "amount_reduced_aliquot": 0,
                        "amount_general_aliquot": 0,
                        "amount_extend_aliquot": 0,
                        "tax_base_reduced_aliquot": 0,
                        "tax_base_general_aliquot": 0,
                        "tax_base_extend_aliquot": 0,
                    }
                )
            retention_data = self.get_retention_iva_values(move.get("_id"))
            move.update(retention_data)

        return data

    def get_retention_iva_values(self, move_id):
        move = self.env["account.move"].browse(move_id)
        is_purchase = self.report == "purchase"
        ret_lines = (
            move.retention_iva_line_ids.filtered(lambda x: x.retention_id.state == "emitted")
            if move.state == "posted"
            else move.retention_iva_line_ids
        )
        retention = ret_lines.mapped("retention_id")
        ret_vals = {
                    "date_retention": "",
                    "number_retention": "",
                    "iva_retained": 0,
                }

        if not ret_lines:
            return ret_vals
        
        for ret_line in ret_lines:

            if ret_line and self._check_future_retention_dates(ret_line.retention_id.date_accounting):
                continue

            ret_vals["date_retention"] = self._format_date(ret_line.mapped("retention_id").date)
            ret_vals["number_retention"] = move.iva_voucher_number
            ret_vals["iva_retained"] = ret_vals["iva_retained"] + (
                self._sum_retention_total(ret_line)
                if ret_line.move_id.state != "cancel"
                else 0
            )

        return ret_vals

    def _sum_retention_total(self, lines):
        is_check_currency_system = self.currency_system
        
        total = 0.0
        for line in lines:
            if line.move_id.state == "cancel":
                continue
                
            retention = line.retention_id
            if (
                self.report == "purchase"
                and retention
                and self._check_future_retention_dates(retention.date)
            ):
                continue

            if not is_check_currency_system:
                amount = line.foreign_retention_amount
            else:
                amount = line.retention_amount

            if line.move_id and line.move_id.move_type in ["out_refund", "in_refund"]:
                amount *= -1

            total += amount

        return total

    def _check_future_retention_dates(self, cmp_date):
        return cmp_date < self.date_from or cmp_date > self.date_to
