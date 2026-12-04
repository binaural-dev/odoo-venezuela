from odoo import api, fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    iva_supplier_retention_journal_id = fields.Many2one(
        related="company_id.iva_supplier_retention_journal_id", readonly=False
    )
    iva_customer_retention_journal_id = fields.Many2one(
        related="company_id.iva_customer_retention_journal_id", readonly=False
    )

    islr_supplier_retention_journal_id = fields.Many2one(
        related="company_id.islr_supplier_retention_journal_id", readonly=False
    )
    islr_customer_retention_journal_id = fields.Many2one(
        related="company_id.islr_customer_retention_journal_id", readonly=False
    )

    municipal_supplier_retention_journal_id = fields.Many2one(
        related="company_id.municipal_supplier_retention_journal_id", readonly=False
    )
    municipal_customer_retention_journal_id = fields.Many2one(
        related="company_id.municipal_customer_retention_journal_id", readonly=False
    )

    stamp_supplier_retention_journal_id = fields.Many2one(
        related="company_id.stamp_supplier_retention_journal_id", readonly=False
    )
    stamp_customer_retention_journal_id = fields.Many2one(
        related="company_id.stamp_customer_retention_journal_id", readonly=False
    )

    social_resp_supplier_retention_journal_id = fields.Many2one(
        related="company_id.social_resp_supplier_retention_journal_id", readonly=False
    )
    social_resp_customer_retention_journal_id = fields.Many2one(
        related="company_id.social_resp_customer_retention_journal_id", readonly=False
    )

    stamp_default_rate = fields.Float(
        related="company_id.stamp_default_rate", readonly=False
    )
    stamp_default_base = fields.Selection(
        related="company_id.stamp_default_base", readonly=False
    )
    social_resp_default_rate = fields.Float(
        related="company_id.social_resp_default_rate", readonly=False
    )

    code_visible = fields.Boolean(
        related="company_id.code_visible", readonly=False)

    hide_patent_columns_extra = fields.Boolean(
        related="company_id.hide_patent_columns_extra", readonly=False
    )

    create_retentions_of_suppliers_in_draft = fields.Boolean(
        related="company_id.create_retentions_of_suppliers_in_draft",
        readonly=False,
    )

    hide_issue_date_of_municipal_withholding_receipt = fields.Boolean('Hide issue date of municipal withholding receipt',
        related='company_id.hide_issue_date_of_municipal_withholding_receipt', 
        readonly=False)

    auto_fill_retention_amount_iva = fields.Boolean(
        related="company_id.auto_fill_retention_amount_iva", readonly=False
    )

    islr_prioritize_product_subtotal_base = fields.Boolean(
        related="company_id.islr_prioritize_product_subtotal_base", readonly=False
    )

    use_parent_retention_sequence = fields.Boolean(
        related="company_id.use_parent_retention_sequence", readonly=False
    )
    company_parent_id = fields.Many2one(related="company_id.parent_id")
