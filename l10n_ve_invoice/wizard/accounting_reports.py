import logging
from datetime import datetime
from io import BytesIO

import xlsxwriter
from dateutil.relativedelta import relativedelta
from odoo import api, fields, models, _
from odoo.exceptions import UserError
from odoo.tools.misc import formatLang
from xlsxwriter import utility
import re

_logger = logging.getLogger(__name__)
INIT_LINES = 7


class WizardAccountingReportsBinauralInvoice(models.TransientModel):
    _name = "wizard.accounting.reports"
    _description = "Wizard para generar reportes de libro de compra y ventas"
    _check_company_auto = True

    def _default_check_currency_system(self):
        is_system_currency_bs = self.env.company.currency_id.name == "VEF"
        return is_system_currency_bs

    def _default_date_to(self):
        current_day = fields.Date.today()
        return current_day

    def _default_date_from(self):
        current_day = self._default_date_to()
        final_day_month = relativedelta(months=-1)
        increment_date = current_day + final_day_month
        return increment_date

    def _default_company_id(self):
        company_id = self.env.company.id
        return company_id

    report = fields.Selection(
        [("purchase", "Book Purchase"), ("sale", "Sale Book")],
        required=True,
    )

    date_from = fields.Date(string="Date Start", required=True, default=_default_date_from)

    date_to = fields.Date(
        string="Date End",
        required=True,
        default=_default_date_to,
    )

    company_id = fields.Many2one("res.company", default=_default_company_id)

    def _default_branch_scope(self):
        return "all" if self._get_same_vat_branches(self.env.company) else "main"

    has_branches = fields.Boolean(
        string="Has branches",
        compute="_compute_has_branches",
    )
    branch_scope = fields.Selection(
        [
            ("all", "Consolidated (main company and branches)"),
            ("main", "Main company only (excluding branches)"),
            ("branch", "A specific branch"),
        ],
        string="Scope",
        required=True,
        default=_default_branch_scope,
        help="Companies whose documents are included in the book. Branches are "
        "only considered when they share the RIF of the main company.",
    )
    branch_company_id = fields.Many2one(
        "res.company",
        string="Branch",
        domain="[('parent_id', 'child_of', company_id), ('id', '!=', company_id)]",
    )
    report_company_ids = fields.Many2many(
        "res.company",
        string="Companies in the report",
        compute="_compute_report_company_ids",
        # The branches in the book need not be ticked in the company switcher:
        # without sudo, assigning them raises an AccessError on res.company.
        compute_sudo=True,
    )

    @api.model
    def _get_same_vat_branches(self, company):
        """Branches (descendants) of ``company`` that share its RIF.

        A branch without its own RIF is the same taxpayer as its parent.
        """
        company = company.sudo()
        descendants = self.env["res.company"].sudo().search(
            [("id", "child_of", company.id), ("id", "!=", company.id)]
        )
        vat = (company.vat or "").replace("-", "").replace(" ", "").upper()
        return descendants.filtered(
            lambda c: not c.vat or c.vat.replace("-", "").replace(" ", "").upper() == vat
        )

    @api.depends("company_id")
    def _compute_has_branches(self):
        for wizard in self:
            wizard.has_branches = bool(
                wizard.company_id and self._get_same_vat_branches(wizard.company_id)
            )

    @api.depends("company_id", "branch_scope", "branch_company_id")
    def _compute_report_company_ids(self):
        for wizard in self:
            company = wizard.company_id
            if not company:
                wizard.report_company_ids = False
                continue
            # Only the companies the user can actually access: the book can
            # be generated with a superuser environment (download controller).
            user = wizard.create_uid or self.env.user
            wizard.report_company_ids = wizard._get_scope_companies() & user.sudo().company_ids

    def _get_scope_companies(self):
        """Companies the selected scope asks for, whether or not the user can
        access them."""
        self.ensure_one()
        company = self.company_id
        scope = self.branch_scope if self.has_branches else "main"
        if scope == "all":
            return company | self._get_same_vat_branches(company)
        if scope == "branch" and self.branch_company_id:
            return self.branch_company_id
        return company

    def _check_report_companies_access(self):
        """A book missing a company the user cannot access would be filed as
        complete, so it is not generated."""
        self.ensure_one()
        missing = self._get_scope_companies().sudo() - self.env.user.sudo().company_ids
        if missing:
            raise UserError(
                _(
                    "The book cannot be generated because you do not have access to: %s",
                    ", ".join(missing.mapped("name")),
                )
            )

    @api.constrains("branch_scope", "branch_company_id", "company_id")
    def _check_branch_company(self):
        for wizard in self:
            if wizard.branch_scope != "branch":
                continue
            if not wizard.branch_company_id:
                raise UserError(_("Select the branch to generate the book for."))
            if wizard.branch_company_id not in self._get_same_vat_branches(wizard.company_id):
                raise UserError(
                    _("The branch must belong to the company and share its RIF.")
                )

    def _get_header_company(self):
        """Company printed in the header of the book.

        The main company for the consolidated book, the branch itself when the
        book is for one branch only.
        """
        self.ensure_one()
        if self.has_branches and self.branch_scope == "branch" and self.branch_company_id:
            return self.branch_company_id
        return self.company_id

    def _default_currency_system(self):
        return True if self.env.company.currency_id.id == self.env.ref("base.VEF").id else False

    show_field_currency_system = fields.Boolean(string="Report in currency system", default=_default_check_currency_system)

    def _default_currency_system(self):
        return True if self.env.company.currency_id.id == self.env.ref("base.VEF").id else False

    show_field_currency_system = fields.Boolean(string="Report in currency system", default=_default_check_currency_system)

    currency_system = fields.Boolean(string="Report in currency system", default=_default_currency_system)

    def _fields_sale_book_line(self, move, taxes):
        if not move.invoice_date_display:
            raise UserError(_("Check the move %s does not have an invoice date and its id is %s", move.name, move.id))

        total_sales_val = taxes.get("amount_taxed", 0) if move.state == 'posted' else 0.0
        exempt_val = taxes.get("tax_base_exempt_aliquot", 0)

        values =  {
            "_id": move.id,
            "document_date": self._format_date(move.invoice_date_display),
            "accounting_date": self._format_date(move.date),
            "vat": move.vat or '--',
            "partner_name": move.invoice_partner_display_name,
            "move_type": self._determinate_type_for_move(move),
            "invoice_number": move.name if self._determinate_type_for_move(move) == "FAC" else "--",
            "credit_note_number": move.name if self._determinate_type_for_move(move) == "NC" else "--",
            "debit_note_number": move.name if self._determinate_type_for_move(move) == "ND" else "--",
            "transaction_type": self._determinate_transaction_type(move),
            "number_invoice_affected": (
                move.debit_origin_id.name
                if move._is_debit_note()
                else move.reversed_entry_id.name or "--"
            ),
            "correlative": move.correlative or '--',
            "reduced_aliquot": 0.08,
            "general_aliquot": 0.16,
            "extend_aliquot": 0.31,
            
            "total_sales": total_sales_val ,
            "total_sales_iva": (total_sales_val - exempt_val),
            "total_sales_not_iva": exempt_val,
            
            "amount_reduced_aliquot": taxes.get("amount_reduced_aliquot", 0) ,
            "amount_general_aliquot": taxes.get("amount_general_aliquot", 0) ,
            "amount_extend_aliquot": taxes.get("amount_extend_aliquot", 0) ,
            
            "tax_base_reduced_aliquot": taxes.get("tax_base_reduced_aliquot", 0) ,
            "tax_base_general_aliquot": taxes.get("tax_base_general_aliquot", 0),
            "tax_base_extend_aliquot": taxes.get("tax_base_extend_aliquot", 0) ,
        }
        return values

    def _fields_purchase_book_line(self, move, taxes):
        if not move.invoice_date_display:
            raise UserError(_("Check the move %s does not have an invoice date and its id is %s", move.name, move.id))


        if move.journal_id.is_purchase_international :
            tax_keys_to_check = [
            
                "amount_reduced_aliquot_international", "amount_general_aliquot_international", "amount_extend_aliquot_international",
                "tax_base_reduced_aliquot_international", "tax_base_general_aliquot_international", "tax_base_extend_aliquot_international",
                "international_tax_base_exempt_aliquot", "international_amount_taxed"
            ]

            total_tax_value = sum(taxes.get(key, 0) for key in tax_keys_to_check)
            if total_tax_value == 0:
                return None
    

        amount_taxed = taxes.get("amount_taxed", 0) + taxes.get("international_amount_taxed", 0)
        tax_base_exempt_aliquot = taxes.get("tax_base_exempt_aliquot", 0) + taxes.get("international_tax_base_exempt_aliquot", 0)

        fields_purchase_book_line = {
            "_id": move.id,
            "document_date": self._format_date(move.invoice_date_display),
            "accounting_date": self._format_date(move.date),
            "vat": move.vat,
            "partner_name": move.invoice_partner_display_name,
            "move_type": self._determinate_type_for_move(move),
            "invoice_number": move.name if self._determinate_type_for_move(move) == "FAC" else "",
            "credit_note_number": move.name if self._determinate_type_for_move(move) == "NC" else "",
            "debit_note_number": move.name if self._determinate_type_for_move(move) == "ND" else "",
            "transaction_type": self._determinate_transaction_type(move),
            "number_invoice_affected": move.debit_origin_id.name if move._is_debit_note() else move.reversed_entry_id.name or "--",
            "correlative": (move.correlative or "") if not move.declaration_unique_of_customs else "-",
            "reduced_aliquot": 0.08,
            "extend_aliquot": 0.31,
            "general_aliquot": 0.16,
            "total_purchases": amount_taxed,
            "total_purchases_iva": (amount_taxed or 0) - (tax_base_exempt_aliquot or 0),    
            "total_purchases_not_iva": tax_base_exempt_aliquot ,
            "amount_reduced_aliquot": taxes.get("amount_reduced_aliquot",0) ,    
            "amount_general_aliquot": taxes.get("amount_general_aliquot",0) ,    
            "amount_extend_aliquot": taxes.get("amount_extend_aliquot",0) ,    
            "tax_base_reduced_aliquot": taxes.get("tax_base_reduced_aliquot",0) ,    
            "tax_base_general_aliquot": taxes.get("tax_base_general_aliquot",0) ,    
            "tax_base_extend_aliquot": taxes.get("tax_base_extend_aliquot",0) ,    
        }

        fields_purchase_book_line.update(
            {   
                "total_purchases_international": taxes.get("international_amount_taxed", 0),
                "total_purchases_iva_international": taxes.get("international_amount_taxed", 0) - (taxes.get("international_tax_base_exempt_aliquot",0) ),    
                "total_purchases_not_iva_international": taxes.get("international_tax_base_exempt_aliquot",0) ,    
                "amount_reduced_aliquot_international": taxes.get("amount_reduced_aliquot_international",0) ,    
                "amount_general_aliquot_international": taxes.get("amount_general_aliquot_international",0) ,    
                "amount_extend_aliquot_international": taxes.get("amount_extend_aliquot_international",0) ,    
                "tax_base_reduced_aliquot_international": taxes.get("tax_base_reduced_aliquot_international",0) ,    
                "tax_base_general_aliquot_international": taxes.get("tax_base_general_aliquot_international",0) ,    
                "tax_base_extend_aliquot_international": taxes.get("tax_base_extend_aliquot_international",0) ,    
                "declaration_unique_of_customs": move.declaration_unique_of_customs or "-",
                "amount_import_international": taxes.get("amount_import_international", 0),
                "import_file_number_purchase_international": move.import_file_number_purchase_international or "--",
            }
        )

        fields_purchase_book_line.update(
            {
                "reduced_aliquot_no_deductible": 0.08,
                "extend_aliquot_no_deductible": 0.31,
                "general_aliquot_no_deductible": 0.16,
                "amount_reduced_aliquot_no_deductible": taxes.get("amount_reduced_aliquot_no_deductible",0) ,    
                "amount_general_aliquot_no_deductible": taxes.get("amount_general_aliquot_no_deductible",0) ,    
                "amount_extend_aliquot_no_deductible": taxes.get("amount_extend_aliquot_no_deductible",0) ,    
                "tax_base_reduced_aliquot_no_deductible": taxes.get("tax_base_reduced_aliquot_no_deductible",0) ,    
                "tax_base_general_aliquot_no_deductible": taxes.get("tax_base_general_aliquot_no_deductible",0) ,    
                "tax_base_extend_aliquot_no_deductible": taxes.get("tax_base_extend_aliquot_no_deductible",0) ,    
            }
        )
        return fields_purchase_book_line

    def parse_sale_book_data(self):
        sale_book_lines = []
        moves = self.search_moves()
        
        for move in moves:
            taxes = self._determinate_amount_taxeds(move)
            sale_book_line = self._fields_sale_book_line(move, taxes)
            sale_book_lines.append(sale_book_line)
        return sale_book_lines

    def parse_purchase_book_data(self):
        purchase_book_lines = []
        moves = self.search_moves()

        for move in moves:
            taxes = self._determinate_amount_taxeds(move)
            purchase_book_line = self._fields_purchase_book_line(move, taxes)
            if purchase_book_line:
                purchase_book_lines.append(purchase_book_line)

        return purchase_book_lines

    def _determinate_resume_books(self, moves, tax_type=None):
        resume_lines = []

        def check_future_dates(move):
            if move.date < self.date_from or move.date > self.date_to:
                return False
            return True

        def filter_credit_notes(move):
            types = ["out_refund", "in_refund"]
            return move.move_type in types

        moves = moves.filtered(check_future_dates)
        credit_notes = moves.filtered(filter_credit_notes)
        moves -= credit_notes

        if tax_type == "exempt_aliquot":
            resume_lines.append(
                sum(
                    [
                        self._determinate_amount_taxeds(move)["tax_base_exempt_aliquot"]
                        for move in moves
                        if not move.journal_id.is_purchase_international
                    ]
                )
            )
            resume_lines.append(
                sum(
                    [
                        self._determinate_amount_taxeds(move)["amount_exempt_aliquot"]
                        for move in moves
                        if not move.journal_id.is_purchase_international
                    ]
                )
            )
            resume_lines.append(
                sum(
                    [
                        self._determinate_amount_taxeds(note)["tax_base_exempt_aliquot"] 
                        for note in credit_notes
                        if not note.journal_id.is_purchase_international
                    ]
                )
            )
            resume_lines.append(
                sum(
                    [
                        self._determinate_amount_taxeds(note)["amount_exempt_aliquot"] 
                        for note in credit_notes
                        if not note.journal_id.is_purchase_international
                    ]
                )
            )

            return resume_lines
        if tax_type == "general_aliquot":
            resume_lines.append(
                sum(
                    [
                        self._determinate_amount_taxeds(move)["tax_base_general_aliquot"]
                        for move in moves
                        if not move.journal_id.is_purchase_international
                    ]
                )
            )
            resume_lines.append(
                sum(
                    [
                        self._determinate_amount_taxeds(move)["amount_general_aliquot"]
                        for move in moves
                        if not move.journal_id.is_purchase_international
                    ]
                )
            )
            resume_lines.append(
                sum(
                    [
                        self._determinate_amount_taxeds(note)["tax_base_general_aliquot"] 
                        for note in credit_notes
                        if not note.journal_id.is_purchase_international
                    ]
                )
            )
            resume_lines.append(
                sum(
                    [
                        self._determinate_amount_taxeds(note)["amount_general_aliquot"] 
                        for note in credit_notes
                        if not note.journal_id.is_purchase_international
                    ]
                )
            )

            return resume_lines
        if tax_type == "reduced_aliquot":
            resume_lines.append(
                sum(
                    [
                        self._determinate_amount_taxeds(move)["tax_base_reduced_aliquot"]
                        for move in moves
                        if not move.journal_id.is_purchase_international
                    ]
                )
            )
            resume_lines.append(
                sum(
                    [
                        self._determinate_amount_taxeds(move)["amount_reduced_aliquot"]
                        for move in moves
                        if not move.journal_id.is_purchase_international
                    ]
                )
            )
            resume_lines.append(
                sum(
                    [
                        self._determinate_amount_taxeds(note)["tax_base_reduced_aliquot"] 
                        for note in credit_notes
                        if not note.journal_id.is_purchase_international
                    ]
                )
            )
            resume_lines.append(
                sum(
                    [
                        self._determinate_amount_taxeds(note)["amount_reduced_aliquot"] 
                        for note in credit_notes
                        if not note.journal_id.is_purchase_international
                    ]
                )
            )
            return resume_lines

        if tax_type == "extend_aliquot":
            resume_lines.append(
                sum(
                    [
                        self._determinate_amount_taxeds(move)["tax_base_extend_aliquot"]
                        for move in moves
                        if not move.journal_id.is_purchase_international
                    ]
                )
            )
            resume_lines.append(
                sum(
                    [
                        self._determinate_amount_taxeds(move)["amount_extend_aliquot"]
                        for move in moves
                        if not move.journal_id.is_purchase_international
                    ]
                )
            )
            resume_lines.append(
                sum(
                    [
                        self._determinate_amount_taxeds(note)["tax_base_extend_aliquot"]
                        for note in credit_notes
                        if not note.journal_id.is_purchase_international
                    ]
                )
            )
            resume_lines.append(
                sum(
                    [
                        self._determinate_amount_taxeds(note)["amount_extend_aliquot"]
                        for note in credit_notes
                        if not note.journal_id.is_purchase_international
                    ]
                )
            )
            return resume_lines


        if tax_type == "general_aliquot_international":
            resume_lines.append(
                sum(
                    [
                        self._determinate_amount_taxeds(move)["tax_base_general_aliquot_international"]
                        for move in moves
                    ]
                )
            )
            resume_lines.append(
                sum(
                    [
                        self._determinate_amount_taxeds(move)["amount_general_aliquot_international"]
                        for move in moves
                    ]
                )
            )
            resume_lines.append(
                sum(
                    [
                        self._determinate_amount_taxeds(note)["tax_base_general_aliquot_international"]
                        for note in credit_notes
                    ]
                )
            )
            resume_lines.append(
                sum(
                    [
                        self._determinate_amount_taxeds(note)["amount_general_aliquot_international"]
                        for note in credit_notes
                    ]
                )
            )

            return resume_lines

        if tax_type == "reduced_aliquot_international":
            resume_lines.append(
                sum(
                    [
                        self._determinate_amount_taxeds(move)["tax_base_reduced_aliquot_international"]
                        for move in moves
                    ]
                )
            )
            resume_lines.append(
                sum(
                    [
                        self._determinate_amount_taxeds(move)["amount_reduced_aliquot_international"]
                        for move in moves
                    ]
                )
            )
            resume_lines.append(
                sum(
                    [
                        self._determinate_amount_taxeds(note)["tax_base_reduced_aliquot_international"] 
                        for note in credit_notes
                    ]
                )
            )
            resume_lines.append(
                sum(
                    [
                        self._determinate_amount_taxeds(note)["amount_reduced_aliquot_international"] 
                        for note in credit_notes
                    ]
                )
            )

            return resume_lines

        if tax_type == "extend_aliquot_international":
            resume_lines.append(
                sum(
                    [
                        self._determinate_amount_taxeds(move)["tax_base_extend_aliquot_international"]
                        for move in moves
                    ]
                )
            )
            resume_lines.append(
                sum(
                    [
                        self._determinate_amount_taxeds(move)["amount_extend_aliquot_international"]
                        for move in moves
                    ]
                )
            )
            resume_lines.append(
                sum(
                    [
                        self._determinate_amount_taxeds(note)["tax_base_extend_aliquot_international"] 
                        for note in credit_notes
                    ]
                )
            )
            resume_lines.append(
                sum(
                    [
                        self._determinate_amount_taxeds(note)["amount_extend_aliquot_international"] 
                        for note in credit_notes
                    ]
                )
            )

            return resume_lines

        return [0.0, 0.0, 0.0, 0.0]

    def sale_book_fields(self):
        sale_groups = self._get_sale_book_field_groups()
        flat_fields = []
        for group in sale_groups:
            flat_fields.extend(group['fields'])
     
        return flat_fields

    def purchase_book_fields(self):
        purchase_fields = [
            {
                "name": "N° operacion",
                "field": "index",
            },
            {
                "name": "Fecha del documento",
                "field": "document_date",
                "size": 16,
            },
            {"name": "RIF", "field": "vat", "size": 16},
            {
                "name": "Nombre/Razón social",
                "field": "partner_name",
                "size": 25,
            },
            {
                "name": "Tipo de Documento",
                "field": "move_type",
                "size": 16,
            },
            {
                "name": "N° de Factura",
                "field": "invoice_number",
                "size": 16,
            },
            {
                "name": "N° Nota de Crédito",
                "field": "credit_note_number",
                "size": 16,
            },
            {
                "name": "N° Nota de Débito",
                "field": "debit_note_number",
                "size": 16,
            },
            {
                "name": "N° de control",
                "field": "correlative",
                "size": 16,
            },
            {"name": "Tipo de transacción", "field": "transaction_type"},
            {
                "name": "N° Factura afectada",
                "field": "number_invoice_affected",
                "size": 16,
            },
            {
                "name": "Total compras con IVA",
                "field": "total_purchases_iva",
                "format": "number",
                "size": 16,
            },
            {
                "name": "Total compras exentas",
                "field": "total_purchases_not_iva",
                "format": "number",
                "size": 16,
            },
            {
                "name": "Base imponible (16%)",
                "field": "tax_base_general_aliquot",
                "format": "number",
                "size": 16,
            },
            {
                "name": "Alicuota (16%)",
                "field": "general_aliquot",
                "format": "percent",
                "size": 16,
            },
            {
                "name": "IVA 16%",
                "field": "amount_general_aliquot",
                "format": "number",
                "size": 16,
            },
        ]

        if not self.company_id.not_show_reduced_aliquot_purchase:
            fields_info = [
                ("Base imponible (8%)", "tax_base_reduced_aliquot", "number"),
                ("Alicuota (8%)", "reduced_aliquot", "percent"),
                ("IVA 8%", "amount_reduced_aliquot", "number")
            ]

            purchase_fields.extend([
                {"name": name, "field": field, "format": format_type, "size": 16}
                for name, field, format_type in fields_info
            ])

        if not self.company_id.not_show_extend_aliquot_purchase:
            fields_info = [
                ("Base imponible (31%)", "tax_base_extend_aliquot", "number"),
                ("Alicuota (31%)", "extend_aliquot", "percent"),
                ("IVA 31%", "amount_extend_aliquot", "number")
            ]

            purchase_fields.extend([
                {"name": name, "field": field, "format": format_type, "size": 16}
                for name, field, format_type in fields_info
            ])
        
        
        if not self.company_id.not_show_general_aliquot_purchase_international:
            fields_info = [
                ("Base imponible (16%)", "tax_base_general_aliquot_international", "number"),
                ("Alicuota Int. (16%)", "general_aliquot", "percent"), 
                ("IVA Int. 16%", "amount_general_aliquot_international", "number")
            ]

            purchase_fields.extend([
                {"name": name, "field": field, "format": format_type, "size": 16}
                for name, field, format_type in fields_info
            ])

        if not self.company_id.not_show_reduced_aliquot_purchase_international:
            fields_info = [
                ("Base imponible (8%)", "tax_base_reduced_aliquot_international", "number"),
                ("Alicuota Int. (8%)", "reduced_aliquot", "percent"), 
                ("IVA Int. 8%", "amount_reduced_aliquot_international", "number")
            ]

            purchase_fields.extend([
                {"name": name, "field": field, "format": format_type, "size": 16}
                for name, field, format_type in fields_info
            ])

        if not self.company_id.not_show_extend_aliquot_purchase_international:
            fields_info = [
                ("Base imponible (31%)", "tax_base_extend_aliquot_international", "number"),
                ("Alicuota Int. (31%)", "extend_aliquot", "percent"), 
                ("IVA Int. 31%", "amount_extend_aliquot_international", "number")
            ]

            purchase_fields.extend([
                {"name": name, "field": field, "format": format_type, "size": 16}
                for name, field, format_type in fields_info
            ])

        
        if self.company_id.config_deductible_tax:
            purchase_fields = self.not_deductible_purchase_book_fields(purchase_fields)

        return purchase_fields

    def not_deductible_purchase_book_fields(self, purchase_fields):

        if self.company_id.no_deductible_general_aliquot_purchase:
            fields_info = [
                ("Base imponible", "tax_base_general_aliquot_no_deductible", "number"),
                ("Alicuota (16%)", "general_aliquot_no_deductible", "percent"),
                ("Credito Fiscal No deducible (16%)", "amount_general_aliquot_no_deductible", "number")
            ]

            purchase_fields.extend([
                {"name": name, "field": field, "format": format_type, "size": 16}
                for name, field, format_type in fields_info
            ])

        if self.company_id.no_deductible_reduced_aliquot_purchase:
            fields_info = [
                ("Base imponible", "tax_base_reduced_aliquot_no_deductible", "number"),
                ("Alicuota (8%)", "reduced_aliquot_no_deductible", "percent"),
                ("Credito Fiscal No deducible (8%)", "amount_reduced_aliquot_no_deductible", "number")
            ]

            purchase_fields.extend([
                {"name": name, "field": field, "format": format_type, "size": 16}
                for name, field, format_type in fields_info
            ])

        if self.company_id.no_deductible_extend_aliquot_purchase:
            fields_info = [
                ("Base imponible", "tax_base_extend_aliquot_no_deductible", "number"),
                ("Alicuota (31%)", "extend_aliquot_no_deductible", "percent"),
                ("Credito Fiscal No deducible (31%)", "amount_extend_aliquot_no_deductible", "number")
            ]

            purchase_fields.extend([
                {"name": name, "field": field, "format": format_type, "size": 16}
                for name, field, format_type in fields_info
            ])

        return purchase_fields

    def resume_book_headers(self):
        credit_or_debit_based_on_report_type = {"purchase": "Crédito", "sale": "Débito"}
        HEADERS = ("Base Imponible", f"{credit_or_debit_based_on_report_type[self.report]} Fiscal")

        return [
            {
                "name": "Resumen",
                "field": "resume",
                "headers": [
                    "",
                    f"{credit_or_debit_based_on_report_type[self.report]}s Fiscales",
                ],
            },
            {"name": "Facturas/Notas de Débito", "field": "inv_debit_notes", "headers": HEADERS},
            {
                "name": "Notas de Crédito",
                "field": "credit_notes",
                "headers": HEADERS,
            },
            {"name": "Total Neto", "field": "total", "headers": HEADERS},
        ]

    def _get_domain(self):
        search_domain = []
        is_purchase = self.report == "purchase"

        search_domain += [("company_id", "in", self.report_company_ids.ids)]

        move_type = (
            ["out_invoice", "out_refund"]
            if not is_purchase
            else ["in_invoice", "in_refund", "in_debit"]
        )

        all_sub_aliquots_hidden = [
            self.company_id.not_show_general_aliquot_purchase_international,
            self.company_id.not_show_reduced_aliquot_purchase_international,
            self.company_id.not_show_extend_aliquot_purchase_international,
            self.company_id.not_show_total_purchases_with_international_iva,
            self.company_id.not_show_exempt_total_purchases,
            self.company_id.not_show_total_purchases_international
        ]

        is_hidden_international = all(config == True for config in all_sub_aliquots_hidden)

        if is_purchase and is_hidden_international:
            search_domain += [("journal_id.is_purchase_international", "=", False)]


        search_domain += [("date", ">=", self.date_from)]
        search_domain += [("date", "<=", self.date_to)]
        search_domain += [
            ("state", "in", ("posted", "cancel")),
            ("move_type", "in", move_type),
        ]
        if not is_purchase:
            # Sales without control number are the fiscal machine ones, which
            # the sales book reports apart (l10n_ve_account_mf). Vendor bills
            # issued by a fiscal machine have no control number either
            # (Providencia SNAT/2011/00071) and must be in the purchase book,
            # with the control number column left blank.
            search_domain += [("correlative", "not in", ['/', False])]
        return search_domain

    def _with_report_companies(self):
        """Activate the companies of the book, so record rules do not hide the
        documents of the ones not ticked in the company switcher."""
        self.ensure_one()
        company_ids = self.env.companies.ids + self.report_company_ids.ids
        return self.with_context(allowed_company_ids=list(dict.fromkeys(company_ids)))

    def generate_report(self):
        self._check_report_companies_access()
        self = self._with_report_companies()
        is_sale = self.report == "sale"

        if is_sale:
            sale_lines = self.parse_sale_book_data()
            if not sale_lines:
                raise UserError(_('No sale records found for the selected period.'))

            return self.download_sales_book()
        else:
            purchase_lines = self.parse_purchase_book_data()
            if not purchase_lines:
                raise UserError(_('No purchase records found for the selected period.'))

        return self.download_purchases_book()

    def download_sales_book(self):
        self.ensure_one()
        url = "/web/download_sales_book?wizard_id=%s" % self.id
        return {"type": "ir.actions.act_url", "url": url, "target": "self"}

    def download_purchases_book(self):
        self.ensure_one()
        url = "/web/download_purchase_book?wizard_id=%s" % self.id
        return {"type": "ir.actions.act_url", "url": url, "target": "self"}

    def generate_pdf_report(self):
        self.ensure_one()
        is_sale = self.report == "sale"
        if is_sale:
            if not self.parse_sale_book_data():
                raise UserError(_("No sale records found for the selected period."))
        else:
            if not self.parse_purchase_book_data():
                raise UserError(_("No purchase records found for the selected period."))
        if not self.search_moves():
            raise UserError(_("There are no moves to show"))
        return self.env.ref("l10n_ve_invoice.action_report_fiscal_book").report_action(
            self, config=False
        )

    def _format_pdf_value(self, value, field_format=None):
        if field_format == "number":
            num = float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0
            return formatLang(self.env, num, digits=2)
        if field_format == "percent":
            num = float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0
            return f"{formatLang(self.env, num * 100, digits=2)}%"
        if value is False or value is None:
            return ""
        return str(value)

    def _prepare_fiscal_book_pdf_resume(self, moves):
        is_purchase = self.report == "purchase"
        resume_headers = self.resume_book_headers()
        resume_columns = (
            self._resume_purchase_book_fields(moves)
            if is_purchase
            else self._resume_sale_book_fields(moves)
        )
        running_totals = [0.0] * 6
        resume_rows = []

        for idx, resume in enumerate(resume_columns):
            if resume.get("total"):
                row_nums = list(running_totals)
            else:
                raw_values = resume.get("values") or []
                padded = [
                    float(raw_values[i])
                    if i < len(raw_values)
                    and isinstance(raw_values[i], (int, float))
                    and not isinstance(raw_values[i], bool)
                    else 0.0
                    for i in range(4)
                ]
                base_total_neto = padded[0] + padded[2]
                tax_total_neto = padded[1] + padded[3]
                row_nums = padded + [base_total_neto, tax_total_neto]
                for col_i in range(6):
                    running_totals[col_i] += row_nums[col_i]

            resume_rows.append(
                {
                    "index": idx + 1,
                    "name": resume.get("name") or "",
                    "is_total": bool(resume.get("total")),
                    "raw_values": row_nums,
                    "values": [formatLang(self.env, v, digits=2) for v in row_nums],
                }
            )
        return resume_headers, resume_rows

    def _prepare_fiscal_book_pdf_data(self):
        self.ensure_one()
        is_sale = self.report == "sale"
        lines = self.parse_sale_book_data() if is_sale else self.parse_purchase_book_data()
        if not lines:
            raise UserError(
                _(
                    "No sale records found for the selected period."
                    if is_sale
                    else "No purchase records found for the selected period."
                )
            )
        moves = self.search_moves()
        if not moves:
            raise UserError(_("There are no moves to show"))

        raw_groups = (
            self._get_sale_book_field_groups()
            if is_sale
            else self._get_purchase_book_field_groups()
        )
        palette = (
            ["#D9D9D9", "#D9D9D9", "#F4B183", "#A9D18E", "#8FAADC"]
            if is_sale
            else ["#D9D9D9", "#D9D9D9", "#C6E0B4", "#FFE699", "#B4C6E7", "#B4C6E7"]
        )

        groups = []
        flat_fields = []
        color_index = 0
        for group in raw_groups:
            group_fields = group.get("fields") or []
            if not group_fields:
                continue
            bg_color = palette[color_index % len(palette)]
            color_index += 1
            enriched_fields = []
            for field in group_fields:
                item = dict(field, bg_color=bg_color)
                enriched_fields.append(item)
                flat_fields.append(item)
            groups.append(
                {
                    "header": group.get("header") or "",
                    "bg_color": bg_color,
                    "fields": enriched_fields,
                }
            )

        numeric_totals = [0.0] * len(flat_fields)
        is_total_col = [
            f.get("format") == "number" or f.get("field") == "igtf"
            for f in flat_fields
        ]

        rows = []
        for row_idx, line in enumerate(lines, start=1):
            row_cells = []
            for col_idx, field in enumerate(flat_fields):
                field_name = field["field"]
                field_format = field.get("format")
                if field_name == "index":
                    display_val = str(row_idx)
                    css_class = "fb-center"
                else:
                    raw_val = line.get(field_name)
                    if is_total_col[col_idx] and isinstance(raw_val, (int, float)) and not isinstance(raw_val, bool):
                        numeric_totals[col_idx] += float(raw_val)
                    display_val = self._format_pdf_value(raw_val, field_format)
                    if field_format in ("number", "percent"):
                        css_class = "fb-num"
                    elif field_name == "partner_name":
                        css_class = "fb-text"
                    else:
                        css_class = "fb-center"
                row_cells.append({"value": display_val, "css_class": css_class})
            rows.append(row_cells)

        has_totals = any(is_total_col)
        first_total_idx = next((i for i, flag in enumerate(is_total_col) if flag), 0)
        totals = []
        for col_idx, flag in enumerate(is_total_col):
            if flag:
                totals.append(
                    {
                        "value": formatLang(self.env, numeric_totals[col_idx], digits=2),
                        "css_class": "fb-num",
                    }
                )
            elif col_idx == max(first_total_idx - 1, 0) and has_totals:
                totals.append({"value": "TOTAL", "css_class": "fb-num"})
            else:
                totals.append({"value": "", "css_class": "fb-center"})

        resume_headers, resume_rows = self._prepare_fiscal_book_pdf_resume(moves)
        header_company = self._get_header_company()
        vat = header_company.vat or ""
        company_header = f"{header_company.name} - {vat}" if vat else header_company.name
        num_cols = len(flat_fields)
        font_size = "5px" if num_cols > 30 else ("5.8px" if num_cols > 22 else "6.5px")

        return {
            "is_sale": is_sale,
            "title": "Libro de Ventas" if is_sale else "Libro de Compras",
            "company_header": company_header,
            "company_street": header_company.street or "",
            "date_from": self._format_date(self.date_from),
            "date_to": self._format_date(self.date_to),
            "groups": groups,
            "flat_fields": flat_fields,
            "rows": rows,
            "totals": totals,
            "has_totals": has_totals,
            "numeric_totals": numeric_totals,
            "resume_headers": resume_headers,
            "resume_rows": resume_rows,
            "font_size": font_size,
        }

    def _format_date(self, date):
        _fn = datetime.strptime(str(date), "%Y-%m-%d")
        return _fn.strftime("%d/%m/%Y")

    def _determinate_type_for_move(self, move):
        move_type = move.move_type
        if move._is_debit_note():
            move_type = "in_debit"

        type_for_move = self._determinate_type(move_type)

        return type_for_move


    def _determinate_type(self, type):

        types = {
            "out_debit": "ND",
            "in_debit": "ND",
            "out_invoice": "FAC",
            "in_invoice": "FAC",
            "out_refund": "NC",
            "in_refund": "NC",
        }
        return types[type]

    def _determinate_transaction_type(self, move):
        if move.move_type in ["out_invoice", "in_invoice"] and move.state == "posted":
            if move._is_debit_note():
                return "02-REG"
            else:
                return "01-REG"

        if move.move_type in ["out_debit", "in_debit"] and move.state == "posted":
            return "02-REG"

        if move.move_type in ["out_refund", "in_refund"] and move.state == "posted":
            return "03-REG"

        if move.move_type in [
            "out_refund",
            "out_debit",
            "out_invoice",
            "in_refund",
            "in_debit",
            "in_invoice",
        ] and move.state in ["cancel"]:
            return "03-ANU"

    def _get_book_order(self):
        """Orden de los documentos en el libro.

        invoice_date_display es Date: sin desempate, las facturas de un mismo
        día salen en el orden físico de la tabla, que cambia cada vez que se
        modifica una factura. En el libro de ventas se desempata por la
        fecha-hora de registro (invoice_date_display_datetime) y luego por id;
        el libro de compras no cambia.
        """
        if self.report == "sale":
            return "invoice_date_display asc, invoice_date_display_datetime asc, id asc"
        return "invoice_date_display asc"

    def search_moves(self):
        order = self._get_book_order()
        env = self.env
        move_model = env["account.move"]
        domain = self._get_domain()
        moves = move_model.search(domain, order=order)

        return moves

    def _resume_sale_book_fields(self, moves):
        return [
            {
                "name": "Ventas Internas no Gravadas",
                "format": "number",
                "values": self._determinate_resume_books(moves, "exempt_aliquot"),
            },
            {
                "name": "Ventas de Exportación",
                "format": "number",
                "values": self._determinate_resume_books(moves),
            },
            {
                "name": "Ventas Internas Gravadas sólo por Alícuota General",
                "format": "number",
                "values": self._determinate_resume_books(moves, "general_aliquot"),
            },
            {
                "name": "Ventas Internas Gravadas por Alícuota Reducida",
                "format": "number",
                "values": self._determinate_resume_books(moves, "reduced_aliquot"),
            },
            {
                "name": "Ventas Internas Gravadas por Alícuota General más Adicional",
                "format": "number",
                "values": self._determinate_resume_books(moves, "extend_aliquot"),
            },
            {
                "name": "Ajustes a los Débitos Fiscales de Periodos Anteriores",
                "format": "number",
                "values": self._determinate_resume_books(moves),
            },
            {
                "name": "Total Ventas y Débitos Fiscales del Periodo",
                "format": "number",
                "values": self._determinate_resume_books(moves),
                "total": True,
            },
        ]

    def _resume_purchase_book_fields(self, moves):
        return [
            {
                "name": "Compras Internas no Gravadas",
                "format": "number",
                "values": self._determinate_resume_books(moves, "exempt_aliquot"),
            },
            {
                "name": "Importaciones Gravadas por Alícuota Reducida",
                "format": "number",
                "values": self._determinate_resume_books(moves, "reduced_aliquot_international"),
            },
            {
                "name": "Importaciones Gravadas por Alícuota General",
                "format": "number",
                "values": self._determinate_resume_books(moves, "general_aliquot_international"),
            },
            {
                "name": "Importaciones Gravadas por Alícuota General más Adicional",
                "format": "number",
                "values": self._determinate_resume_books(moves, "extend_aliquot_international"),
            },
            {
                "name": "Compras Internas Gravadas sólo por Alícuota General",
                "format": "number",
                "values": self._determinate_resume_books(moves, "general_aliquot"),
            },
            {
                "name": "Compras Internas Gravadas por Alícuota General más Adicional",
                "format": "number",
                "values": self._determinate_resume_books(moves, "extend_aliquot"),
            },
            {
                "name": "Compras Internas Gravadas por Alícuota Reducida",
                "format": "number",
                "values": self._determinate_resume_books(moves, "reduced_aliquot"),
            },
            {
                "name": "Ajustes a los Créditos Fiscales de Periodos Anteriores",
                "format": "number",
                "values": self._determinate_resume_books(moves),
            },
            {
                "name": "Total Compras y Créditos Fiscales del Periodo",
                "format": "number",
                "values": self._determinate_resume_books(moves),
                "total": True,
            },
        ]
    
    def convert_currency_to_float(self, currency_str):
        # El importe llega formateado por Odoo. El simbolo de moneda y el monto
        # van separados por un espacio (normal, no-separable \xa0 o salto de
        # linea), en cualquiera de los dos ordenes segun la posicion del simbolo:
        #   "Bs.\xa01.234,56"  (simbolo antes, es_VE: punto miles, coma decimal)
        #   "100.00\xa0Bs.F"   (simbolo despues, Bs.F: punto decimal)
        # Nos quedamos SOLO con los tokens que contienen digitos, para descartar
        # el simbolo COMPLETO (incluido su punto, como en "Bs."/"Bs.F", que si no
        # se cuela como un punto suelto y rompe el float). NO se debe partir por
        # \xa0 y quedarse con un lado fijo: falla segun donde vaya el simbolo.
        if not currency_str:
            return 0.0

        tokens = re.split(r"\s+", str(currency_str).strip())
        numeric_part = "".join(
            re.sub(r"[^\d,\.-]", "", token)
            for token in tokens
            if any(char.isdigit() for char in token)
        )

        if "." in numeric_part and "," in numeric_part:
            # Ambos separadores presentes (es_VE): el punto es de miles -> fuera.
            numeric_part = numeric_part.replace(".", "")

        final_value = numeric_part.replace(",", ".")

        try:
            return float(final_value)
        except ValueError:
            _logger.warning(
                "No se pudo convertir la cadena de moneda '%s' a float. Valor final procesado: '%s'",
                currency_str,
                final_value
            )
            return 0.0

    def _determinate_amount_taxeds(self, move):
        # Memoizacion por asiento durante UNA generacion del libro. El libro
        # llama este metodo ~1 vez por asiento en el cuerpo y ~16 veces por
        # asiento en el resumen (una por linea de resumen), asi que sin cache el
        # calculo se repite ~17 veces por asiento. El cache vive en el contexto
        # (los recordsets no admiten atributos por __slots__) y lo siembran los
        # entrypoints generate_sales_book/generate_purchases_book. El resultado
        # solo depende del asiento (los parametros del wizard son fijos durante
        # la generacion), asi que la clave es move.id.
        cache = self.env.context.get("_ve_book_amounts_cache")
        if cache is not None and move.id in cache:
            return cache[move.id]
        is_posted = move.state == "posted"

        if not is_posted:
            fields_in_zero = {
                "amount_untaxed": 0.0,
                "amount_taxed": 0.0,
                "tax_base_exempt_aliquot": 0.0,
                "amount_exempt_aliquot": 0.0,
                "tax_base_reduced_aliquot": 0.0,
                "tax_base_general_aliquot": 0.0,
                "tax_base_extend_aliquot": 0.0,
                "amount_reduced_aliquot": 0.0,
                "amount_general_aliquot": 0.0,
                "amount_extend_aliquot": 0.0,
                "international_amount_taxed": 0.0,
                "amount_import_international": 0,
                "international_tax_base_exempt_aliquot": 0.0,
                "tax_base_reduced_aliquot_international": 0,
                "amount_reduced_aliquot_international": 0,
                "tax_base_general_aliquot_international": 0,
                "amount_general_aliquot_international": 0,
                "tax_base_extend_aliquot_international": 0,
                "amount_extend_aliquot_international": 0,
            }

            if self.company_id.config_deductible_tax and self.report == "purchase":
                fields_in_zero.update(
                    {
                        "tax_base_reduced_aliquot_no_deductible": 0.0,
                        "tax_base_general_aliquot_no_deductible": 0.0,
                        "tax_base_extend_aliquot_no_deductible": 0.0,
                        "amount_reduced_aliquot_no_deductible": 0.0,
                        "amount_general_aliquot_no_deductible": 0.0,
                        "amount_extend_aliquot_no_deductible": 0.0,
                    }
                )
            if cache is not None:
                cache[move.id] = fields_in_zero
            return fields_in_zero

        is_credit_note = move.move_type in ["out_refund", "in_refund"]
        tax_totals = move.tax_totals 
        tax_result = {}

        amount_untaxed = 0.0
        amount_taxed = 0.0
        tax_base_exempt_aliquot = 0.0
        amount_exempt_aliquot = 0.0
        tax_base_reduced_aliquot = 0.0
        amount_reduced_aliquot = 0.0
        tax_base_general_aliquot = 0.0
        amount_general_aliquot = 0.0
        tax_base_extend_aliquot = 0.0
        amount_extend_aliquot = 0.0

        # Se leen los importes CRUDOS (floats) que el core ya calculo, no los
        # string formateados (`formatted_*_currency_ves`). Esos los arma
        # `formatLang` con el idioma del USUARIO que dispara el reporte, asi que
        # con un usuario en ingles el decimal es punto y re-parsear saldria mal
        # EN SILENCIO (importes /1000). `base_amount`/`tax_amount` son el valor
        # en VES: es justo lo que l10n_ve_accountant formatea a
        # `formatted_*_currency_ves` (models/account_tax.py:213-222, :273-282,
        # :328-337). Ademas evita formatear + re-parsear ~80k veces por libro.
        base_key = "base_amount"
        tax_key = "tax_amount"

        # Sumar totales generales
        if tax_totals:
            amount_untaxed = tax_totals.get(base_key, 0.0)
            amount_taxed = tax_totals.get(tax_key, 0.0)
            if is_credit_note:
                amount_untaxed *= -1
                amount_taxed *= -1


        # Obtener los IDs de los grupos de impuestos desde la configuración de la compañía
        exent_aliquot_id = reduced_aliquot_id = general_aliquot_id = extend_aliquot_id = None
        reduced_aliquot_no_deductible_id = general_aliquot_no_deductible_id = extend_aliquot_no_deductible_id = None
        if self.report == "sale":
            if hasattr(self.company_id, "exent_aliquot_sale") and self.company_id.exent_aliquot_sale:
                exent_aliquot_id = getattr(self.company_id.exent_aliquot_sale.tax_group_id, "id", None)
            if hasattr(self.company_id, "reduced_aliquot_sale") and self.company_id.reduced_aliquot_sale:
                reduced_aliquot_id = getattr(self.company_id.reduced_aliquot_sale.tax_group_id, "id", None)
            if hasattr(self.company_id, "general_aliquot_sale") and self.company_id.general_aliquot_sale:
                general_aliquot_id = getattr(self.company_id.general_aliquot_sale.tax_group_id, "id", None)
            if hasattr(self.company_id, "extend_aliquot_sale") and self.company_id.extend_aliquot_sale:
                extend_aliquot_id = getattr(self.company_id.extend_aliquot_sale.tax_group_id, "id", None)
        else:
            if move.journal_id.is_purchase_international:
                if hasattr(self.company_id, "exent_aliquot_purchase_international") and self.company_id.exent_aliquot_purchase_international:
                    exent_aliquot_id = getattr(self.company_id.exent_aliquot_purchase_international.tax_group_id, "id", None)
                
                if not self.company_id.not_show_general_aliquot_purchase_international:
                    if hasattr(self.company_id, "general_aliquot_purchase_international") and self.company_id.general_aliquot_purchase_international:
                        general_aliquot_id = getattr(self.company_id.general_aliquot_purchase_international.tax_group_id, "id", None)
                
                if not self.company_id.not_show_reduced_aliquot_purchase_international:
                    if hasattr(self.company_id, "reduced_aliquot_purchase_international") and self.company_id.reduced_aliquot_purchase_international:
                        reduced_aliquot_id = getattr(self.company_id.reduced_aliquot_purchase_international.tax_group_id, "id", None)
                
                if not self.company_id.not_show_extend_aliquot_purchase_international:
                    if hasattr(self.company_id, "extend_aliquot_purchase_international") and self.company_id.extend_aliquot_purchase_international:
                        extend_aliquot_id = getattr(self.company_id.extend_aliquot_purchase_international.tax_group_id, "id", None)
            else:
                if hasattr(self.company_id, "exent_aliquot_purchase") and self.company_id.exent_aliquot_purchase:
                    exent_aliquot_id = getattr(self.company_id.exent_aliquot_purchase.tax_group_id, "id", None)
                if hasattr(self.company_id, "reduced_aliquot_purchase") and self.company_id.reduced_aliquot_purchase:
                    reduced_aliquot_id = getattr(self.company_id.reduced_aliquot_purchase.tax_group_id, "id", None)
                if hasattr(self.company_id, "general_aliquot_purchase") and self.company_id.general_aliquot_purchase:
                    general_aliquot_id = getattr(self.company_id.general_aliquot_purchase.tax_group_id, "id", None)
                if hasattr(self.company_id, "extend_aliquot_purchase") and self.company_id.extend_aliquot_purchase:
                    extend_aliquot_id = getattr(self.company_id.extend_aliquot_purchase.tax_group_id, "id", None)

            if self.company_id.config_deductible_tax:
                if hasattr(self.company_id, "no_deductible_general_aliquot_purchase") and self.company_id.no_deductible_general_aliquot_purchase:
                    general_aliquot_no_deductible_id = getattr(self.company_id.no_deductible_general_aliquot_purchase.tax_group_id, "id", None)
                if hasattr(self.company_id, "no_deductible_reduced_aliquot_purchase") and self.company_id.no_deductible_reduced_aliquot_purchase:
                    reduced_aliquot_no_deductible_id = getattr(self.company_id.no_deductible_reduced_aliquot_purchase.tax_group_id, "id", None)
                if hasattr(self.company_id, "no_deductible_extend_aliquot_purchase") and self.company_id.no_deductible_extend_aliquot_purchase:
                    extend_aliquot_no_deductible_id = getattr(self.company_id.no_deductible_extend_aliquot_purchase.tax_group_id, "id", None)

        # Procesar subtotals y tax_groups
        if tax_totals and tax_totals.get("subtotals"):
            for subtotal in tax_totals["subtotals"]:
                for group in subtotal.get("tax_groups", []):
                    group_id = group.get("id")
                    base = group.get(base_key, 0.0)
                    tax = group.get(tax_key, 0.0)
                    if is_credit_note:
                        base *= -1
                        tax *= -1
                    # Identificar por ID o si el impuesto es cero (asumiendo exento si no hay config)
                    is_exempt = (group_id and group_id == exent_aliquot_id) or (not exent_aliquot_id and tax == 0.0)
                    
                    if is_exempt:
                        tax_base_exempt_aliquot += base
                        amount_exempt_aliquot += tax
                        if move.journal_id.is_purchase_international:
                            tax_result["international_tax_base_exempt_aliquot"] = tax_result.get("international_tax_base_exempt_aliquot", 0.0) + base
                    elif group_id and group_id == reduced_aliquot_id:
                        tax_base_reduced_aliquot += base
                        amount_reduced_aliquot += tax
                    elif group_id and group_id == general_aliquot_id:
                        tax_base_general_aliquot += base
                        amount_general_aliquot += tax
                    elif group_id and group_id == extend_aliquot_id:
                        tax_base_extend_aliquot += base
                        amount_extend_aliquot += tax
                    # No deducibles
                    if self.company_id.config_deductible_tax and self.report == "purchase":
                        if group_id and group_id == reduced_aliquot_no_deductible_id:
                            tax_result["tax_base_reduced_aliquot_no_deductible"] = tax_result.get("tax_base_reduced_aliquot_no_deductible", 0.0) + base
                            tax_result["amount_reduced_aliquot_no_deductible"] = tax_result.get("amount_reduced_aliquot_no_deductible", 0.0) + tax
                        elif group_id and group_id == general_aliquot_no_deductible_id:
                            tax_result["tax_base_general_aliquot_no_deductible"] = tax_result.get("tax_base_general_aliquot_no_deductible", 0.0) + base
                            tax_result["amount_general_aliquot_no_deductible"] = tax_result.get("amount_general_aliquot_no_deductible", 0.0) + tax
                        elif group_id and group_id == extend_aliquot_no_deductible_id:
                            tax_result["tax_base_extend_aliquot_no_deductible"] = tax_result.get("tax_base_extend_aliquot_no_deductible", 0.0) + base
                            tax_result["amount_extend_aliquot_no_deductible"] = tax_result.get("amount_extend_aliquot_no_deductible", 0.0) + tax

        tax_result.update({
            "amount_untaxed": (
                tax_base_exempt_aliquot + tax_base_reduced_aliquot + 
                tax_base_general_aliquot + tax_base_extend_aliquot
            ),
            "amount_taxed": (
                tax_base_exempt_aliquot + tax_base_reduced_aliquot + 
                tax_base_general_aliquot + tax_base_extend_aliquot +
                amount_exempt_aliquot + amount_reduced_aliquot + 
                amount_general_aliquot + amount_extend_aliquot
            ),
            "tax_base_exempt_aliquot": tax_base_exempt_aliquot,
            "amount_exempt_aliquot": amount_exempt_aliquot,
            "tax_base_reduced_aliquot": tax_base_reduced_aliquot,
            "amount_reduced_aliquot": amount_reduced_aliquot,
            "tax_base_general_aliquot": tax_base_general_aliquot,
            "amount_general_aliquot": amount_general_aliquot,
            "tax_base_extend_aliquot": tax_base_extend_aliquot,
            "amount_extend_aliquot": amount_extend_aliquot,
            "tax_base_reduced_aliquot_international": 0.0,
            "amount_reduced_aliquot_international": 0.0,
            "tax_base_general_aliquot_international": 0.0,
            "amount_general_aliquot_international": 0.0,
            "tax_base_extend_aliquot_international": 0.0,
            "amount_extend_aliquot_international": 0.0,
            "international_tax_base_exempt_aliquot": tax_result.get("international_tax_base_exempt_aliquot", 0.0),
            "international_amount_taxed": 0.0,
        })

        if move.journal_id.is_purchase_international:
            # Use custom fields if available, otherwise use calculated taxes for GENERAL (16%)
            tb_general_intl = move.tax_base_for_international_purchase or tax_base_general_aliquot
            am_general_intl = move.tax_amount_for_international_purchase or amount_general_aliquot

            tax_result.update({
                "tax_base_reduced_aliquot_international": tax_base_reduced_aliquot,
                "amount_reduced_aliquot_international": amount_reduced_aliquot,
                "tax_base_general_aliquot_international": tb_general_intl,
                "amount_general_aliquot_international": am_general_intl,
                "tax_base_extend_aliquot_international": tax_base_extend_aliquot,
                "amount_extend_aliquot_international": amount_extend_aliquot,
                "international_tax_base_exempt_aliquot": tax_result.get("international_tax_base_exempt_aliquot", 0.0),
                "international_amount_taxed": (
                    tax_base_reduced_aliquot + amount_reduced_aliquot +
                    tb_general_intl + am_general_intl +
                    tax_base_extend_aliquot + amount_extend_aliquot +
                    tax_result.get("international_tax_base_exempt_aliquot", 0.0)
                ),
             })
            tax_result.update({
                "tax_base_reduced_aliquot": 0.0,
                "amount_reduced_aliquot": 0.0,
                "tax_base_general_aliquot": 0.0,
                "amount_general_aliquot": 0.0,
                "tax_base_extend_aliquot": 0.0,
                "amount_extend_aliquot": 0.0,
                "tax_base_exempt_aliquot": 0.0,
                "amount_exempt_aliquot": 0.0,
                "amount_taxed": 0.0,
                "amount_untaxed": 0.0,
                "tax_base_reduced_aliquot_no_deductible": 0.0,
                "tax_base_general_aliquot_no_deductible": 0.0,
                "tax_base_extend_aliquot_no_deductible": 0.0,
                "amount_reduced_aliquot_no_deductible": 0.0,
                "amount_general_aliquot_no_deductible": 0.0,
                "amount_extend_aliquot_no_deductible": 0.0,
            })

        # Inicializar en cero los campos no deducibles si no se asignaron
        if self.company_id.config_deductible_tax and self.report == "purchase":
            for k in [
                "tax_base_reduced_aliquot_no_deductible",
                "tax_base_general_aliquot_no_deductible",
                "tax_base_extend_aliquot_no_deductible",
                "amount_reduced_aliquot_no_deductible",
                "amount_general_aliquot_no_deductible",
                "amount_extend_aliquot_no_deductible",
            ]:
                tax_result.setdefault(k, 0.0)

        amount_import_international = 0.0
        if move.journal_id.is_purchase_international:
            amount_import_international += tax_result.get("international_tax_base_exempt_aliquot", 0.0)
            if not self.company_id.not_show_general_aliquot_purchase_international:
                amount_import_international += tax_result.get("tax_base_general_aliquot_international", 0.0) + tax_result.get("amount_general_aliquot_international", 0.0)
            
            if not self.company_id.not_show_reduced_aliquot_purchase_international:
                amount_import_international += tax_result.get("tax_base_reduced_aliquot_international", 0.0) + tax_result.get("amount_reduced_aliquot_international", 0.0)
                
            if not self.company_id.not_show_extend_aliquot_purchase_international:
                amount_import_international += tax_result.get("tax_base_extend_aliquot_international", 0.0) + tax_result.get("amount_extend_aliquot_international", 0.0)

        tax_result['amount_import_international'] = amount_import_international

        if cache is not None:
            cache[move.id] = tax_result
        return tax_result

    def generate_sales_book(self, company_id=None):
        if company_id:
            self.company_id = company_id

        sale_book_lines = self.parse_sale_book_data()
        file = BytesIO()

        password_protection = "secure"
        workbook = xlsxwriter.Workbook(file, {"in_memory": True, "nan_inf_to_errors": True})
        worksheet = workbook.add_worksheet()

        cell_bold = workbook.add_format(
            {"bold": True, "center_across": True, "text_wrap": True, "bottom": True, "locked": True}
        )
        
        base_style = {"bold": 1, "border": 1, "align": "center", "valign": "vcenter", "locked": True}
        format1 = workbook.add_format(base_style); format1.set_bg_color('#D9D9D9')
        format2 = workbook.add_format(base_style); format2.set_bg_color('#F4B183')
        format3 = workbook.add_format(base_style); format3.set_bg_color('#A9D18E')
        format4 = workbook.add_format(base_style); format4.set_bg_color('#8FAADC')

        color_formats = [format1, format1, format2, format3, format4] 
        
        cell_formats = {
            "number": workbook.add_format({"num_format": "#,##0.00", "locked": True}),
            "percent": workbook.add_format({"num_format": "0.00%", "locked": True}),
        }

        worksheet.merge_range(
            "C1:M1",
            f"{self._get_header_company().name} - {self._get_header_company().vat}",
            workbook.add_format({"bold": True, "center_across": True, "font_size": 18, "locked": True}),
        )
        worksheet.merge_range(
            "C2:M2",
            f"Direccion:  {self._get_header_company().street}",
            cell_bold,
        )
        worksheet.merge_range("C3:M3", "Libro de Ventas", cell_bold)
        worksheet.merge_range(
            "C4:M4",
            (
                f"Desde {self._format_date(self.date_from)}"
                f" Hasta {self._format_date(self.date_to)}"
            ),
            cell_bold,
        )

        sale_groups = self._get_sale_book_field_groups()
        flat_fields = []
        current_col_index = 0
        color_index = 0 
        last_col_index = 0 

        for group in sale_groups:
            group_fields = group['fields']
            if not group_fields:
                continue

            header_format = color_formats[color_index % len(color_formats)]
            
            start_col = current_col_index
            num_fields = len(group_fields)
            end_col = start_col + num_fields - 1

            start_col_name = utility.xl_col_to_name(start_col)
            end_col_name = utility.xl_col_to_name(end_col)
            merge_range = f"{start_col_name}6:{end_col_name}6"

            if start_col == end_col:
                worksheet.write(f"{start_col_name}6", group['header'], header_format)
            else:

                worksheet.merge_range(
                    merge_range,
                    group['header'],
                    header_format
                )
            
            for field in group_fields:
                col_index = current_col_index
                
                worksheet.write(6, col_index, field.get("name"), header_format) 
                
                worksheet.set_column(col_index, col_index, 25)
                flat_fields.append(field)
                
                current_col_index += 1
            
            color_index += 1 
        
        last_col_index = current_col_index - 1 
                
        name_columns = flat_fields 
        total_idx = 0

        for index, field in enumerate(name_columns):
            
            for index_line, line in enumerate(sale_book_lines):
                total_idx = (8 + index_line)
                if field["field"] == "index":
                    worksheet.write(INIT_LINES + index_line, index, index_line + 1)
                else:
                    cell_format = cell_formats.get(field.get("format"), workbook.add_format({"locked": True}))
                    worksheet.write(
                        INIT_LINES + index_line, index, line.get(field["field"]), cell_format
                    )

            if field.get("format") == "number":
                col = utility.xl_col_to_name(index)
                worksheet.write_formula(
                    total_idx, index, f"=SUM({col}8:{col}{total_idx})", cell_formats.get("number")
                )

            if field.get("field") == "igtf":
                worksheet.write(
                total_idx, index, f'=SUM({col}8:{col}{total_idx})', cell_formats.get("number")
            )
        
        merge_format_base = workbook.add_format(
            {"bold": 1, "border": 1, "align": "center", "valign": "vcenter", "fg_color": "gray", "locked": True}
        )
        self.generate_book_resume(worksheet, total_idx, merge_format_base, cell_formats, last_col_index)
        
        worksheet.protect(password=password_protection)

        workbook.close()
        return file.getvalue()
        
    def purchase_book_fields(self):
        purchase_groups = self._get_purchase_book_field_groups()
        flat_fields = []
        for group in purchase_groups:
            flat_fields.extend(group['fields'])
     
        return flat_fields

    def generate_purchases_book(self, company_id=None):
        if company_id:
            self.company_id = company_id

        purchase_book_lines = self.parse_purchase_book_data()
        file = BytesIO()

        password_protection = "secure"
        workbook = xlsxwriter.Workbook(file, {"in_memory": True, "nan_inf_to_errors": True,"constant_memory": False})
        workbook.set_calc_mode('auto') 
        worksheet = workbook.add_worksheet()

        cell_bold = workbook.add_format(
            {"bold": True, "center_across": True, "text_wrap": True, "bottom": True, "locked": True}
        )

        merge_format = workbook.add_format(
            {"bold": 1, "border": 1, "align": "center", "valign": "vcenter", "locked": True}
        )
        merge_format.set_bg_color('#D9D9D9') 
        
        base_style = {"bold": 1, "border": 1, "align": "center", "valign": "vcenter", "locked": True}

        format1 = workbook.add_format(base_style); format1.set_bg_color('#D9D9D9')
        format2 = workbook.add_format(base_style); format2.set_bg_color('#C6E0B4')
        format3 = workbook.add_format(base_style); format3.set_bg_color('#FFE699')
        format4 = workbook.add_format(base_style); format4.set_bg_color('#B4C6E7')

        color_formats = [format1, format1, format2, format3, format4, format4] 
        
        cell_formats = {
            "number": workbook.add_format({"num_format": "#,##0.00","locked": True}),
            "percent": workbook.add_format({"num_format": "0.00%", "locked": True}),
        }

        worksheet.merge_range(
            "C1:M1",
            f"{self._get_header_company().name} - {self._get_header_company().vat}",
            workbook.add_format({"bold": True, "center_across": True, "font_size": 18, "locked": True}),
        ) 
        worksheet.merge_range(
            "C2:M2",
            f"Direccion:  {self._get_header_company().street}",
            cell_bold,
        )
        worksheet.merge_range("C3:M3", "Libro de Compras", cell_bold)
        worksheet.merge_range(
            "C4:M4",
            (
                f"Desde {self._format_date(self.date_from)}"
                f" Hasta {self._format_date(self.date_to)}"
            ),
            cell_bold,
        )
        
        purchase_groups = self._get_purchase_book_field_groups()
        flat_fields = []
        current_col_index = 0
        color_index = 0 
        last_col_index = 0 
        for group in purchase_groups:
            group_fields = group['fields']
            if not group_fields:
                continue

            header_format = color_formats[color_index % len(color_formats)]
            
            start_col = current_col_index
            num_fields = len(group_fields)
            end_col = start_col + num_fields - 1

            start_col_name = utility.xl_col_to_name(start_col)
            end_col_name = utility.xl_col_to_name(end_col)
            merge_range = f"{start_col_name}6:{end_col_name}6"

            if start_col == end_col:
                worksheet.write(f"{start_col_name}6", group['header'], header_format)
            else:

                worksheet.merge_range(
                    merge_range,
                    group['header'],
                    header_format
                )
            
            for field in group_fields:
                col_index = current_col_index
                
                worksheet.write(6, col_index, field.get("name"), header_format) 
                
                worksheet.set_column(col_index, col_index, 25)
                flat_fields.append(field)
                
                current_col_index += 1
            
            color_index += 1 
        
        last_col_index = current_col_index - 1
                
        name_columns = flat_fields 
        total_idx = 0

        for index, field in enumerate(name_columns):
            
            for index_line, line in enumerate(purchase_book_lines):
                total_idx = (8 + index_line)
                if field["field"] == "index":
                    worksheet.write(INIT_LINES + index_line, index, index_line + 1)
                else:
                    cell_format = cell_formats.get(field.get("format"), workbook.add_format({"locked": True}))
                    worksheet.write(
                        INIT_LINES + index_line, index, line.get(field["field"]), cell_format
                    )

            if field.get("format") == "number":
                col = utility.xl_col_to_name(index)
                worksheet.write_formula(
                total_idx, index, f"=SUM({col}8:{col}{total_idx})", cell_formats.get("number")
            )
        
            if field.get("field") == "igtf":
                worksheet.write(
                total_idx, index, f'=SUM({col}8:{col}{total_idx})', cell_formats.get("number")
            )
        
        self.generate_book_resume(worksheet, total_idx, merge_format, cell_formats, last_col_index)
        
        worksheet.protect(password=password_protection)

        workbook.close()
        return file.getvalue()
        
    def generate_book_resume(self, worksheet, index_to_start, merge_format, cell_formats,last_col_index=5):
        is_purchase = self.report == "purchase"
        header_idx = index_to_start + 2
        resume_headers = self.resume_book_headers()

        for idx, header in enumerate(resume_headers):
            nidx = idx * 2
            worksheet.merge_range(
                header_idx, nidx, header_idx, nidx + 1, header.get("name"), merge_format
            )
            worksheet.write(header_idx + 1, nidx, header.get("headers")[0])
            worksheet.write(header_idx + 1, nidx + 1, header.get("headers")[1])

        moves = self.search_moves()
        if not moves:
            raise UserError(_('There are no moves to show'))
        resume_columns = (
            self._resume_purchase_book_fields(moves)
            if is_purchase
            else self._resume_sale_book_fields(moves)
        )

        for idx, resume in enumerate(resume_columns):
            row_resume = (index_to_start + 4) + idx

            worksheet.write(row_resume, 0, idx + 1)
            worksheet.write(row_resume, 1, resume.get("name"))

            total_line = 0
            for idx_line, line in enumerate(resume.get("values")):
                total_line = idx_line + 2
                worksheet.write(row_resume, idx_line + 2, line, cell_formats.get("number"))

            if resume.get("total"):
                first_row = index_to_start + 5
                for col in range(2, 8):
                    col_letter = chr(ord("A") + col)
                    worksheet.write_formula(
                        row_resume,
                        col,
                        f"=SUM({col_letter}{first_row}:{col_letter}{row_resume})",
                        cell_formats.get("number"),
                    )
                continue

            values = resume.get("values", [0, 0, 0, 0])
            base_total_neto = (values[0] if len(values) > 0 else 0) + (values[2] if len(values) > 2 else 0)
            debit_total_neto = (values[1] if len(values) > 1 else 0) + (values[3] if len(values) > 3 else 0)

            worksheet.write(
                row_resume, 6, base_total_neto, cell_formats.get("number")
            )
            worksheet.write(
                row_resume, 7, debit_total_neto, cell_formats.get("number")
            )

    def _get_sale_book_field_groups(self):
        company = self.company_id
        sale_groups = []

        basic_fields = [
            {"name": "N° operacion", "field": "index",},
            {"name": "Fecha del documento", "field": "document_date", "size": 16},
            {"name": "RIF", "field": "vat", "size": 16},
            {"name": "Nombre/Razón social", "field": "partner_name", "size": None},
            {"name": "Tipo de Documento", "field": "move_type", "size": 16},
            {"name": "N° de Factura", "field": "invoice_number", "size": 16},
            {"name": "N° Nota de Crédito", "field": "credit_note_number", "size": 16},
            {"name": "N° Nota de Débito", "field": "debit_note_number", "size": 16},
            {"name": "N° de control", "field": "correlative", "size": 16},
            {"name": "Tipo de transacción", "field": "transaction_type"},
            {"name": "N° Factura afectada", "field": "number_invoice_affected", "size": 16},
        ]
        sale_groups.append({'header': 'DETALLE DEL DOCUMENTO', 'fields': basic_fields})

        total_fields = [
            {"name": "Total ventas", "field": "total_sales", "format": "number", "size": 16},
            {"name": "Total ventas con IVA", "field": "total_sales_iva", "format": "number", "size": 16},
            {"name": "Total ventas exentas", "field": "total_sales_not_iva", "format": "number", "size": 16},
        ]
        sale_groups.append({'header': 'TOTALES', 'fields': total_fields})

        general_aliquot_fields = [
            {"name": "Base imponible (16%)", "field": "tax_base_general_aliquot", "format": "number", "size": 16},
            {"name": "Alicuota (16%)", "field": "general_aliquot", "format": "percent", "size": 16},
            {"name": "IVA 16%", "field": "amount_general_aliquot", "format": "number", "size": 16},
        ]
        sale_groups.append({'header': 'ALÍCUOTA GENERAL (16%)', 'fields': general_aliquot_fields})
        
        reduced_aliquot_fields = []
        if not company.not_show_reduced_aliquot_sale:
            reduced_aliquot_fields.extend([
                {"name": "Base imponible (8%)", "field": "tax_base_reduced_aliquot", "format": "number"},
                {"name": "Alicuota (8%)", "field": "reduced_aliquot", "format": "percent"},
                {"name": "IVA 8%", "field": "amount_reduced_aliquot", "format": "number"}
            ])

        if reduced_aliquot_fields:
            sale_groups.append({'header': 'ALÍCUOTA REDUCIDA (8%)', 'fields': reduced_aliquot_fields})

        extend_aliquot_fields = []
        if not company.not_show_extend_aliquot_sale:
            extend_aliquot_fields.extend([
                {"name": "Base imponible (31%)", "field": "tax_base_extend_aliquot", "format": "number"},
                {"name": "Alicuota (31%)", "field": "extend_aliquot", "format": "percent"},
                {"name": "IVA 31%", "field": "amount_extend_aliquot", "format": "number"}
            ])
            
        if extend_aliquot_fields:
            sale_groups.append({'header': 'ALÍCUOTA ADICIONAL (31%)', 'fields': extend_aliquot_fields})

        return sale_groups
    

    def _get_purchase_book_field_groups(self):
        company = self.company_id
        purchase_groups = []

        basic_fields = [
            {"name": "N° operacion", "field": "index",},
            {"name": "Fecha del documento", "field": "document_date", "size": 16},
            {"name": "RIF", "field": "vat", "size": 16},
            {"name": "Nombre/Razón social", "field": "partner_name", "size": None},
            {"name": "Tipo de Documento", "field": "move_type", "size": 16},
            {"name": "N° de Factura", "field": "invoice_number", "size": 16},
            {"name": "N° Nota de Crédito", "field": "credit_note_number", "size": 16},
            {"name": "N° Nota de Débito", "field": "debit_note_number", "size": 16},
            {"name": "N° de control", "field": "correlative", "size": 16},
            {"name": "Tipo de transacción", "field": "transaction_type"},
            {"name": "N° Factura afectada", "field": "number_invoice_affected", "size": 16},
        ]
        purchase_groups.append({'header': 'DETALLE DEL DOCUMENTO', 'fields': basic_fields})

        total_fields = [
            {"name": "Total compras", "field": "total_purchases", "format": "number", "size": 16},
            {"name": "Total compras con IVA", "field": "total_purchases_iva", "format": "number", "size": 16},
            {"name": "Total compras exentas", "field": "total_purchases_not_iva", "format": "number", "size": 16},
        ]
        purchase_groups.append({'header': 'TOTALES', 'fields': total_fields})

        national_deductible_fields = []
       
        national_deductible_fields.extend([
            {"name": "Base imponible (16%)", "field": "tax_base_general_aliquot", "format": "number", "size": 16},
            {"name": "Alicuota (16%)", "field": "general_aliquot", "format": "percent", "size": 16},
            {"name": "IVA 16%", "field": "amount_general_aliquot", "format": "number", "size": 16},
        ])
            
        if not company.not_show_reduced_aliquot_purchase:
            national_deductible_fields.extend([
                {"name": "Base imponible (8%)", "field": "tax_base_reduced_aliquot", "format": "number"},
                {"name": "Alicuota (8%)", "field": "reduced_aliquot", "format": "percent"},
                {"name": "IVA 8%", "field": "amount_reduced_aliquot", "format": "number"}
            ])

        if not company.not_show_extend_aliquot_purchase:
            national_deductible_fields.extend([
                {"name": "Base imponible (31%)", "field": "tax_base_extend_aliquot", "format": "number"},
                {"name": "Alicuota (31%)", "field": "extend_aliquot", "format": "percent"},
                {"name": "IVA 31%", "field": "amount_extend_aliquot", "format": "number"}
            ])

        if national_deductible_fields:
            purchase_groups.append({'header': 'COMPRAS NACIONALES', 'fields': national_deductible_fields})

        international_fields = []
        if not company.not_show_general_aliquot_purchase_international:
            international_fields.extend([
                {"name": "Base imponible (16%)", "field": "tax_base_general_aliquot_international", "format": "number"},
                {"name": "Alicuota Int. (16%)", "field": "general_aliquot", "format": "percent"},
                {"name": "IVA Int. 16%", "field": "amount_general_aliquot_international", "format": "number"}
            ])

        if not company.not_show_reduced_aliquot_purchase_international:
            international_fields.extend([
                {"name": "Base imponible (8%)", "field": "tax_base_reduced_aliquot_international", "format": "number"},
                {"name": "Alicuota Int. (8%)", "field": "reduced_aliquot", "format": "percent"},
                {"name": "IVA Int. 8%", "field": "amount_reduced_aliquot_international", "format": "number"}
            ])

        if not company.not_show_extend_aliquot_purchase_international:
            international_fields.extend([
                {"name": "Base imponible (31%)", "field": "tax_base_extend_aliquot_international", "format": "number"},
                {"name": "Alicuota Int. (31%)", "field": "extend_aliquot", "format": "percent"},
                {"name": "IVA Int. 31%", "field": "amount_extend_aliquot_international", "format": "number"}
            ])
        
        international_total_fields = [
        ]

        if not company.not_show_total_purchases_international:
            international_total_fields.append(            
                {"name": "Total compras", "field": "total_purchases_international", "format": "number"},
            )

        if not company.not_show_total_purchases_with_international_iva:
            international_total_fields.append(            
                {"name": "Total compras con IVA", "field": "total_purchases_iva_international", "format": "number"},
            )

        if not company.not_show_exempt_total_purchases:
            international_total_fields.append(            
                {"name": "Total compras exentas", "field": "total_purchases_not_iva_international", "format": "number"},
            )

        if international_total_fields:
            purchase_groups.append({'header': 'TOTALES INTERNACIONALES', 'fields': international_total_fields})

        if international_fields:
            international_fields.insert(0,
                {"name": "Número de Declaración Única de Aduana", "field": "declaration_unique_of_customs"}
            )
            international_fields.insert(1,
                {"name": "Número de expediente de Importación", "field": "import_file_number_purchase_international"}
            )
            international_fields.insert(2,
                {"name": "Valor total de las importaciones definitivas", "field": "amount_import_international", "format": "number"}
            )
            purchase_groups.append({'header': 'COMPRAS INTERNACIONALES', 'fields': international_fields})

        no_deductible_fields = []
        if company.config_deductible_tax:
            if company.no_deductible_general_aliquot_purchase:
                no_deductible_fields.extend([
                    {"name": "Base imponible (16%)", "field": "tax_base_general_aliquot_no_deductible", "format": "number"},
                    {"name": "Alicuota (16%)", "field": "general_aliquot_no_deductible", "format": "percent"},
                    {"name": "Crédito Fisc. (16%)", "field": "amount_general_aliquot_no_deductible", "format": "number"}
                ])

            if company.no_deductible_reduced_aliquot_purchase:
                no_deductible_fields.extend([
                    {"name": "Base imponible (8%)", "field": "tax_base_reduced_aliquot_no_deductible", "format": "number"},
                    {"name": "Alicuota (8%)", "field": "reduced_aliquot_no_deductible", "format": "percent"},
                    {"name": "Crédito Fisc. (8%)", "field": "amount_reduced_aliquot_no_deductible", "format": "number"}
                ])

            if company.no_deductible_extend_aliquot_purchase:
                no_deductible_fields.extend([
                    {"name": "Base imponible (31%)", "field": "tax_base_extend_aliquot_no_deductible", "format": "number"},
                    {"name": "Alicuota (31%)", "field": "extend_aliquot_no_deductible", "format": "percent"},
                    {"name": "Crédito Fisc. (31%)", "field": "amount_extend_aliquot_no_deductible", "format": "number"}
                ])

        if no_deductible_fields:
            purchase_groups.append({'header': 'IMPUESTOS NO DEDUCIBLES', 'fields': no_deductible_fields})

        
        return purchase_groups
