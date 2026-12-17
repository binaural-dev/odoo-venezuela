from odoo import fields, models, api, _
from odoo.exceptions import UserError, ValidationError
from odoo.tools.sql import column_exists, create_column

# Account types allowed for the IGTF rounding difference (profit and loss accounts).
IGTF_ROUNDING_ACCOUNT_TYPES = ["income", "income_other", "expense", "expense_direct_cost"]


class ResCompany(models.Model):
    _inherit = "res.company"

    def _auto_init(self):
        """Ticket 88205: the first time the column of `revalorize_alter_mode` is created, each company takes
        the mode equivalent to the old check `revalorize_payments_vef` (checked = payments kept the historic
        alternate amount -> Active; unchecked = rate of the later date -> Disabled).

        It does not depend on the module version: it runs on the update that creates the column, whatever
        version the database comes from, and never again (it does not overwrite what the user chooses later).
        Without the old column (new install) the ORM creates the column with its default (Disabled).
        The old column is dropped by Odoo at the end of that update, because the field no longer exists."""
        cr = self.env.cr
        if (not column_exists(cr, "res_company", "revalorize_alter_mode")
                and column_exists(cr, "res_company", "revalorize_payments_vef")):
            create_column(cr, "res_company", "revalorize_alter_mode", "varchar")
            cr.execute(
                """
                UPDATE res_company
                   SET revalorize_alter_mode = CASE WHEN COALESCE(revalorize_payments_vef, false)
                                                    THEN 'active' ELSE 'inactive' END
                """
            )
        return super()._auto_init()

    customer_account_igtf_id = fields.Many2one(
        "account.account", domain=[("account_type", "=", "liability_current"),], copy=False
    )
    supplier_account_igtf_id = fields.Many2one(
        "account.account", domain=[("account_type", "=", "expense")],copy=False
    )
    igtf_percentage = fields.Float(string="IGTF Percentage", default=3.00,copy=False)

    show_igtf_suggested_account_move = fields.Boolean(default=False,copy=False)
    show_igtf_suggested_sale_order = fields.Boolean(default=False,copy=False)

    advance_payment_igtf_journal_id = fields.Many2one(
        "account.journal",
        string="Advance Payment IGTF Journal",
        help="Journal used for advance payments with IGTF",copy=False
    )

    advance_customer_account_id = fields.Many2one(
        "account.account",
        string="Advance Customer Account",
        domain = [ ('account_type', '=', 'liability_current'),("is_advance_account", "=", True),('reconcile','=',True)],
        help="Account used for advance payments from customers",copy=False
    )

    advance_supplier_account_id = fields.Many2one(
        "account.account",
        string="Advance Supplier Account",
        domain = [('account_type', '=', 'asset_current'),("is_advance_account", "=", True),('reconcile','=',True)],
        help="Account used for advance payments to suppliers",copy=False
    )

    revalorize_alter_mode = fields.Selection(
        [("active", "Active"), ("inactive", "Disabled"), ("mixed", "Mixed")],
        string="Alternate currency conversion adjustment",
        default="inactive",
        required=True,
        copy=False,
        help="Defines how new advances in Bs are registered, through the payment check «Keep historic alternate "
             "amount». When an advance is applied to an invoice in another currency, that payment check rules: "
             "checked = historic alternate amount, unchecked = rate of the later date between the invoice and the "
             "advance. The Bs of the advance never change.\n"
             "- Active: new advances are registered with the check marked (historic).\n"
             "- Disabled: new advances are registered with the check unmarked (conversion adjustment).\n"
             "- Mixed: the user chooses when applying the advance; the payment check is the proposed option.\n"
             "Changing this setting does not change the advances already registered.",
    )

    not_show_igtf_sale_order = fields.Boolean(default=False)
    not_show_igtf_purchase_order = fields.Boolean(default=False)

    igtf_rounding_diff_enabled = fields.Boolean(
        string="IGTF Rounding Difference Accounts",
        copy=False,
        default=False,
        help="When a payment with IGTF leaves a few bolivars of difference only because the "
             "dollars (or euros) are rounded to cents, post that difference in its own line "
             "(in the accounts below) inside the same payment, so the IGTF keeps its exact "
             "value (currency x rate of the day) and the entry always balances. When it is "
             "off, the difference stays in the IGTF line as before.",
    )
    igtf_rounding_diff_customer_account_id = fields.Many2one(
        "account.account",
        string="Customer IGTF Rounding Difference Account",
        domain=[("account_type", "in", IGTF_ROUNDING_ACCOUNT_TYPES)],
        copy=False,
        help="Account for the IGTF rounding difference of payments from customers. It must be a "
             "profit and loss account: Income, Other Income, Expense or Direct Costs. It is not reconciled.",
    )
    igtf_rounding_diff_supplier_account_id = fields.Many2one(
        "account.account",
        string="Supplier IGTF Rounding Difference Account",
        domain=[("account_type", "in", IGTF_ROUNDING_ACCOUNT_TYPES)],
        copy=False,
        help="Account for the IGTF rounding difference of payments to suppliers. It must be a "
             "profit and loss account: Income, Other Income, Expense or Direct Costs. It is not reconciled.",
    )

    @api.constrains(
        "igtf_rounding_diff_enabled",
        "igtf_rounding_diff_customer_account_id",
        "igtf_rounding_diff_supplier_account_id",
    )
    def _check_igtf_rounding_diff_accounts(self):
        for company in self:
            if company.igtf_rounding_diff_enabled and not (
                company.igtf_rounding_diff_customer_account_id
                and company.igtf_rounding_diff_supplier_account_id
            ):
                raise ValidationError(_(
                    "To record the IGTF rounding difference you must set both the customer "
                    "and the supplier account."
                ))
            for account in (
                company.igtf_rounding_diff_customer_account_id
                | company.igtf_rounding_diff_supplier_account_id
            ):
                if company not in account.company_ids:
                    raise ValidationError(_(
                        "The IGTF rounding difference account %(account)s does not belong to "
                        "the company %(company)s.",
                        account=account.display_name, company=company.display_name,
                    ))
                if account.account_type not in IGTF_ROUNDING_ACCOUNT_TYPES:
                    raise ValidationError(_(
                        "The IGTF rounding difference accounts must be Income, Other Income, "
                        "Expense or Direct Costs accounts. %(account)s is not.",
                        account=account.display_name,
                    ))

    @api.onchange('advance_customer_account_id','advance_supplier_account_id')
    def _onchange_default_igtf_account(self):
        for rec in self:

            if self.env.context.get('install_mode') or self.env.context.get('skip_check'):
                return
            if rec.advance_customer_account_id and not rec.advance_customer_account_id.is_advance_account:
                raise UserError(_("The account for Advance Customer Account must be type liability_current, is_advance_account and reconciliable"))
            
            if rec.advance_supplier_account_id and not rec.advance_supplier_account_id.is_advance_account:
                raise UserError(_("The account for Advance Supplier Account must be type asset_current, is_advance_account and reconciliable"))

    