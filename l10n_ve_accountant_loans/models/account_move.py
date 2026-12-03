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
    loan_previous_rate = fields.Float(
        string="Previous Close Rate",
        digits="Tasa",
        copy=False,
        readonly=True,
        help="Rate of the previous close, used to compute the exchange difference.",
    )

    def _post(self, soft=True):
        loan_moves = self.filtered(
            lambda m: m.state == "draft" and m.loan_entry_type in ("interest", "exchange", "reclass") and m.loan_id
        )
        for move in loan_moves:
            move._loan_refresh_before_post()
        posted = super()._post(soft)
        for move in loan_moves.filtered(lambda m: m.state == "posted" and m.loan_entry_type == "interest"):
            # La tasa proyectada del plan se reemplaza por la real de la cuota.
            move.generating_loan_line_id.rate = move.loan_installment_rate
        return posted

    def _loan_refresh_before_post(self):
        """Reemplaza la tasa proyectada por la BCV del día de la cuota y recalcula los montos
        del asiento antes de publicarlo (el diferencial depende de la tasa real)."""
        self.ensure_one()
        loan = self.loan_id
        line = self.generating_loan_line_id
        rate = loan._get_installment_rate(line, self.date)
        if self.loan_entry_type == "interest":
            values = loan._prepare_interest_move_values(line, rate)
        elif self.loan_entry_type == "reclass":
            values = loan._prepare_reclassification_move_values(line, rate)
        else:
            values = loan._prepare_exchange_move_values(line, loan._get_previous_close_rate(line), rate)
        keep = ("loan_installment_rate", "loan_previous_rate", "foreign_rate", "foreign_inverse_rate", "line_ids")
        write_values = {key: values[key] for key in keep if key in values}
        write_values["line_ids"] = [Command.clear()] + write_values["line_ids"]
        self.write(write_values)
