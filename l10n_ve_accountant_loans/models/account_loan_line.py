from odoo import api, fields, models
from odoo.tools import float_is_zero


class AccountLoanLine(models.Model):
    _inherit = "account.loan.line"

    currency_id = fields.Many2one(related="loan_id.loan_currency_id")
    alternate_currency_id = fields.Many2one(related="loan_id.alternate_currency_id")
    rate = fields.Float(
        string="Rate",
        digits="Tasa",
        help="Company currency per 1 unit of the foreign currency. Projected until the entries of "
        "the installment are posted; then it is replaced by the real rate of that day.",
    )
    principal_alt = fields.Float(
        string="Principal (alternate)",
        compute="_compute_alt_amounts",
        store=True,
        digits=(16, 6),  # unrounded: the totals add each installment converted with its rate
    )
    interest_alt = fields.Float(
        string="Interest (alternate)",
        compute="_compute_alt_amounts",
        store=True,
        digits=(16, 6),  # unrounded: the totals add each installment converted with its rate
    )
    payment_alt = fields.Float(
        string="Payment (alternate)",
        compute="_compute_alt_amounts",
        store=True,
        digits=(16, 6),  # unrounded: the totals add each installment converted with its rate
    )
    outstanding_balance_alt = fields.Float(
        string="Balance (alternate)",
        compute="_compute_outstanding_balance_alt",
        digits=(16, 6),
    )

    def _is_skipped(self):
        """"Skip until" includes the given date (the standard excludes it)."""
        self.ensure_one()
        skip = self.loan_id.skip_until_date
        return bool(skip) and self.date <= skip

    def _detach_posted_moves(self):
        """The lines of the plan cascade on their entries: an entry that was ever posted must
        survive the removal of the plan, so it is unlinked from its installment first."""
        moves = self.generated_move_ids.filtered("posted_before")
        moves.write({"generating_loan_line_id": False, "is_loan_payment_move": False})

    def unlink(self):
        self._detach_posted_moves()
        return super().unlink()

    @api.depends("principal", "interest", "rate", "loan_id.loan_currency_id", "loan_id.alternate_currency_id")
    def _compute_alt_amounts(self):
        for line in self:
            loan = line.loan_id
            line.principal_alt = loan._to_alternate(line.principal, line.rate)
            line.interest_alt = loan._to_alternate(line.interest, line.rate)
            line.payment_alt = loan._to_alternate(line.principal + line.interest, line.rate)

    @api.depends("outstanding_balance", "rate", "loan_id.loan_currency_id", "loan_id.alternate_currency_id")
    def _compute_outstanding_balance_alt(self):
        for line in self:
            line.outstanding_balance_alt = line.loan_id._to_alternate(line.outstanding_balance, line.rate)

    @api.depends("generated_move_ids.state", "interest", "date", "loan_id.state")
    def _compute_is_payment_move_posted(self):
        super()._compute_is_payment_move_posted()
        today = fields.Date.context_today(self)
        for line in self:
            loan = line.loan_id
            # Without interest there is no interest entry (the one marking the installment): the
            # installment counts as attended once its date arrives.
            if (
                loan.rate_currency_id
                and loan.state == "running"
                and not loan.payment_journal_id
                and float_is_zero(line.interest, precision_rounding=loan.currency_id.rounding)
            ):
                line.is_payment_move_posted = line.date <= today
