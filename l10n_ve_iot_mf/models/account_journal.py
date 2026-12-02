from odoo import api, fields, models, _
from odoo.exceptions import ValidationError

from ..constants import IGTF_FISCAL_CODES


class AccountJournal(models.Model):
    _inherit = "account.journal"

    payment_method = fields.Char(size=2, default="01")

    @api.constrains('payment_method', 'is_igtf')
    def _check_igtf_payment_method(self):
        if 'is_igtf' not in self._fields:
            return
        for record in self:
            if not record.is_igtf:
                continue
            code = record.payment_method
            if code not in IGTF_FISCAL_CODES:
                raise ValidationError(_(
                    "Journal '%(name)s' has \"Is a IGTF journal?\" enabled. "
                    "The \"Payment Method\" must be a code between 20 and 24. "
                    "Current value: '%(code)s'.",
                    name=record.name, code=code or "",
                ))
