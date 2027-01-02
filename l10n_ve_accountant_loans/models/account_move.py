from odoo import Command, api, fields, models

from .account_loan import ENTRY_TYPES


class AccountMove(models.Model):
    _inherit = "account.move"

    loan_entry_type = fields.Selection(ENTRY_TYPES, string="Loan Entry Type", copy=False, readonly=True)
    loan_installment_rate = fields.Float(
        string="Loan Installment Rate",
        digits="Tasa",
        copy=False,
        readonly=True,
        help="Rate used to value this loan entry.",
    )

    def _post(self, soft=True):
        loan_moves = self.filtered(
            lambda m: m.state == "draft" and m.loan_entry_type in ("interest", "payment", "reclass") and m.loan_id
        )
        for move in loan_moves:
            move._loan_refresh_before_post()
        # The standard closes the loan as soon as every installment has its entry posted: without a
        # payment journal the debt is still open, so it stays running.
        manual = self.loan_id.filtered(
            lambda l: l.rate_currency_id and l.state == "running" and not l.payment_journal_id
        )
        posted = super()._post(soft)
        manual.state = "running"
        for move in loan_moves.filtered(lambda m: m.state == "posted" and m.loan_entry_type in ("interest", "payment")):
            # The projected rate of the plan is replaced by the real one of the installment.
            move.generating_loan_line_id.rate = move.loan_installment_rate
        # With a payment journal, posting the installment amortizes the debt (reconciles the payment).
        for line in posted.filtered(
            lambda m: m.loan_entry_type in ("interest", "payment") and m.loan_id.payment_journal_id
        ).generating_loan_line_id:
            line.loan_id._reconcile_installment(line)
        for move in posted.filtered(lambda m: m.loan_entry_type == "reclass" and m.loan_id.is_foreign_loan):
            move.loan_id._reconcile_reclassification(move)
        posted.loan_id._close_if_settled()
        return posted

    def _loan_refresh_before_post(self):
        """Replace the plan rate with the exact BCV rate of the installment day and recompute the
        amounts of the entry before posting it."""
        self.ensure_one()
        loan = self.loan_id
        line = self.generating_loan_line_id
        rate = loan._get_installment_rate(line, self.date)
        if self.loan_entry_type == "interest":
            values = loan._prepare_interest_move_values(line, rate)
        elif self.loan_entry_type == "payment":
            values = loan._prepare_payment_move_values(line, rate)
        else:
            values = loan._prepare_reclassification_move_values(line, rate)
        keep = ("loan_installment_rate", "foreign_rate", "foreign_inverse_rate", "line_ids")
        write_values = {key: values[key] for key in keep if key in values}
        # The lines are rebuilt: keep the analytic distribution set on the draft entry.
        analytic = {l.account_id.id: l.analytic_distribution for l in self.line_ids if l.analytic_distribution}
        for command in write_values["line_ids"]:
            if command[2]["account_id"] in analytic:
                command[2]["analytic_distribution"] = analytic[command[2]["account_id"]]
        write_values["line_ids"] = [Command.clear()] + write_values["line_ids"]
        self.write(write_values)
