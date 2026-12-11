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
        digits=(16, 6),  # sin redondear: los totales suman cada cuota convertida con su tasa
    )
    interest_alt = fields.Float(
        string="Interest (alternate)",
        compute="_compute_alt_amounts",
        store=True,
        digits=(16, 6),  # sin redondear: los totales suman cada cuota convertida con su tasa
    )
    payment_alt = fields.Float(
        string="Payment (alternate)",
        compute="_compute_alt_amounts",
        store=True,
        digits=(16, 6),  # sin redondear: los totales suman cada cuota convertida con su tasa
    )
    outstanding_balance_alt = fields.Float(
        string="Balance (alternate)",
        compute="_compute_outstanding_balance_alt",
        digits=(16, 6),
    )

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
            # Sin interés no hay asiento de intereses (el que marca la cuota): la cuota cuenta
            # como atendida cuando llega su fecha.
            if (
                loan.rate_currency_id
                and loan.state == "running"
                and not loan.payment_journal_id
                and float_is_zero(line.interest, precision_rounding=loan.currency_id.rounding)
            ):
                line.is_payment_move_posted = line.date <= today
