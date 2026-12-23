from odoo import fields, models


class AccountTax(models.Model):
    _inherit = "account.tax"

    fiscal_code = fields.Integer(
        string="Fiscal Code (MF)",
        default=0,
        help="Code for the TFHKA fiscal printer: 0=Exempt, 1=General VAT, "
        "2=Reduced VAT, 3=Additional VAT",
    )
