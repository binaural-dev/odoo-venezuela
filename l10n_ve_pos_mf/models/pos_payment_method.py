from odoo import fields, models, api, _
from odoo.exceptions import ValidationError

from odoo.addons.l10n_ve_iot_mf.constants import IGTF_FISCAL_CODES


class PosPaymentMethod(models.Model):
    _inherit = "pos.payment.method"

    code_fiscal_printer = fields.Char(size=2, default="01")

    @api.constrains('code_fiscal_printer', 'apply_igtf')
    def _check_igtf_fiscal_code(self):
        if 'apply_igtf' not in self._fields:
            return
        for record in self:
            if not record.apply_igtf:
                continue
            code = record.code_fiscal_printer
            if code not in IGTF_FISCAL_CODES:
                raise ValidationError(_(
                    "Payment method '%(name)s' has \"Apply Igtf\" enabled. "
                    "The \"Code Fiscal Printer\" must be a code between 20 and 24. "
                    "Current value: '%(code)s'.",
                    name=record.name, code=code or "",
                ))
