from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    customer_account_igtf_id = fields.Many2one(
        "account.account",
        string="Customer IGTF Account",
        related="company_id.customer_account_igtf_id",
        readonly=False,
    )

    supplier_account_igtf_id = fields.Many2one(
        "account.account",
        string="Supplier IGTF Account",
        related="company_id.supplier_account_igtf_id",
        readonly=False,
    )

    igtf_percentage = fields.Float(
        string="IGTF Percentage",
        related="company_id.igtf_percentage",
        readonly=False,
    )

    show_igtf_suggested_account_move = fields.Boolean(
        related="company_id.show_igtf_suggested_account_move", readonly=False
    )
    show_igtf_suggested_sale_order = fields.Boolean(
        related="company_id.show_igtf_suggested_sale_order", readonly=False
    )

    advance_payment_igtf_journal_id = fields.Many2one(
        related="company_id.advance_payment_igtf_journal_id", readonly=False, store=True
    )

    advance_customer_account_id = fields.Many2one(
        related="company_id.advance_customer_account_id", readonly=False, store=True
    )
    advance_supplier_account_id = fields.Many2one(
        related="company_id.advance_supplier_account_id", readonly=False, store=True
    )

    revalorize_payments_vef = fields.Boolean(
        related="company_id.revalorize_payments_vef", readonly=False, store=True
    )

    not_show_igtf_sale_order = fields.Boolean(
        related="company_id.not_show_igtf_sale_order", readonly=False
    )
    not_show_igtf_purchase_order = fields.Boolean(
        related="company_id.not_show_igtf_purchase_order", readonly=False
    )

    igtf_rounding_diff_enabled = fields.Boolean(
        related="company_id.igtf_rounding_diff_enabled", readonly=False
    )
    igtf_rounding_diff_customer_account_id = fields.Many2one(
        related="company_id.igtf_rounding_diff_customer_account_id", readonly=False
    )
    igtf_rounding_diff_supplier_account_id = fields.Many2one(
        related="company_id.igtf_rounding_diff_supplier_account_id", readonly=False
    )
