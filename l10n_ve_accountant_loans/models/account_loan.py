from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare, float_is_zero
from odoo.tools.misc import format_date

# Cuotas que cuentan como "corto plazo": el principal de las próximas 12 cuotas.
SHORT_TERM_INSTALLMENTS = 12

ENTRY_TYPES = [
    ("assign", "Loan allocation"),
    ("interest", "Interest"),
    ("payment", "Installment payment"),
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
            ("fixed", "Fixed"),
            ("bcv", "BCV of the installment day"),
        ],
        string="Installment Rate",
        default="bcv",
        required=True,
        help="Only drives the amortization schedule. Fixed: every installment uses the "
        "disbursement rate. BCV: every installment uses the rate of its day (the last one "
        "available for the days that have none yet). The entries always use the rate of the "
        "installment day and replace the one of the schedule when they are posted.",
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
    # ------------------------------------------------------------------
    # Cuentas
    # ------------------------------------------------------------------
    long_term_account_id = fields.Many2one(
        domain="[('account_type', '=', 'liability_non_current'), ('currency_id', '=', loan_currency_id)] "
        "if is_foreign_loan else [('account_type', '=', 'liability_non_current')]"
    )
    short_term_account_id = fields.Many2one(
        domain="[('account_type', '=', 'liability_current'), ('currency_id', '=', loan_currency_id)] "
        "if is_foreign_loan else [('account_type', '=', 'liability_current')]"
    )
    disbursement_account_id = fields.Many2one(
        "account.account",
        string="Disbursement Account",
        domain="payment_journal_account_id and [('id', '=', payment_journal_account_id)] "
        "or [('account_type', 'in', ('asset_cash', 'asset_current'))]",
        check_company=True,
        compute="_compute_disbursement_account_id",
        store=True,
        readonly=False,
        precompute=True,
        help="Bank account that receives the money. With a payment journal it is the bank "
        "account of that journal. When set, confirming the loan creates the allocation entry "
        "(bank against short and long term). When empty, the disbursement is recorded from the "
        "bank statement.",
    )
    payment_journal_account_id = fields.Many2one(related="payment_journal_id.default_account_id")
    payment_journal_id = fields.Many2one(
        "account.journal",
        string="Payment Journal",
        domain="[('type', '=', 'bank')]",
        check_company=True,
        help="Bank journal of the loan. When set, the allocation entry and one payment entry per "
        "installment are created in this journal. The payment (short term against the pending "
        "payments account of the journal, or its bank account if it has none) is reconciled "
        "against the debt when published, so Odoo records the realized exchange difference; the "
        "bank statement then reconciles with the pending payments account. When empty, the "
        "payments are recorded from the bank statement.",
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
    duration_display = fields.Char(compute="_compute_duration_display")
    nb_scheduled_entries = fields.Integer(
        string="Scheduled Entries",
        compute="_compute_nb_scheduled_entries",
        help="Draft entries of future installments: Odoo posts them by itself on their date.",
    )

    # ------------------------------------------------------------------
    # Compute / constrains
    # ------------------------------------------------------------------
    @api.model
    def default_get(self, fields_list):
        """El estándar precarga las cuentas del último préstamo; si no son del tipo que pide el
        campo (corto plazo solo pasivo corriente, largo plazo solo pasivo no corriente) se
        descartan en vez de ofrecer, por ejemplo, una cuenta por cobrar."""
        values = super().default_get(fields_list)
        expected = {
            "long_term_account_id": "liability_non_current",
            "short_term_account_id": "liability_current",
        }
        for field_name, account_type in expected.items():
            account_id = values.get(field_name)
            if account_id and self.env["account.account"].browse(account_id).account_type != account_type:
                values.pop(field_name)
        return values

    @api.depends("payment_journal_id")
    def _compute_disbursement_account_id(self):
        """El banco del préstamo es el del diario de pago: la cuenta de desembolso sale de él, así
        no se mezclan dos bancos ni se elige una cuenta en otra moneda."""
        for loan in self:
            account = loan.payment_journal_id.default_account_id
            if account and loan.state == "draft":
                loan.disbursement_account_id = account
            else:
                loan.disbursement_account_id = loan.disbursement_account_id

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

    @api.depends("line_ids.generated_move_ids.state")
    def _compute_nb_scheduled_entries(self):
        for loan in self:
            moves = loan.line_ids.generated_move_ids
            loan.nb_scheduled_entries = len(moves.filtered(lambda m: m.state == "draft"))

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

    def _get_table_rate(self, date, raise_if_not_found=True, exact=False):
        """Tasa BCV (moneda de la compañía por 1 unidad de divisa) del día ``date``. Con
        ``exact`` solo vale la de ese día; sin él, si ese día no hay, la última anterior (sirve
        para el plan, que también proyecta las cuotas futuras)."""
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
                use_last_rate=not exact,
            )
        )
        return values.get("foreign_rate") or 0.0

    def _get_installment_rate(self, line, date, real=True):
        """Tasa con la que se valora el asiento de una cuota.

        Con ``real`` (al publicar) es la BCV exacta del día, o la escrita en la línea si la
        fuente es manual. Sin ``real`` (al confirmar, para el borrador) es la del plan.
        """
        self.ensure_one()
        if real and self.rate_source == "company":
            return self._get_table_rate(date, exact=True)
        return line.rate or self.disbursement_rate or self._get_table_rate(date)

    def _get_missing_rate_dates(self, dates):
        """Fechas de ``dates`` sin tasa BCV exacta cargada para la moneda de la tasa."""
        self.ensure_one()
        if not self.rate_currency_id or self.rate_source != "company":
            return []
        return [
            date
            for date in sorted(set(dates))
            if not self._get_table_rate(date, raise_if_not_found=False, exact=True)
        ]

    def _check_rates_loaded(self, dates):
        """Las cuotas ya vencidas se publican al confirmar con la tasa exacta de su día: si falta
        alguna se avisa con la lista completa antes de crear nada."""
        self.ensure_one()
        missing = self._get_missing_rate_dates(dates)
        if missing:
            raise UserError(
                _(
                    "There is no %(currency)s rate for these dates: %(dates)s. Load them in the "
                    "currency rates before continuing (only the dates already due need a rate; "
                    "the future ones are replaced by the real rate when their entries are posted).",
                    currency=self.rate_currency_id.name,
                    dates=", ".join(format_date(self.env, date) for date in missing[:12])
                    + ("..." if len(missing) > 12 else ""),
                )
            )

    # ------------------------------------------------------------------
    # Confirmación
    # ------------------------------------------------------------------
    def _is_multicurrency_loan(self):
        self.ensure_one()
        return bool(self.rate_currency_id)

    def action_open_compute_wizard(self):
        action = super().action_open_compute_wizard()
        # El plan completo no cabe en el diálogo normal.
        action["context"] = dict(action.get("context") or {}, dialog_size="extra-large")
        return action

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

    def _get_bank_account(self):
        """Cuenta de banco del préstamo: la de desembolso o, si no hay, la del diario de pago."""
        self.ensure_one()
        return self.disbursement_account_id or self.payment_journal_id.default_account_id

    def _get_pending_payment_account(self):
        """Cuenta de pagos pendientes del método de pago saliente del diario de pago: el pago de
        la cuota sale a ella y el extracto bancario la concilia después. Si el diario no la
        tiene, queda la cuenta del banco."""
        self.ensure_one()
        journal = self.payment_journal_id
        method = journal.outbound_payment_method_line_ids.filtered("payment_account_id")[:1]
        return method.payment_account_id or self._get_bank_account()

    def _reconcile_installment(self, line):
        """Amortiza la deuda con el pago de la cuota: concilia el corto plazo del pago primero
        con el interés de la misma cuota y luego con el resto de lo adeudado (asignación y
        reclasificaciones, de la más antigua). Odoo genera solo el diferencial cambiario realizado."""
        self.ensure_one()
        moves = line.generated_move_ids.filtered(lambda m: m.loan_entry_type in ("interest", "payment"))
        if any(m.state != "posted" for m in moves):
            return
        short = self.short_term_account_id

        def due_lines(entry_types):
            return moves.filtered(lambda m: m.loan_entry_type in entry_types).line_ids.filtered(
                lambda l: l.account_id == short and not l.reconciled
            )

        payment = due_lines(("payment",))
        if not payment:
            return
        interest = due_lines(("interest",))
        if interest:
            (payment | interest).reconcile()
        if payment.reconciled:
            return
        rest = self.env["account.move.line"].search(
            [
                ("account_id", "=", short.id),
                ("parent_state", "=", "posted"),
                ("reconciled", "=", False),
                ("credit", ">", 0),
                ("move_id", "in", self.line_ids.generated_move_ids.ids),
            ],
            order="date, id",
        )
        if rest:
            (payment | rest).reconcile()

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
        if self.is_foreign_loan:
            # La revaluación estándar de moneda extranjera solo incluye las cuentas con moneda:
            # las del préstamo deben llevar la moneda del préstamo (una pareja por divisa).
            wrong = (self.short_term_account_id | self.long_term_account_id).filtered(
                lambda account: account.currency_id != self.loan_currency_id
            )
            if wrong:
                raise UserError(
                    _(
                        "The loan accounts %(accounts)s must have the loan currency (%(currency)s) set, so that "
                        "the standard foreign currency revaluation includes the debt. Use short and long term "
                        "accounts with that currency.",
                        accounts=", ".join(wrong.mapped("display_name")),
                        currency=self.loan_currency_id.name,
                    )
                )
        if not self.disbursement_rate:
            raise UserError(_("The disbursement rate should be set."))
        account = self._get_bank_account()
        if account and account.currency_id and account.currency_id != self.loan_currency_id:
            raise UserError(
                _(
                    "The disbursement account %(account)s is in %(account_currency)s and the loan "
                    "is in %(loan_currency)s: use an account in the loan currency (or without a "
                    "currency).",
                    account=account.display_name,
                    account_currency=account.currency_id.name,
                    loan_currency=self.loan_currency_id.name,
                )
            )

    def action_open_scheduled_entries(self):
        """Asientos en borrador de las cuotas futuras (los publica el cron en su fecha)."""
        self.ensure_one()
        action = self.action_open_loan_entries()
        moves = self.line_ids.generated_move_ids.filtered(lambda m: m.state == "draft")
        action.update(name=_("Scheduled Entries"), domain=[("id", "in", moves.ids)])
        return action

    def _confirm_multicurrency(self):
        self.ensure_one()
        self._check_multicurrency_requirements()
        lines = self.line_ids.sorted("date")
        skip = self.skip_until_date
        today = fields.Date.context_today(self)
        # "Saltarse hasta" incluye la fecha indicada: esas cuotas no generan asientos.
        active = lines.filtered(lambda l: not skip or l.date > skip)
        due_dates = [l.date for l in active if l.date <= today]
        if self._get_bank_account() and not skip and self.date <= today:
            due_dates.append(self.date)
        if self.payment_journal_id and self.rate_source == "company":
            # Con diario de pago el flujo exige la tasa BCV de hoy: se avisa antes de crear nada.
            due_dates.append(today)
        self._check_rates_loaded(due_dates)
        values = []

        if self._get_bank_account() and not skip:
            values.append(self._prepare_allocation_move_values())
        for index, line in enumerate(lines):
            if line not in active:
                continue
            if not float_is_zero(line.interest, precision_rounding=self.currency_id.rounding):
                values.append(self._prepare_interest_move_values(line, line.rate or self.disbursement_rate))
            if self.payment_journal_id:
                values.append(self._prepare_payment_move_values(line, line.rate or self.disbursement_rate))
            if index + SHORT_TERM_INSTALLMENTS < len(lines):
                values.append(self._prepare_reclassification_move_values(line, line.rate or self.disbursement_rate))

        if self.payment_journal_id and not self.short_term_account_id.reconcile:
            # El pago de cada cuota se concilia contra la deuda: la cuenta debe permitirlo.
            self.short_term_account_id.reconcile = True
        # En proceso antes de publicar: así el estándar lo cierra solo cuando todo está publicado.
        self.state = "running"
        moves = self.env["account.move"].create(values)
        moves.filtered(lambda m: m.date <= today).sorted(lambda m: (m.date, m.id)).action_post()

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

    def _payment_entry_type(self):
        """Asiento que marca la cuota como atendida: el pago si hay diario de pago; si no, el de
        intereses (el pago llega del extracto bancario)."""
        self.ensure_one()
        return "payment" if self.payment_journal_id else "interest"

    def _prepare_move_values(self, entry_type, line, date, rate, ref, line_values):
        self.ensure_one()
        values = {
            "company_id": self.company_id.id,
            "move_type": "entry",
            "auto_post": "at_date",
            "date": date,
            "journal_id": (
                self.payment_journal_id if self.payment_journal_id and entry_type in ("assign", "payment") else self.journal_id
            ).id,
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
            values.update(generating_loan_line_id=line.id, is_loan_payment_move=entry_type == self._payment_entry_type())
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
            self._prepare_move_line_values(self._get_bank_account(), bal_total, total, foreign_total, True, name),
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

    def _prepare_payment_move_values(self, line, rate):
        """Pago de la cuota (principal + interés): el corto plazo contra el banco."""
        self.ensure_one()
        balance, foreign = self._value_pair(line.payment, rate)
        name = _("%(loan)s - Payment %(date)s", loan=self.name, date=line.date.strftime("%m/%Y"))
        line_values = [
            self._prepare_move_line_values(self.short_term_account_id, balance, line.payment, foreign, True, name),
            self._prepare_move_line_values(self._get_pending_payment_account(), balance, line.payment, foreign, False, name),
        ]
        return self._prepare_move_values("payment", line, line.date, rate, name, line_values)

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
