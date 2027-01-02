from odoo import _, models
from odoo.exceptions import UserError


class AccountLoanCloseWizard(models.TransientModel):
    _inherit = "account.loan.close.wizard"

    def action_save(self):
        loan = self.loan_id
        if (
            loan.rate_currency_id
            and not loan.payment_journal_id
            and loan.currency_id.compare_amounts(loan.pending_debt, 0.0) > 0
        ):
            raise UserError(
                _(
                    "The loan still owes %(amount)s. Register the payment and reconcile it with the loan "
                    "entries before closing it.",
                    amount=loan.currency_id.format(loan.pending_debt),
                )
            )
        return super().action_save()
