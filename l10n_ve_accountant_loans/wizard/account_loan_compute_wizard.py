import math
from datetime import date as date_type
from datetime import datetime

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.addons.account_loans.lib import pyloan
from odoo.exceptions import ValidationError
from odoo.tools.misc import format_date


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
        default="years",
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
            ("projected", "Projected with devaluation"),
            ("fixed", "Fixed"),
            ("bcv", "BCV of the installment day"),
        ],
        string="Installment Rate",
        default="projected",
        required=True,
    )
    estimated_devaluation = fields.Float(string="Estimated Devaluation (% monthly)", default=2.5)

    # ------------------------------------------------------------------
    # Monedas y tasa al desembolso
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
            # Préstamo en divisa: la alterna es siempre la moneda de la compañía.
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
    # Plazo en años o meses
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
            # pyloan trabaja en años enteros: el plazo en meses se fija después con no_of_payments.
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
            return schedule[1:]  # La primera línea es siempre 0 (inicio del préstamo)
        return []

    # ------------------------------------------------------------------
    # Plan con tasas y montos en moneda alterna
    # ------------------------------------------------------------------
    @staticmethod
    def _to_date(value):
        """pyloan devuelve datetime a medianoche; como fecha de calendario es solo su día. Pasarlo
        tal cual a format_date lo convierte de UTC a la zona del usuario y lo muestra un día
        antes (29/11 en vez de 30/11 en Caracas)."""
        return value.date() if isinstance(value, datetime) else value

    def _get_installment_rates(self, dates):
        """Una tasa por fecha de cuota según el modo elegido. La proyectada (o la fija) solo
        sirve para el plan: los asientos usan la BCV del día."""
        self.ensure_one()
        rates = []
        previous = self.disbursement_rate
        today = fields.Date.context_today(self)
        for date in dates:
            if not self.disbursement_rate:
                rate = 0.0
            elif self.installment_rate_mode == "fixed":
                rate = self.disbursement_rate
            else:
                rate = 0.0
                if self.installment_rate_mode == "bcv" and date <= today:
                    rate = self._lookup_rate(date)
                rate = rate or previous * (1 + self.estimated_devaluation / 100)
            rates.append(rate)
            previous = rate
        return rates

    def _get_plan_rows(self):
        """Filas del plan: moneda del préstamo y moneda alterna convertida con la tasa de cada
        cuota."""
        self.ensure_one()
        schedule = self._get_loan_payment_schedule()
        dates = [self._to_date(p.date) for p in schedule]
        rates = self._get_installment_rates(dates)
        foreign = self.loan_currency_id != self.loan_id.company_id.currency_id
        alternate = self.alternate_currency_id

        def convert(amount, rate):
            # Sin redondear: los totales suman cada cuota convertida con su propia tasa.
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
        return rows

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
        "estimated_devaluation",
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
            wizard.preview = wizard._render_preview(rows)

    def _render_preview(self, rows):
        self.ensure_one()
        currency, alternate = self.loan_currency_id, self.alternate_currency_id
        with_alt = bool(alternate)

        def fmt(row):
            text = (
                f"{format_date(self.env, row['date']): <12}  "
                f"{currency.format(row['principal']):>15}  "
                f"{currency.format(row['interest']):>15}  "
                f"{currency.format(row['payment']):>15}  "
                f"{currency.format(row['balance']):>15}"
            )
            if with_alt:
                text += (
                    f"  {row['rate']:>12,.4f}"
                    f"  {alternate.format(row['principal_alt']):>12}"
                    f"  {alternate.format(row['interest_alt']):>12}"
                    f"  {alternate.format(row['payment_alt']):>12}"
                    f"  {alternate.format(row['balance_alt']):>12}"
                )
            return text + "\n"

        header = "{: <12}  {:>15}  {:>15}  {:>15}  {:>15}".format(
            _("Date"), _("Principal"), _("Interest"), _("Payment"), _("Balance")
        )
        if with_alt:
            header += "  {:>12}  {:>12}  {:>12}  {:>12}  {:>12}".format(
                _("Rate"),
                _("Principal %s", alternate.name),
                _("Interest %s", alternate.name),
                _("Payment %s", alternate.name),
                _("Balance %s", alternate.name),
            )
        preview = header + "\n"
        for row in rows[:5]:
            preview += fmt(row)
        if len(rows) > 10:
            preview += "...\n"
        for row in rows[5:][-5:]:
            preview += fmt(row)
        total = "{: <12}  {:>15}  {:>15}  {:>15}  {:>15}".format(
            _("Total"),
            currency.format(sum(r["principal"] for r in rows)),
            currency.format(sum(r["interest"] for r in rows)),
            currency.format(sum(r["payment"] for r in rows)),
            "",
        )
        if with_alt:
            total += "  {:>12}  {:>12}  {:>12}  {:>12}  {:>12}".format(
                "",
                alternate.format(sum(r["principal_alt"] for r in rows)),
                alternate.format(sum(r["interest_alt"] for r in rows)),
                alternate.format(sum(r["payment_alt"] for r in rows)),
                "",
            )
        return preview + total

    # ------------------------------------------------------------------
    # Aplicar
    # ------------------------------------------------------------------
    def action_save(self):
        self.ensure_one()
        if self.alternate_currency_id and not self.disbursement_rate:
            raise ValidationError(
                _("There is no rate for %(currency)s on %(date)s: set the disbursement rate.",
                  currency=self._get_rate_currency().name,
                  date=format_date(self.env, self.start_date))
            )
        self.loan_id.write(
            {
                "loan_currency_id": self.loan_currency_id.id,
                "alternate_currency_id": self.alternate_currency_id.id,
                "disbursement_rate": self.disbursement_rate,
                "installment_rate_mode": self.installment_rate_mode,
                "estimated_devaluation": self.estimated_devaluation,
            }
        )
        rows = self._get_plan_rows()
        action = super().action_save()
        lines = self.loan_id.line_ids.sorted("date")[-len(rows):]
        for line, row in zip(lines, rows):
            line.rate = row["rate"]
        self._absorb_principal_rounding(lines)
        return action

    def _absorb_principal_rounding(self, lines):
        """pyloan redondea cada cuota: con pago "En el aniversario" la suma de los principales
        puede quedar a unos centavos del monto prestado y Odoo no deja confirmar. La última cuota
        absorbe esa diferencia."""
        difference = self.currency_id.round(self.loan_amount - sum(lines.mapped("principal")))
        if lines and difference and abs(difference) <= len(lines) * self.currency_id.rounding:
            lines[-1].principal += difference
