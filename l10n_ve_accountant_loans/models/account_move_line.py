from odoo import models


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    def copy_data(self, default=None):
        """A reversal negates the balance but copies the alternate currency adjustments of the
        loan entries as they are, which doubles the alternate amount instead of cancelling it:
        swap them. The swap happens on the copied values so the reversal is born balanced."""
        vals_list = super().copy_data(default)
        if "move_reverse_cancel" in self.env.context:
            for line, vals in zip(self, vals_list):
                if line.move_id.loan_entry_type:
                    vals["foreign_debit_adjustment"] = line.foreign_credit_adjustment
                    vals["foreign_credit_adjustment"] = line.foreign_debit_adjustment
        return vals_list
