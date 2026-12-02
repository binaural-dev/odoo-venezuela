from odoo import fields, models, api, _
from odoo.exceptions import ValidationError


class PosPaymentMethod(models.Model):
    _inherit = "pos.payment.method"

    code_fiscal_printer = fields.Char(size=2, default="01")

    @api.constrains('code_fiscal_printer', 'apply_igtf')
    def _check_igtf_fiscal_code(self):
        if 'apply_igtf' not in self._fields:
            return
        for record in self:
            if not record.apply_igtf or not record.code_fiscal_printer:
                continue
            if not record.code_fiscal_printer.isdigit() or not (20 <= int(record.code_fiscal_printer) <= 24):
                raise ValidationError(_(
                    "Payment method '%(name)s' has IGTF enabled. "
                    "The Fiscal Printer Code must be between 20 and 24. "
                    "Current value: '%(code)s'.",
                    name=record.name, code=record.code_fiscal_printer,
                ))
