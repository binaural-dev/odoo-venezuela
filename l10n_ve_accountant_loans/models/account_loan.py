from dateutil.relativedelta import relativedelta

from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare, float_is_zero

# Cuotas que cuentan como "corto plazo": el principal de las próximas 12 cuotas.
SHORT_TERM_INSTALLMENTS = 12

ENTRY_TYPES = [
    ("assign", "Loan allocation"),
    ("interest", "Interest"),
    ("exchange", "Exchange difference"),
    ("reclass", "Long term to short term reclassification"),
]


class AccountLoan(models.Model):
    _inherit = "account.loan"

    # ------------------------------------------------------------------
    # Monedas
    # ------------------------------------------------------------------
    loan_currency_id = fields.Many2one(
        "res.currency",
        string="Loan Currency",
        compute="_compute_loan_currency_id",
        store=True,
        readonly=False,
        precompute=True,
        required=True,
        tracking=True,
    )
    # El préstamo estándar usa siempre la moneda de la compañía; aquí es la que se elige.
    currency_id = fields.Many2one(related="loan_currency_id")
    company_currency_id = fields.Many2one(related="company_id.currency_id")
    alternate_currency_id = fields.Many2one(
        "res.currency",
        string="Alternate Currency",
        compute="_compute_alternate_currency_id",
        store=True,
        readonly=False,
        precompute=True,
        tracking=True,
    )
    is_foreign_loan = fields.Boolean(
        string="Foreign Currency Loan",
        compute="_compute_is_foreign_loan",
        help="True when the loan is expressed in a currency other than the company's.",
    )
    rate_currency_id = fields.Many2one(
        "res.currency",
        compute="_compute_is_foreign_loan",
        help="The foreign currency whose rate against the company currency drives the loan: the "
        "loan currency itself when it is foreign, otherwise the alternate currency.",
    )

    # ------------------------------------------------------------------
    # Tasas
    # ------------------------------------------------------------------
    disbursement_rate = fields.Float(
        string="Disbursement Rate",
        digits="Tasa",
        help="Company currency per 1 unit of the foreign currency on the loan start date.",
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
        help="Only drives the amortization schedule. The entries always use the rate of the "
        "installment day and replace the projected one when they are posted.",
    )
    estimated_devaluation = fields.Float(
        string="Estimated Devaluation (% monthly)",
        default=2.5,
    )
    rate_source = fields.Selection(
        [
            ("company", "Company rates (BCV)"),
            ("manual", "Loan manual rate"),
        ],
        string="Rate Source",
        default="company",
        required=True,
        help="Company rates: the entries use the BCV rate of the installment day. Loan manual "
        "rate: they use the rate written on each line of the amortization schedule.",
    )
    revaluation = fields.Selection(
        [
            ("each_installment", "Monthly, with each installment"),
            ("period_end", "Only at the end of the month"),
            ("none", "Do not revalue (use Odoo's standard revaluation)"),
        ],
        string="Revalue Balance",
        default="each_installment",
        required=True,
    )

    # ------------------------------------------------------------------
    # Cuentas
    # ------------------------------------------------------------------
    exchange_loss_account_id = fields.Many2one(
        "account.account",
        string="Exchange Loss Account",
        domain="[('account_type', '=', 'expense')]",
        check_company=True,
    )
    exchange_gain_account_id = fields.Many2one(
        "account.account",
        string="Exchange Gain Account",
        domain="[('account_type', '=', 'income_other')]",
        check_company=True,
    )
    disbursement_account_id = fields.Many2one(
        "account.account",
        string="Disbursement Account",
        domain="[('account_type', 'in', ('asset_cash', 'asset_current'))]",
        check_company=True,
        help="Bank account that receives the money. When set, confirming the loan creates the "
        "allocation entry (bank against short and long term). When empty, the disbursement is "
        "recorded from the bank statement.",
    )

    # ------------------------------------------------------------------
    # Totales en moneda alterna y duración
    # ------------------------------------------------------------------
    amount_borrowed_alt = fields.Monetary(
        string="Amount Borrowed (alternate)",
        compute="_compute_alt_totals",
        currency_field="alternate_currency_id",
    )
    interest_alt = fields.Monetary(
        string="Interest (alternate)",
        compute="_compute_alt_totals",
        currency_field="alternate_currency_id",
    )
    outstanding_balance_alt = fields.Monetary(
        string="Outstanding Balance (alternate)",
        compute="_compute_alt_totals",
        currency_field="alternate_currency_id",
    )
    exchange_difference_total = fields.Monetary(
        string="Exchange Difference",
        compute="_compute_exchange_difference_total",
        currency_field="company_currency_id",
        help="Net exchange difference posted so far (positive is a loss, negative a gain).",
    )
    duration_display = fields.Char(compute="_compute_duration_display")

    # ------------------------------------------------------------------
    # Compute / constrains
    # ------------------------------------------------------------------
    @api.depends("company_id")
    def _compute_loan_currency_id(self):
        for loan in self:
            loan.loan_currency_id = loan.loan_currency_id or loan.company_id.currency_id

    @api.depends("company_id", "loan_currency_id")
    def _compute_alternate_currency_id(self):
        for loan in self:
            company_currency = loan.company_id.currency_id
            loan_currency = loan.loan_currency_id
            alternate = loan.alternate_currency_id
            if loan_currency and loan_currency != company_currency:
                # Préstamo en divisa: la alterna es la moneda de la compañía.
                loan.alternate_currency_id = company_currency
            elif not alternate or alternate == loan_currency:
                loan.alternate_currency_id = loan.company_id.foreign_currency_id
            else:
                loan.alternate_currency_id = alternate

    @api.depends("loan_currency_id", "alternate_currency_id", "company_id.currency_id")
    def _compute_is_foreign_loan(self):
        for loan in self:
            foreign = bool(loan.loan_currency_id) and loan.loan_currency_id != loan.company_id.currency_id
            loan.is_foreign_loan = foreign
            loan.rate_currency_id = loan.loan_currency_id if foreign else loan.alternate_currency_id

    @api.constrains("loan_currency_id", "alternate_currency_id", "company_id")
    def _check_loan_currencies(self):
        for loan in self:
            alternate = loan.alternate_currency_id
            if not alternate:
                continue
            if alternate == loan.loan_currency_id:
                raise ValidationError(_("The alternate currency must be different from the loan currency."))
            if loan.company_id.currency_id not in (loan.loan_currency_id | alternate):
                raise ValidationError(
                    _("One of the loan currency and the alternate currency must be the company currency.")
                )

    @api.depends("duration")
    def _compute_duration_display(self):
        for loan in self:
            years, months = divmod(loan.duration or 0, 12)
            if not years:
                loan.duration_display = _("%(months)s months", months=loan.duration or 0)
            else:
                loan.duration_display = (_("1 year (%(months)s months)") if years == 1 else _(
                    "%(years)s years (%(months)s months)"
                )) % {"years": years, "months": loan.duration}

    @api.depends(
        "amount_borrowed",
        "disbursement_rate",
        "line_ids.interest_alt",
        "line_ids.rate",
        "outstanding_balance",
        "is_foreign_loan",
        "alternate_currency_id",
    )
    def _compute_alt_totals(self):
        today = fields.Date.context_today(self)
        for loan in self:
            alternate = loan.alternate_currency_id
            loan.amount_borrowed_alt = loan._to_alternate(loan.amount_borrowed, loan.disbursement_rate, rounded=True) if alternate else 0.0
            loan.interest_alt = sum(loan.line_ids.mapped("interest_alt")) if alternate else 0.0
            current_rate = 0.0
            if alternate and loan.rate_currency_id:
                current_rate = loan._get_table_rate(today, raise_if_not_found=False) or loan.disbursement_rate
            loan.outstanding_balance_alt = loan._to_alternate(loan.outstanding_balance, current_rate, rounded=True) if alternate else 0.0

    @api.depends("line_ids.generated_move_ids.state", "exchange_loss_account_id", "exchange_gain_account_id")
    def _compute_exchange_difference_total(self):
        for loan in self:
            moves = loan.line_ids.generated_move_ids.filtered(
                lambda m: m.loan_entry_type == "exchange" and m.state == "posted"
            )
            accounts = loan.exchange_loss_account_id | loan.exchange_gain_account_id
            amls = moves.line_ids.filtered(lambda l: l.account_id in accounts)
            loan.exchange_difference_total = sum(amls.mapped("balance"))

    # ------------------------------------------------------------------
    # Tasas y conversiones
    # ------------------------------------------------------------------
    def _to_alternate(self, amount, rate, rounded=False):
        """Convierte un monto de la moneda del préstamo a la alterna con ``rate`` (moneda de la
        compañía por 1 unidad de la divisa). Sin ``rounded`` conserva todos los decimales: el
        total de una columna del plan suma cada cuota sin redondear."""
        self.ensure_one()
        alternate = self.alternate_currency_id
        if not alternate or not rate:
            return 0.0
        value = amount * rate if self.is_foreign_loan else amount / rate
        return alternate.round(value) if rounded else value

    def _get_table_rate(self, date, raise_if_not_found=True):
        """Tasa BCV (moneda de la compañía por 1 unidad de divisa) del día ``date``; si ese día
        no hay, la última anterior (fin de semana o feriado)."""
        self.ensure_one()
        if not self.rate_currency_id:
            return 0.0
        values = (
            self.env["res.currency.rate"]
            .with_company(self.company_id)
            .compute_rate(
                self.rate_currency_id.id,
                date,
                raise_if_not_found=raise_if_not_found,
                use_last_rate=True,
            )
        )
        return values.get("foreign_rate") or 0.0

    def _get_installment_rate(self, line, date, real=True):
        """Tasa con la que se valora el asiento de una cuota.

        Con ``real`` (al publicar) es la BCV del día, o la escrita en la línea si la fuente es
        manual. Sin ``real`` (al confirmar, para el borrador) es la del plan.
        """
        self.ensure_one()
        if real and self.rate_source == "company":
            return self._get_table_rate(date)
        return line.rate or self.disbursement_rate or self._get_table_rate(date)

    def _get_previous_close_rate(self, line):
        """Tasa del cierre anterior: la del desembolso para la primera cuota; para las demás la
        del día de la cuota anterior."""
        self.ensure_one()
        lines = self.line_ids.sorted("date")
        index = list(lines).index(line)
        if index == 0:
            return self.disbursement_rate
        previous = lines[index - 1]
        if self.rate_source == "company":
            return (
                self._get_table_rate(self._get_exchange_date(previous), raise_if_not_found=False)
                or previous.rate
                or self.disbursement_rate
            )
        return previous.rate or self.disbursement_rate

    def _get_exchange_date(self, line):
        self.ensure_one()
        if self.revaluation == "period_end":
            return line.date + relativedelta(day=31)
        return line.date

    # ------------------------------------------------------------------
    # Confirmación
    # ------------------------------------------------------------------
    def _is_multicurrency_loan(self):
        self.ensure_one()
        return bool(self.rate_currency_id)

    def action_confirm(self):
        standard = self.filtered(lambda loan: not loan._is_multicurrency_loan())
        super(AccountLoan, standard).action_confirm()
        for loan in self - standard:
            loan._confirm_multicurrency()

    def _remove_generated_entries(self):
        """Los asientos publicados no se pueden borrar en esta localización (lo impide
        ``l10n_ve_accountant``): se revierten. Los borradores nunca publicados se borran; los
        borradores que alguna vez se publicaron se cancelan."""
        moves = self.line_ids.generated_move_ids.filtered(lambda m: m.state != "cancel")
        drafts = moves.filtered(lambda m: m.state == "draft")
        drafts.filtered(lambda m: not m.posted_before).unlink()
        drafts.filtered(lambda m: m.exists() and m.posted_before).button_cancel()
        posted = (moves - drafts).filtered(lambda m: m.exists() and not m.reversal_move_ids)
        posted._reverse_moves(cancel=True)

    def action_cancel(self):
        self._remove_generated_entries()
        self.state = "cancelled"

    def action_set_to_draft(self):
        self._remove_generated_entries()
        self.state = "draft"

    def _check_multicurrency_requirements(self):
        """Las mismas validaciones del estándar, más las propias de la moneda."""
        self.ensure_one()
        currency = self.currency_id
        if not self.name:
            raise UserError(_("The loan name should be set."))
        if self.is_wrong_date:
            raise UserError(_("The loan date should be earlier than the loan lines date."))
        if float_compare(self.amount_borrowed_difference, 0.0, precision_rounding=currency.rounding) != 0:
            raise UserError(
                _(
                    "The loan amount %(loan_amount)s should be equal to the sum of the principals: "
                    "%(principal_sum)s (difference %(principal_difference)s)",
                    loan_amount=currency.format(self.amount_borrowed),
                    principal_sum=currency.format(sum(self.line_ids.mapped("principal"))),
                    principal_difference=currency.format(self.amount_borrowed_difference),
                )
            )
        if float_compare(self.interest_difference, 0.0, precision_rounding=currency.rounding) != 0:
            raise UserError(_("The loan interest should be equal to the sum of the loan lines interest."))
        if self.duration_difference != 0:
            raise UserError(_("The loan duration should be equal to the number of loan lines."))
        if not self.long_term_account_id or not self.short_term_account_id or not self.expense_account_id:
            raise UserError(_("The loan accounts should be set."))
        if not self.journal_id:
            raise UserError(_("The loan journal should be set."))
        if not self.disbursement_rate:
            raise UserError(_("The disbursement rate should be set."))
        if self.is_foreign_loan and self.revaluation != "none":
            if not self.exchange_loss_account_id or not self.exchange_gain_account_id:
                raise UserError(
                    _(
                        "A loan in foreign currency needs the exchange loss and exchange gain "
                        "accounts (Loan Settings tab), or the balance revaluation set to "
                        "\"Do not revalue\"."
                    )
                )

    def _confirm_multicurrency(self):
        self.ensure_one()
        self._check_multicurrency_requirements()
        lines = self.line_ids.sorted("date")
        skip = self.skip_until_date
        values = []

        if self.disbursement_account_id and not skip:
            values.append(self._prepare_allocation_move_values())
        for index, line in enumerate(lines):
            if skip and line.date < skip:
                continue
            values.append(self._prepare_interest_move_values(line, line.rate or self.disbursement_rate))
            if self.is_foreign_loan and self.revaluation != "none":
                rate_previous = self._get_previous_close_rate(line)
                rate = self._get_installment_rate(line, self._get_exchange_date(line), real=False)
                values.append(self._prepare_exchange_move_values(line, rate_previous, rate))
            if index + SHORT_TERM_INSTALLMENTS < len(lines):
                values.append(self._prepare_reclassification_move_values(line, line.rate or self.disbursement_rate))

        moves = self.env["account.move"].create(values)
        today = fields.Date.context_today(self)
        moves.filtered(lambda m: m.date <= today).sorted(lambda m: (m.date, m.id)).action_post()
        if any(m.state != "posted" for m in moves):
            self.state = "running"

    # ------------------------------------------------------------------
    # Armado de asientos
    # ------------------------------------------------------------------
    def _get_term_split(self, lines, index):
        """(corto plazo, largo plazo, saldo) en la moneda del préstamo al inicio de la cuota
        ``index``: el corto plazo es el principal de las próximas 12 cuotas."""
        remaining = lines[index:]
        short = sum(remaining[:SHORT_TERM_INSTALLMENTS].mapped("principal"))
        total = sum(remaining.mapped("principal"))
        return short, total - short, total

    def _value_pair(self, amount, rate):
        """(importe en moneda de la compañía, equivalente en la moneda de la tasa)."""
        self.ensure_one()
        if self.is_foreign_loan:
            return self.company_currency_id.round(amount * rate), amount
        return amount, self._to_alternate(amount, rate, rounded=True)

    def _prepare_move_line_values(self, account, balance, amount_currency, foreign, debit, name):
        """Valores de un apunte. ``balance`` y ``foreign`` son positivos; ``debit`` dice a qué
        lado van. ``amount_currency`` solo se usa en préstamos en divisa."""
        self.ensure_one()
        sign = 1 if debit else -1
        values = {
            "account_id": account.id,
            "name": name,
            "debit": balance if debit else 0.0,
            "credit": 0.0 if debit else balance,
        }
        if self.is_foreign_loan:
            values.update(currency_id=self.loan_currency_id.id, amount_currency=sign * amount_currency)
        values["foreign_debit_adjustment" if debit else "foreign_credit_adjustment"] = foreign
        return values

    def _prepare_move_values(self, entry_type, line, date, rate, ref, line_values):
        self.ensure_one()
        values = {
            "company_id": self.company_id.id,
            "move_type": "entry",
            "auto_post": "at_date",
            "date": date,
            "journal_id": self.journal_id.id,
            "ref": ref,
            "loan_entry_type": entry_type,
            "loan_installment_rate": rate,
            "foreign_currency_id": self.rate_currency_id.id,
            "manually_set_rate": True,
            "foreign_rate": rate,
            "foreign_inverse_rate": (1 / rate) if rate else 0.0,
            "line_ids": [Command.create(v) for v in line_values],
        }
        if self.is_foreign_loan:
            values["currency_id"] = self.loan_currency_id.id
        if line:
            values.update(generating_loan_line_id=line.id, is_loan_payment_move=entry_type == "interest")
        return values

    def _prepare_allocation_move_values(self):
        self.ensure_one()
        lines = self.line_ids.sorted("date")
        short, long_, total = self._get_term_split(lines, 0)
        rate = self.disbursement_rate
        bal_total, foreign_total = self._value_pair(total, rate)
        bal_short, foreign_short = self._value_pair(short, rate)
        name = _("%(loan)s - Loan allocation", loan=self.name)
        line_values = [
            self._prepare_move_line_values(self.disbursement_account_id, bal_total, total, foreign_total, True, name),
            self._prepare_move_line_values(self.short_term_account_id, bal_short, short, foreign_short, False, name),
        ]
        if not float_is_zero(long_, precision_rounding=self.currency_id.rounding):
            line_values.append(
                self._prepare_move_line_values(
                    self.long_term_account_id, bal_total - bal_short, long_, foreign_total - foreign_short, False, name
                )
            )
        # Cuelga de la primera cuota para que el préstamo lo encuentre (cancelar, volver a borrador).
        return self._prepare_move_values("assign", lines[:1], self.date, rate, name, line_values)

    def _prepare_interest_move_values(self, line, rate):
        self.ensure_one()
        balance, foreign = self._value_pair(line.interest, rate)
        name = _("%(loan)s - Interest %(date)s", loan=self.name, date=line.date.strftime("%m/%Y"))
        line_values = [
            self._prepare_move_line_values(self.expense_account_id, balance, line.interest, foreign, True, name),
            self._prepare_move_line_values(self.short_term_account_id, balance, line.interest, foreign, False, name),
        ]
        return self._prepare_move_values("interest", line, line.date, rate, name, line_values)

    def _prepare_reclassification_move_values(self, line, rate):
        self.ensure_one()
        lines = self.line_ids.sorted("date")
        index = list(lines).index(line)
        principal = lines[index + SHORT_TERM_INSTALLMENTS].principal
        balance, foreign = self._value_pair(principal, rate)
        name = _("%(loan)s - Reclassification LT - ST %(date)s", loan=self.name, date=line.date.strftime("%m/%Y"))
        line_values = [
            self._prepare_move_line_values(self.long_term_account_id, balance, principal, foreign, True, name),
            self._prepare_move_line_values(self.short_term_account_id, balance, principal, foreign, False, name),
        ]
        return self._prepare_move_values("reclass", line, line.date, rate, name, line_values)

    def _prepare_exchange_move_values(self, line, rate_previous, rate):
        """Diferencial = saldo en divisa al inicio del período × (tasa del día − tasa del cierre
        anterior). Si la tasa sube es pérdida; si baja, ganancia. Se reparte entre corto y largo
        plazo según el saldo de cada uno."""
        self.ensure_one()
        lines = self.line_ids.sorted("date")
        index = list(lines).index(line)
        short, _long, total = self._get_term_split(lines, index)
        difference = self.company_currency_id.round(total * (rate - rate_previous))
        absolute = abs(difference)
        foreign = self.rate_currency_id.round(absolute / rate) if rate else 0.0
        short_balance = self.company_currency_id.round(absolute * short / total) if total else 0.0
        short_foreign = self.rate_currency_id.round(foreign * short / total) if total else 0.0
        long_balance, long_foreign = absolute - short_balance, foreign - short_foreign
        is_loss = difference > 0
        name = _("%(loan)s - Exchange difference %(date)s", loan=self.name, date=line.date.strftime("%m/%Y"))
        # Las líneas del préstamo llevan 0 en la moneda del préstamo: es solo un ajuste en Bs.
        line_values = [
            self._prepare_move_line_values(
                self.exchange_loss_account_id if is_loss else self.exchange_gain_account_id,
                absolute,
                0.0,
                foreign,
                is_loss,
                name,
            ),
            self._prepare_move_line_values(self.short_term_account_id, short_balance, 0.0, short_foreign, not is_loss, name),
        ]
        if long_balance or long_foreign:
            line_values.append(
                self._prepare_move_line_values(self.long_term_account_id, long_balance, 0.0, long_foreign, not is_loss, name)
            )
        values = self._prepare_move_values("exchange", line, self._get_exchange_date(line), rate, name, line_values)
        values["loan_previous_rate"] = rate_previous
        return values
