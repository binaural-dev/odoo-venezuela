from odoo import _, api, fields, models

from ..utils.utils_public_entity import (
    STAMP_BASE_SELECTION,
    check_social_resp_rate,
    check_stamp_rate,
)


class ResCompany(models.Model):
    _inherit = "res.company"

    tax_authorities_logo = fields.Image(max_width=128, max_height=128)
    tax_authorities_name = fields.Char()
    economic_activity_number = fields.Char()

    iva_supplier_retention_journal_id = fields.Many2one(
        "account.journal",
        string="Journal for Supplier I.V.A Retentions",
    )
    iva_customer_retention_journal_id = fields.Many2one(
        "account.journal",
        string="Journal for Customer I.V.A Retentions",
    )

    islr_supplier_retention_journal_id = fields.Many2one(
        "account.journal",
        string="Journal for Supplier I.S.L.R Retentions",
    )
    islr_customer_retention_journal_id = fields.Many2one(
        "account.journal",
        string="Journal for Customer I.S.L.R Retentions",
    )

    municipal_supplier_retention_journal_id = fields.Many2one(
        "account.journal",
        string="Journal for Supplier Municipal Retentions",
    )
    municipal_customer_retention_journal_id = fields.Many2one(
        "account.journal",
        string="Journal for Customer Municipal Retentions",
    )

    stamp_supplier_retention_journal_id = fields.Many2one(
        "account.journal",
        string="Journal for Supplier Stamp Tax (1x1000) Retentions",
    )
    stamp_customer_retention_journal_id = fields.Many2one(
        "account.journal",
        string="Journal for Customer Stamp Tax (1x1000) Retentions",
        domain="[('type', '=', 'bank'), ('is_public_entity_retention', '=', True)]",
    )

    social_resp_supplier_retention_journal_id = fields.Many2one(
        "account.journal",
        string="Journal for Supplier Social Responsibility Retentions",
    )
    social_resp_customer_retention_journal_id = fields.Many2one(
        "account.journal",
        string="Journal for Customer Social Responsibility Retentions",
        domain="[('type', '=', 'bank'), ('is_public_entity_retention', '=', True)]",
    )

    stamp_default_rate = fields.Float(
        string="Default Stamp Tax Rate (per thousand)",
        digits=(16, 2),
        default=1.0,
        help="Rate, per thousand, proposed for the stamp tax (1x1000) on the contacts that"
        " withhold it. It can be changed on each contact and on each invoice.",
    )
    stamp_default_base = fields.Selection(
        STAMP_BASE_SELECTION,
        string="Default Stamp Tax Base",
        default="base_minus_advance",
        help="Amount of the invoice on which the stamp tax (1x1000) is calculated. It can be"
        " changed on each contact and on each invoice.",
    )
    social_resp_default_rate = fields.Float(
        string="Default Social Responsibility Percentage",
        digits=(16, 2),
        default=3.0,
        help="Percentage of the taxable base proposed for the social responsibility"
        " commitment. Each contract sets it between 1% and 5%; it can be changed on each"
        " contact and on each invoice.",
    )

    condition_withholding_id = fields.Many2one(
        "account.withholding.type",
        string="The condition of this taxpayer requires the withholding of",
    )

    code_visible = fields.Boolean(string="See payment concept code")

    hide_patent_columns_extra = fields.Boolean(
        string="Hide extra columns in Patent Municipal Report related to advances",
        default=False,
    )
    create_retentions_of_suppliers_in_draft = fields.Boolean(
        string="Create Suppliers Retentions in Draft", default=False
    )

    hide_issue_date_of_municipal_withholding_receipt = fields.Boolean('Hide issue date of municipal withholding receipt',default=False)
    
    text_header_1_municipal_retention = fields.Text(
        string="Header 1 for voucher of municipal retention", 
        default="Comprobante emitido en cumplimiento de la Providencia Administrativa N° 001-2024 sobre la Designación de Sujetos Pasivos Especiales y Agentes de Retención del Impuesto sobre Actividades Económicas,"
    )
    text_header_2_municipal_retention = fields.Text(
        string="Header 2 for voucher of municipal retention", 
        default="Industria, Comercio, Servicios o de Índole Similar en el Municipio Libertador del Distrito Capital, publicada en la Gaceta Municipal N° 5030 del 08/02/2024."
    )

    auto_fill_retention_amount_iva = fields.Boolean(
        string="Auto-fill IVA Client Retention Amount", default=False
    )

    islr_prioritize_product_subtotal_base = fields.Boolean(
        string="ISLR: prioritize product subtotal as automatic base (suppliers)",
        default=False,
        help=(
            "For SUPPLIER invoices only (task #82491): when an invoice mixes"
            " goods with a single service that carries an ISLR withholding"
            " concept: by default (disabled) the automatic calculation uses"
            " the whole invoice subtotal as the withholding base (the goods"
            " are deemed necessary for the service, per the regulation). If"
            " enabled, the automatic calculation uses only that"
            " product/service's own subtotal instead. Either way, the"
            " taxable base can always be edited by hand line by line to use"
            " whichever criterion is needed, regardless of this setting - it"
            " only decides what gets proposed automatically. Client ISLR"
            " retentions are never affected by this setting. When 2 or more"
            " products/services carry an ISLR concept on the same invoice,"
            " each one always uses its own subtotal, regardless of this"
            " setting."
        ),
    )

    use_parent_retention_sequence = fields.Boolean(
        string="Use the parent company retention sequence",
        default=False,
        help=(
            "Only for branches (companies with a parent company). When"
            " enabled, the IVA, ISLR and municipal retention voucher numbers"
            " of this branch are taken from the parent company sequences"
            " instead of creating independent ones, so every branch sharing"
            " the same tax ID uses a single correlative. Ignored if the tax"
            " ID (VAT) differs from the parent company's. Disabled by"
            " default: each branch keeps its own sequence."
        ),
    )

    @api.constrains("stamp_default_rate", "social_resp_default_rate")
    def _check_public_entity_default_rates(self):
        for company in self:
            check_stamp_rate(company.stamp_default_rate, _("Company %s", company.name))
            check_social_resp_rate(
                company.social_resp_default_rate, _("Company %s", company.name)
            )

    @api.model_create_multi
    def create(self, vals_list):
        # The core only copies res.company fields to new branches, not the fiscal
        # fields stored on the partner, so they are propagated here, only to the new branches.
        companies = super().create(vals_list)
        for branch in companies.filtered("parent_id"):
            root_partner = branch.root_id.partner_id
            root_partner._l10n_ve_propagate_fiscal_fields_to_branches(
                root_partner._l10n_ve_root_fiscal_values(), branches=branch
            )
        return companies

    def write(self, vals):
        if "condition_withholding_id" in vals:
            for company in self:
                if company.partner_id:
                    company.partner_id.write(
                        {"withholding_type_id": vals["condition_withholding_id"]}
                    )
        return super().write(vals)

    