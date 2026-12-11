from odoo import fields, models, api, _
from odoo.exceptions import UserError, ValidationError

# Account types allowed for the IGTF rounding difference (profit and loss accounts).
IGTF_ROUNDING_ACCOUNT_TYPES = ["income", "income_other", "expense", "expense_direct_cost"]


class ResCompany(models.Model):
    _inherit = "res.company"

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

    revalorize_payments_vef = fields.Boolean(
        copy=False, default=False,
        help="Obsoleto (ticket 88205): lo reemplaza revalorize_alter_mode. Se conserva solo para migrar.",
    )

    revalorize_alter_mode = fields.Selection(
        [("active", "Activo"), ("inactive", "Desactivado"), ("mixed", "Mixto")],
        string="Ajuste de Conversión de moneda alterna",
        default="inactive",
        required=True,
        copy=False,
        help="Define cómo se valora en la moneda alterna un anticipo en Bs al aplicarlo en una factura en otra moneda. "
             "Los Bs del anticipo no cambian: lo que cambia es su equivalente en la moneda alterna.\n"
             "- Activo: siempre histórico (el monto alterno del día del anticipo, sin ajustar nada).\n"
             "- Desactivado: siempre a la tasa de la fecha mayor entre la factura y el anticipo (Ajuste de "
             "Conversión).\n"
             "- Mixto: nace histórico (según el check «Conservar monto alterno histórico» del pago) y el usuario "
             "puede cambiarlo al aplicar el anticipo.",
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

    