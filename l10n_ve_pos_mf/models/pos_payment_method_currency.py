from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .pos_payment_method import _foreign_code_message, is_foreign_currency_fiscal_code


class PosPaymentMethodCurrency(models.Model):
    _inherit = "pos.payment.method.currency"

    code_fiscal_printer = fields.Char(
        string="Código Fiscal Printer",
        size=2,
        help="Código de la máquina fiscal TFHKA (01-24) de los pagos hechos en "
        "esta moneda con este método. Vacío: se usa el código del método.",
    )

    @api.model
    def _load_pos_data_fields(self, config):
        fields_list = list(super()._load_pos_data_fields(config))
        if "code_fiscal_printer" not in fields_list:
            fields_list.append("code_fiscal_printer")
        return fields_list

    @api.constrains("code_fiscal_printer", "apply_igtf", "payment_method_id")
    def _check_foreign_currency_fiscal_code_igtf(self):
        """A foreign currency fiscal code (20-24), own or inherited from the
        method, needs ``apply_igtf`` in the setting. Without ``l10n_ve_pos_igtf``
        the PoS never charges IGTF, so such a code is never valid.
        """
        has_igtf_field = "apply_igtf" in self._fields
        for setting in self:
            code = setting.code_fiscal_printer or setting.payment_method_id.code_fiscal_printer
            if not is_foreign_currency_fiscal_code(code):
                continue
            if has_igtf_field and setting.apply_igtf:
                continue
            raise ValidationError(_foreign_code_message(setting.payment_method_id, code))
