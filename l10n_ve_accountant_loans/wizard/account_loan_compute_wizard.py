import math
from datetime import date as date_type
from datetime import datetime

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.addons.account_loans.lib import pyloan
from odoo.exceptions import ValidationError
from odoo.tools.misc import format_date, formatLang


class AccountLoanComputeWizard(models.TransientModel):
    _inherit = "account.loan.compute.wizard"

    loan_currency_id = fields.Many2one(
        "res.currency",
        string="Loan Currency",
        compute="_compute_currencies",
        store=True,
        readonly=False,
        precompute=True,
        required=True,
    )
    currency_id = fields.Many2one(related="loan_currency_id")
    company_currency_id = fields.Many2one(related="loan_id.company_id.currency_id")
    alternate_currency_id = fields.Many2one(
        "res.currency",
        string="Alternate Currency",
        compute="_compute_currencies",
        store=True,
        readonly=False,
        precompute=True,
    )
    term_unit = fields.Selection(
        [("years", "Years"), ("months", "Months")],
        string="Term Unit",
        default="months",
        required=True,
    )
    disbursement_rate = fields.Float(
        string="Disbursement Rate",
        digits="Tasa",
        compute="_compute_disbursement_rate",
        store=True,
        readonly=False,
        precompute=True,
    )
    installment_rate_mode = fields.Selection(
        [
            ("fixed", "Fixed (plan reference)"),
            ("bcv", "BCV of the installment day"),
        ],
        string="Installment Rate",
        default="bcv",
        required=True,
    )

    # ------------------------------------------------------------------
    # Currencies and disbursement rate
    # ------------------------------------------------------------------
    @api.depends("loan_id")
    def _compute_currencies(self):
        for wizard in self:
            loan = wizard.loan_id
            if not wizard.loan_currency_id:
                wizard.loan_currency_id = loan.loan_currency_id or loan.company_id.currency_id
            if not wizard.alternate_currency_id:
                wizard.alternate_currency_id = loan.alternate_currency_id

    @api.onchange("loan_currency_id", "alternate_currency_id")
    def _onchange_currencies(self):
        company = self.loan_id.company_id
        if not self.loan_currency_id:
            return
        if self.loan_currency_id != company.currency_id:
            # Foreign currency loan: the alternate currency is always the company currency.
            self.alternate_currency_id = company.currency_id
        elif not self.alternate_currency_id or self.alternate_currency_id == self.loan_currency_id:
            self.alternate_currency_id = company.foreign_currency_id

    def _get_rate_currency(self):
        self.ensure_one()
        company_currency = self.loan_id.company_id.currency_id
        if self.loan_currency_id and self.loan_currency_id != company_currency:
            return self.loan_currency_id
        return self.alternate_currency_id

    def _lookup_rate(self, date, currency=None):
        self.ensure_one()
        currency = currency or self._get_rate_currency()
        if not currency or currency == self.loan_id.company_id.currency_id:
            return 0.0
        values = (
            self.env["res.currency.rate"]
            .with_company(self.loan_id.company_id)
            .compute_rate(currency.id, date, raise_if_not_found=False, use_last_rate=True)
        )
        return values.get("foreign_rate") or 0.0

    @api.depends("loan_currency_id", "alternate_currency_id", "start_date")
    def _compute_disbursement_rate(self):
        for wizard in self:
            wizard.disbursement_rate = wizard._lookup_rate(wizard.start_date) if wizard.start_date else 0.0

    # ------------------------------------------------------------------
    # Duration in years or months
    # ------------------------------------------------------------------
    def _get_term_months(self):
        self.ensure_one()
        return self.loan_term if self.term_unit == "months" else self.loan_term * 12

    @api.onchange("loan_amount", "interest_rate", "loan_term", "term_unit", "start_date", "first_payment_date")
    def _onchange_preview(self):
        if self.loan_amount < 0:
            raise ValidationError(_("Loan Amount must be positive"))
        if self.interest_rate < 0 or self.interest_rate > 100:
            raise ValidationError(_("Interest Rate must be between 0 and 100"))
        if self.loan_term < 0:
            raise ValidationError(_("Loan Term must be positive"))
        if (
            self.first_payment_date
            and self.start_date
            and self.start_date + relativedelta(months=self._get_term_months()) < self.first_payment_date
        ):
            raise ValidationError(_("The First Payment Date must be before the end of the loan."))

    def _get_loan_payment_schedule(self):
        self.ensure_one()
        months = self._get_term_months()
        loan = pyloan.Loan(
            loan_amount=self.loan_amount,
            interest_rate=self.interest_rate,
            # pyloan works in whole years: a duration in months is set afterwards with no_of_payments.
            loan_term=max(math.ceil(months / 12), 1),
            start_date=format_date(self.env, self.start_date, date_format="yyyy-MM-dd"),
            first_payment_date=format_date(self.env, self.first_payment_date, date_format="yyyy-MM-dd")
            if self.first_payment_date and self.payment_end_of_month == "at_anniversary"
            else None,
            payment_end_of_month=self.payment_end_of_month == "end_of_month",
            compounding_method=self.compounding_method,
            loan_type="annuity" if self.interest_rate else "linear",
        )
        loan.no_of_payments = months
        if schedule := loan.get_payment_schedule():
            return schedule[1:]  # The first line is always 0 (start of the loan)
        return []

    # ------------------------------------------------------------------
    # Plan with rates and alternate currency amounts
    # ------------------------------------------------------------------
    @staticmethod
    def _to_date(value):
        """pyloan returns datetimes at midnight; as a calendar date it is only its day. Passing it as
        is to format_date converts it from UTC to the user timezone and shows it one day earlier
        (29/11 instead of 30/11 in Caracas)."""
        return value.date() if isinstance(value, datetime) else value

    def _get_installment_rates(self, dates):
        """One rate per installment date according to the chosen mode: the disbursement one (fixed) or
        the BCV of the day, using the latest loaded one on days that do not have it yet. Only used for
        the plan: the entries use the exact BCV of the day."""
        self.ensure_one()
        if not self.disbursement_rate:
            return [0.0 for _date in dates]
        if self.installment_rate_mode == "fixed":
            return [self.disbursement_rate for _date in dates]
        return [self._lookup_rate(date) or self.disbursement_rate for date in dates]

    def _get_plan_rows(self):
        """Plan rows: loan currency and alternate currency converted with the rate of each
        installment."""
        self.ensure_one()
        schedule = self._get_loan_payment_schedule()
        dates = [self._to_date(p.date) for p in schedule]
        rates = self._get_installment_rates(dates)
        foreign = self.loan_currency_id != self.loan_id.company_id.currency_id
        alternate = self.alternate_currency_id

        def convert(amount, rate):
            # Unrounded: the totals add each installment converted with its own rate.
            if not alternate or not rate:
                return 0.0
            return amount * rate if foreign else amount / rate

        rows = []
        for payment, date, rate in zip(schedule, dates, rates):
            principal, interest = float(payment.principal_amount), float(payment.interest_amount)
            balance = float(payment.loan_balance_amount)
            rows.append(
                {
                    "date": date,
                    "principal": principal,
                    "interest": interest,
                    "payment": principal + interest,
                    "balance": balance,
                    "rate": rate,
                    "principal_alt": convert(principal, rate),
                    "interest_alt": convert(interest, rate),
                    "payment_alt": convert(principal + interest, rate),
                    "balance_alt": convert(balance, rate),
                }
            )
        self._absorb_rows_rounding(rows, convert)
        return rows

    def _absorb_rows_rounding(self, rows, convert):
        """Same rule as on apply (``_absorb_principal_rounding``): the last installment absorbs the
        cents left by pyloan rounding, so the preview ends at 0 like the saved plan."""
        if not rows:
            return
        currency = self.currency_id
        difference = currency.round(self.loan_amount - sum(row["principal"] for row in rows))
        if difference and abs(difference) <= len(rows) * currency.rounding:
            last = rows[-1]
            last["principal"] += difference
            last["payment"] += difference
            last["balance"] = currency.round(last["balance"] - difference)
            last["principal_alt"] = convert(last["principal"], last["rate"])
            last["payment_alt"] = convert(last["payment"], last["rate"])
            last["balance_alt"] = convert(last["balance"], last["rate"])

    @api.depends(
        "loan_amount",
        "interest_rate",
        "loan_term",
        "term_unit",
        "start_date",
        "first_payment_date",
        "payment_end_of_month",
        "compounding_method",
        "loan_currency_id",
        "alternate_currency_id",
        "disbursement_rate",
        "installment_rate_mode",
        "loan_id.rate_source",
        "loan_id.skip_until_date",
    )
    def _compute_preview(self):
        for wizard in self:
            if not (wizard.loan_amount and wizard.loan_term and wizard.start_date):
                wizard.preview = ""
                continue
            rows = wizard._get_plan_rows()
            if not rows:
                wizard.preview = ""
                continue
            warning = ""
            missing = wizard._get_missing_rate_dates(rows)
            if missing:
                # The same warning with which Apply would reject the plan, before clicking it.
                warning = "(!) %s\n\n" % wizard._get_missing_rates_message(missing)
            wizard.preview = warning + wizard._render_preview(rows)

    def _render_preview(self, rows):
        """Fixed width text with ALL the installments (the standard shows only 5 + 5). Each column
        width comes from its content: no line is cut or misaligned, and the rate uses local format
        and 4 decimals."""
        self.ensure_one()
        currency, alternate = self.loan_currency_id, self.alternate_currency_id
        with_alt = bool(alternate)

        header = [_("Date"), _("Principal"), _("Interest"), _("Payment"), _("Balance")]
        if with_alt:
            header += [
                _("Rate"),
                _("Princ. %s", alternate.name),
                _("Int. %s", alternate.name),
                _("Pay. %s", alternate.name),
                _("Bal. %s", alternate.name),
            ]
        table = [header]
        for row in rows:
            cells = [
                format_date(self.env, row["date"]),
                currency.format(row["principal"]),
                currency.format(row["interest"]),
                currency.format(row["payment"]),
                currency.format(row["balance"]),
            ]
            if with_alt:
                cells += [
                    formatLang(self.env, row["rate"], digits=self.env["decimal.precision"].precision_get("Tasa")),
                    alternate.format(row["principal_alt"]),
                    alternate.format(row["interest_alt"]),
                    alternate.format(row["payment_alt"]),
                    alternate.format(row["balance_alt"]),
                ]
            table.append(cells)
        total = [
            _("Total"),
            currency.format(sum(r["principal"] for r in rows)),
            currency.format(sum(r["interest"] for r in rows)),
            currency.format(sum(r["payment"] for r in rows)),
            "",
        ]
        if with_alt:
            total += [
                "",
                alternate.format(sum(r["principal_alt"] for r in rows)),
                alternate.format(sum(r["interest_alt"] for r in rows)),
                alternate.format(sum(r["payment_alt"] for r in rows)),
                "",
            ]
        table.append(total)
        widths = [max(len(line[index]) for line in table) for index in range(len(header))]
        lines = [
            " ".join(cell.ljust(widths[0]) if index == 0 else cell.rjust(widths[index]) for index, cell in enumerate(line))
            for line in table
        ]
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Apply
    # ------------------------------------------------------------------
    def action_save(self):
        self.ensure_one()
        if self.alternate_currency_id and not self.disbursement_rate:
            raise ValidationError(
                _("There is no rate for %(currency)s on %(date)s: set the disbursement rate.",
                  currency=self._get_rate_currency().name,
                  date=format_date(self.env, self.start_date))
            )
        self._check_past_rates()
        self.loan_id.write(
            {
                "loan_currency_id": self.loan_currency_id.id,
                "alternate_currency_id": self.alternate_currency_id.id,
                "disbursement_rate": self.disbursement_rate,
                "installment_rate_mode": self.installment_rate_mode,
            }
        )
        rows = self._get_plan_rows()
        action = super().action_save()
        lines = self.loan_id.line_ids.sorted("date")[-len(rows):]
        for line, row in zip(lines, rows):
            line.rate = row["rate"]
        self._absorb_principal_rounding(lines)
        return action

    def _get_missing_rate_dates(self, rows):
        """Dates of installments already due (and of the disbursement) without an exact BCV rate
        loaded: they are posted on confirmation with the rate of their day. Future ones do not
        matter, they are replaced by the real one when their entry is posted."""
        self.ensure_one()
        loan = self.loan_id
        if not self._get_rate_currency() or loan.rate_source != "company":
            return []
        today = fields.Date.context_today(self)
        skip = loan.skip_until_date
        dates = [row["date"] for row in rows if row["date"] <= today and not (skip and row["date"] <= skip)]
        if self.start_date <= today and not skip:
            dates.append(self.start_date)
        return [date for date in sorted(set(dates)) if not self._lookup_exact_rate(date)]

    def _get_missing_rates_message(self, missing):
        self.ensure_one()
        return _(
            "There is no %(currency)s rate for these dates: %(dates)s. Load them in the "
            "currency rates before applying (the future installments do not need one: "
            "their entries use the real rate when they are posted).",
            currency=self._get_rate_currency().name,
            dates=", ".join(format_date(self.env, d) for d in missing[:12]) + ("..." if len(missing) > 12 else ""),
        )

    def _check_past_rates(self):
        """On apply the rates of all installments already due must be loaded."""
        self.ensure_one()
        missing = self._get_missing_rate_dates(self._get_plan_rows())
        if missing:
            raise ValidationError(self._get_missing_rates_message(missing))

    def _lookup_exact_rate(self, date):
        self.ensure_one()
        currency = self._get_rate_currency()
        values = (
            self.env["res.currency.rate"]
            .with_company(self.loan_id.company_id)
            .compute_rate(currency.id, date, raise_if_not_found=False, use_last_rate=False)
        )
        return values.get("foreign_rate") or 0.0

    def _absorb_principal_rounding(self, lines):
        """pyloan rounds each installment: with "On the anniversary" payment the sum of the principals
        may be a few cents off the amount borrowed and Odoo does not allow confirming. The last
        installment absorbs that difference."""
        difference = self.currency_id.round(self.loan_amount - sum(lines.mapped("principal")))
        if lines and difference and abs(difference) <= len(lines) * self.currency_id.rounding:
            lines[-1].principal += difference
