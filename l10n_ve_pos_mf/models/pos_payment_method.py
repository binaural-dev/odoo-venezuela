import re

from odoo import fields, models, api, _
from odoo.exceptions import ValidationError

# Códigos de medio de pago que la máquina fiscal TFHKA reserva para divisas
# (manual HKA V8.5.0). Con el Flag 50 en 00 los rechaza y con 01 cobra el IGTF.
FOREIGN_CURRENCY_FISCAL_CODES = range(20, 25)


def is_foreign_currency_fiscal_code(code):
    """Indica si ``code`` es un código fiscal de divisa (20-24).

    Igual que ``TfhkaDriver._isDivisaPaymentMethod``: solo cuentan los dígitos,
    así que ``"2"`` es el ``02`` y ``" 20"`` es el ``20``.
    """
    digits = re.sub(r"\D", "", code or "")
    return bool(digits) and int(digits) in FOREIGN_CURRENCY_FISCAL_CODES


def _foreign_code_message(method, code):
    return _(
        "The payment method “%(method)s” has the fiscal code "
        "%(code)s, which the fiscal printer reserves for foreign "
        "currency payments with IGTF. Enable “Apply IGTF” on the "
        "payment method currency settings or use a local currency code (01-19).",
        method=method.display_name,
        code=code,
    )


class PosPaymentMethod(models.Model):
    _inherit = "pos.payment.method"

    code_fiscal_printer = fields.Char(
        string="Código Fiscal Printer",
        size=2,
        default="01",
        help="Payment method code for the TFHKA fiscal printer (01-24). It is "
             "the code of the payments in the register currency and of the "
             "currencies without their own code in the currency settings.\n\n"
             "  • 01-19 = Local currency payment methods, without IGTF "
             "(01 = Cash, 02 = Check, 03 = Credit card, 04 = Debit card, "
             "05 = Food voucher, 06 = Bank transfer, 07 = Bank deposit, "
             "08 = Mobile payment).\n"
             "  • 20-24 = Foreign currency payment methods. They require "
             "\"Apply IGTF\" in the currency settings: without it, a fiscal "
             "printer with IGTF disabled rejects them and voids the invoice, "
             "and one with IGTF enabled charges an IGTF the PoS did not "
             "charge.\n\n"
             "IMPORTANT: The code must be registered in the fiscal printer."
    )

    def _get_fiscal_code(self, currency=None):
        """Fiscal printer code of a payment made with this method in
        ``currency``: the one of the method and currency settings when it has
        one, the code of the method otherwise."""
        self.ensure_one()
        setting = self._get_currency_settings(currency) if currency else False
        return (setting and setting.code_fiscal_printer) or self.code_fiscal_printer or False

    @api.model
    def _load_pos_data_fields(self, config):
        fields_list = list(super()._load_pos_data_fields(config))
        if fields_list and "code_fiscal_printer" not in fields_list:
            fields_list.append("code_fiscal_printer")
        return fields_list

    @api.constrains("code_fiscal_printer", "currency_setting_ids")
    def _check_foreign_currency_fiscal_code_igtf(self):
        """A foreign currency fiscal code (20-24) on the method needs currency
        settings, which check it against ``apply_igtf``. Without settings the
        payments with that code are never charged IGTF.
        """
        for method in self:
            if not is_foreign_currency_fiscal_code(method.code_fiscal_printer):
                continue
            if method.currency_setting_ids:
                method.currency_setting_ids._check_foreign_currency_fiscal_code_igtf()
                continue
            raise ValidationError(_foreign_code_message(method, method.code_fiscal_printer))
