from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare, float_is_zero
from odoo.tools.misc import format_date

# Installments that count as "short term": the principal of the next 12 installments.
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
    # Currencies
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
    # The standard loan always uses the company currency; here it is the chosen one.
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
    pending_debt = fields.Monetary(
        string="Pending Debt",
        currency_field="currency_id",
        compute="_compute_pending_debt",
        help="Balance of the loan entries not yet reconciled on the debt accounts. Without a payment "
        "journal, the loan can only be closed when it is zero.",
    )
    rate_currency_id = fields.Many2one(
        "res.currency",
        compute="_compute_is_foreign_loan",
        help="The foreign currency whose rate against the company currency drives the loan: the "
        "loan currency itself when it is foreign, otherwise the alternate currency.",
    )

    # ------------------------------------------------------------------
    # Rates
    # ------------------------------------------------------------------
    disbursement_rate = fields.Float(
        string="Disbursement Rate",
        digits="Tasa",
        help="Company currency per 1 unit of the foreign currency on the loan start date.",
    )
    installment_rate_mode = fields.Selection(
        [
            ("fixed", "Fixed (plan reference)"),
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
    # Accounts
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
    # Alternate currency totals and duration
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
        """The standard preloads the accounts of the last loan; if they are not of the type the field
        requires (short term only current liability, long term only non-current liability) they are
        dropped instead of offering, for example, a receivable account."""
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
        """The loan bank is the one of the payment journal: the disbursement account comes from it, so
        two banks are never mixed nor an account in another currency chosen."""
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
                # Foreign currency loan: the alternate currency is the company currency.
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

    @api.depends("skip_until_date")
    def _compute_outstanding_balance(self):
        super()._compute_outstanding_balance()
        # The standard only discounts the installments before "Skip until": discount the one on
        # that very date too, which generates no entries here.
        for loan in self:
            if loan.state != "running" or not loan.rate_currency_id:
                continue
            on_date = loan.line_ids.filtered(
                lambda l: l.date == loan.skip_until_date and not l.is_payment_move_posted
            )
            loan.outstanding_balance -= sum(on_date.mapped("principal"))

    @api.depends(
        "payment_journal_id",
        "short_term_account_id",
        "long_term_account_id",
        "line_ids.generated_move_ids.state",
        "line_ids.generated_move_ids.line_ids.amount_residual",
        "line_ids.generated_move_ids.line_ids.amount_residual_currency",
    )
    def _compute_pending_debt(self):
        """What the entries of the loan still owe on the debt accounts, once reconciled."""
        for loan in self:
            accounts = loan.short_term_account_id | loan.long_term_account_id
            lines = loan.line_ids.generated_move_ids.filtered(lambda m: m.state == "posted").line_ids.filtered(
                lambda l: l.account_id in accounts
            )
            field = "amount_residual_currency" if loan.is_foreign_loan else "amount_residual"
            loan.pending_debt = -sum(lines.mapped(field))

    def _close_if_settled(self):
        """Close the loan once every installment is either attended or skipped. Without a payment
        journal nothing tells the principal was paid: the user closes it once the debt is settled."""
        for loan in self.filtered(lambda l: l.rate_currency_id and l.state == "running" and l.payment_journal_id):
            if all(line.is_payment_move_posted or line._is_skipped() for line in loan.line_ids):
                loan.state = "closed"

    def write(self, vals):
        # The rates and amounts of a computed plan belong to its currencies.
        fields_to_check = [f for f in ("loan_currency_id", "alternate_currency_id") if f in vals]
        if fields_to_check and any(
            (vals[f] or False) != (loan[f].id or False) for loan in self.filtered("line_ids") for f in fields_to_check
        ):
            raise UserError(_("Reset the loan before changing its currencies: its plan was computed with them."))
        return super().write(vals)

    def unlink(self):
        self.line_ids._detach_posted_moves()
        return super().unlink()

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
    # Rates and conversions
    # ------------------------------------------------------------------
    def _to_alternate(self, amount, rate, rounded=False):
        """Convert an amount from the loan currency to the alternate one with ``rate`` (company
        currency per 1 unit of foreign currency). Without ``rounded`` all decimals are kept: the
        total of a plan column adds each installment unrounded."""
        self.ensure_one()
        alternate = self.alternate_currency_id
        if not alternate or not rate:
            return 0.0
        value = amount * rate if self.is_foreign_loan else amount / rate
        return alternate.round(value) if rounded else value

    def _get_table_rate(self, date, raise_if_not_found=True, exact=False):
        """BCV rate (company currency per 1 unit of foreign currency) of day ``date``. With
        ``exact`` only that day's rate is valid; without it, if that day has none, the latest
        previous one (used by the plan, which also projects future installments)."""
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
        """Rate used to value the entry of an installment.

        With ``real`` (when posting) it is the exact BCV rate of the day, or the one typed on the line
        if the source is manual. Without ``real`` (on confirmation, for the draft) it is the plan's.
        """
        self.ensure_one()
        if real and self.rate_source == "company":
            return self._get_table_rate(date, exact=True)
        return line.rate or self.disbursement_rate or self._get_table_rate(date)

    def _get_missing_rate_dates(self, dates):
        """Dates in ``dates`` without an exact BCV rate loaded for the rate currency."""
        self.ensure_one()
        if not self.rate_currency_id or self.rate_source != "company":
            return []
        return [
            date
            for date in sorted(set(dates))
            if not self._get_table_rate(date, raise_if_not_found=False, exact=True)
        ]

    def _check_rates_loaded(self, dates):
        """Installments already due are posted on confirmation with the exact rate of their day: if
        any is missing, warn with the full list before creating anything."""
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
    # Confirmation
    # ------------------------------------------------------------------
    def _is_multicurrency_loan(self):
        self.ensure_one()
        return bool(self.rate_currency_id)

    def action_open_compute_wizard(self):
        action = super().action_open_compute_wizard()
        # The full plan does not fit in the regular dialog.
        action["context"] = dict(action.get("context") or {}, dialog_size="extra-large")
        return action

    def action_confirm(self):
        standard = self.filtered(lambda loan: not loan._is_multicurrency_loan())
        super(AccountLoan, standard).action_confirm()
        for loan in self - standard:
            loan._confirm_multicurrency()

    def _remove_generated_entries(self):
        """Posted entries cannot be deleted in this localization (``l10n_ve_accountant`` prevents it):
        they are reversed. Drafts never posted are deleted; drafts that were once posted are
        cancelled."""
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
        # A new confirmation must start clean: the reversed entries stay in the journals but no
        # longer count as entries of the plan.
        self.line_ids._detach_posted_moves()
        self.state = "draft"

    def _get_bank_account(self):
        """Bank account of the loan: the disbursement one or, if none, the payment journal's."""
        self.ensure_one()
        return self.disbursement_account_id or self.payment_journal_id.default_account_id

    def _get_pending_payment_account(self):
        """Outstanding payments account of the outbound payment method of the payment journal: the
        installment payment goes to it and the bank statement reconciles it later. If the journal has
        none, the bank account is used."""
        self.ensure_one()
        journal = self.payment_journal_id
        method = journal.outbound_payment_method_line_ids.filtered("payment_account_id")[:1]
        return method.payment_account_id or self._get_bank_account()

    def _reconcile_installment(self, line):
        """Amortize the debt with the installment payment: reconcile the short term of the payment
        first with the interest of the same installment and then with the rest of what is owed
        (allocation and reclassifications, oldest first). Odoo itself generates the realized exchange
        difference."""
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
                # Never the interest of another installment: it is settled by its own payment.
                ("move_id.loan_entry_type", "in", ("assign", "reclass")),
                ("move_id", "in", self.line_ids.generated_move_ids.ids),
            ],
            order="date, id",
        )
        if rest:
            (payment | rest).reconcile()

    def _reconcile_reclassification(self, move):
        """Settle the long term debt as it is reclassified, so Odoo books the realized exchange
        difference between the disbursement rate and the rate of the reclassification."""
        self.ensure_one()
        long_term = self.long_term_account_id
        reclassified = move.line_ids.filtered(lambda l: l.account_id == long_term and not l.reconciled)
        if not reclassified or not long_term.reconcile:
            return
        owed = self.env["account.move.line"].search(
            [
                ("account_id", "=", long_term.id),
                ("parent_state", "=", "posted"),
                ("reconciled", "=", False),
                ("credit", ">", 0),
                ("move_id", "in", self.line_ids.generated_move_ids.ids),
            ],
            order="date, id",
        )
        if owed:
            (reclassified | owed).reconcile()

    def _allow_reconciliation(self, account):
        """The debt is settled by reconciliation: the account must allow it. Leave a trace,
        since it changes the chart of accounts."""
        self.ensure_one()
        if not account.reconcile:
            account.reconcile = True
            self.message_post(
                body=_("Reconciliation was enabled on account %(account)s to settle the loan.", account=account.display_name)
            )

    def _check_multicurrency_requirements(self):
        """The same validations as the standard, plus the currency ones."""
        self.ensure_one()
        currency = self.currency_id
        if not self.payment_journal_id and (self.skip_until_date or not self.disbursement_account_id):
            # Without the allocation entry the debt is not in the books: it could not be verified.
            raise UserError(
                _(
                    "Set a Payment journal: without a disbursement account, or with 'Skip until', the loan "
                    "allocation entry is not generated and the pending debt cannot be verified."
                )
            )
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
            # The standard foreign currency revaluation only includes accounts with a currency:
            # the loan accounts must carry the loan currency (one pair per foreign currency).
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
        """Draft entries of the future installments (posted by the cron on their date)."""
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
        # "Skip until" includes the given date: those installments generate no entries.
        active = lines.filtered(lambda l: not l._is_skipped())
        due_dates = [l.date for l in active if l.date <= today]
        if self._get_bank_account() and not skip and self.date <= today:
            due_dates.append(self.date)
        if self.payment_journal_id and self.rate_source == "company":
            # With a payment journal the flow requires today's BCV rate: warn before creating anything.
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

        if self.payment_journal_id:
            # Each installment payment is reconciled against the debt: the account must allow it.
            self._allow_reconciliation(self.short_term_account_id)
        else:
            # The user reconciles the bank payments against the debt: both accounts must allow it.
            self._allow_reconciliation(self.short_term_account_id)
            self._allow_reconciliation(self.long_term_account_id)
        if self.is_foreign_loan and len(lines) > SHORT_TERM_INSTALLMENTS:
            self._allow_reconciliation(self.long_term_account_id)
        # Running before posting: this way the standard closes it only once everything is posted.
        self.state = "running"
        moves = self.env["account.move"].create(values)
        moves.filtered(lambda m: m.date <= today).sorted(lambda m: (m.date, m.id)).action_post()

    # ------------------------------------------------------------------
    # Building the entries
    # ------------------------------------------------------------------
    def _get_term_split(self, lines, index):
        """(short term, long term, balance) in the loan currency at the start of installment
        ``index``: the short term is the principal of the next 12 installments."""
        remaining = lines[index:]
        short = sum(remaining[:SHORT_TERM_INSTALLMENTS].mapped("principal"))
        total = sum(remaining.mapped("principal"))
        return short, total - short, total

    def _value_pair(self, amount, rate):
        """(amount in company currency, equivalent in the rate currency)."""
        self.ensure_one()
        if self.is_foreign_loan:
            return self.company_currency_id.round(amount * rate), amount
        return amount, self._to_alternate(amount, rate, rounded=True)

    def _prepare_move_line_values(self, account, balance, amount_currency, foreign, debit, name):
        """Values of a journal item. ``balance`` and ``foreign`` are positive; ``debit`` tells which
        side they go to. ``amount_currency`` is only used in foreign currency loans."""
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
        """Entry that marks the installment as attended: the payment if there is a payment journal;
        otherwise, the interest one (the payment comes from the bank statement)."""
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
        # Hung on the first installment so the loan can find it (cancel, reset to draft).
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
        """Installment payment (principal + interest): short term against the bank."""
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
