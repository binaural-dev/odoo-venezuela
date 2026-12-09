from dateutil.relativedelta import relativedelta
from markupsafe import Markup

from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_is_zero

from ..models.account_fiscalyear_closing import PL_ACCOUNT_TYPES


class AccountFiscalyearClosingAutoWizard(models.TransientModel):
    """Check the period, build the closing configuration and calculate it.

    One mapping per income or expense account with a posted balance in the
    period, all against the chosen result account, in a "Fiscal Year
    Closing <year>" journal created on first use.
    """

    _name = "account.fiscalyear.closing.auto.wizard"
    _description = "Automatic Fiscal Year Closing"

    company_id = fields.Many2one(
        comodel_name="res.company",
        required=True,
        default=lambda self: self.env.company,
    )
    currency_id = fields.Many2one(related="company_id.currency_id")
    foreign_currency_id = fields.Many2one(related="company_id.foreign_currency_id")
    date_start = fields.Date(
        string="From",
        required=True,
        compute="_compute_dates",
        store=True,
        readonly=False,
        help="First day of the period. Defaults to the day after the last "
        "closing, or to the start of the last finished fiscal year.",
    )
    date_end = fields.Date(
        string="To",
        required=True,
        compute="_compute_dates",
        store=True,
        readonly=False,
        help="Last day of the period, 12 months after the start at most.",
    )
    result_account_id = fields.Many2one(
        comodel_name="account.account",
        string="Result Account",
        compute="_compute_result_account_id",
        store=True,
        readonly=False,
        domain="[('account_type', '=', 'equity_unaffected'),"
        " ('company_ids', 'parent_of', company_id)]",
    )
    journal_id = fields.Many2one(
        comodel_name="account.journal",
        string="Closing Journal",
        domain="[('type', '=', 'general'), ('company_id', '=', company_id)]",
        help="If empty, the journal 'Fiscal Year Closing <year>' is used, and "
        "created if it does not exist.",
    )
    post = fields.Boolean(
        string="Post on Generate",
        help="Post the closing right after calculating it. If unchecked, it "
        "stays Calculated for review.",
    )
    lock_on_post = fields.Boolean(
        string="Lock Period on Post",
        help="When posting, set the company's lock date for everyone to the "
        "end of the period.",
    )
    line_ids = fields.One2many(
        comodel_name="account.fiscalyear.closing.auto.wizard.line",
        inverse_name="wizard_id",
        string="Preview",
        compute="_compute_line_ids",
    )
    result_amount = fields.Monetary(
        string="Result",
        compute="_compute_result",
        help="Income minus costs and expenses. Positive: profit. Negative: loss.",
    )
    result_foreign = fields.Monetary(
        string="Result (Foreign Currency)",
        compute="_compute_result",
        currency_field="foreign_currency_id",
    )
    check_html = fields.Html(
        string="Checks",
        compute="_compute_checks",
        sanitize=False,
    )
    can_generate = fields.Boolean(compute="_compute_checks")

    @api.depends("company_id")
    def _compute_dates(self):
        today = fields.Date.context_today(self)
        for wizard in self:
            company = wizard.company_id
            current = company.compute_fiscalyear_dates(today)
            last = company.compute_fiscalyear_dates(
                current["date_from"] - relativedelta(days=1)
            )
            date_start, date_end = last["date_from"], last["date_to"]
            previous = self.env["account.fiscalyear.closing"].search(
                [
                    ("company_id", "=", company.id),
                    ("state", "!=", "cancelled"),
                    ("date_end", ">=", date_start),
                    ("date_end", "<", date_end),
                ]
                # Scope without the period: the dates are being computed.
                + self.env["account.fiscalyear.closing"]
                .new({"company_id": company.id, **wizard._get_closing_scope_vals()})
                ._get_overlap_extra_domain(),
                order="date_end desc",
                limit=1,
            )
            if previous:
                date_start = previous.date_end + relativedelta(days=1)
            wizard.date_start = date_start
            wizard.date_end = date_end

    @api.depends("company_id")
    def _compute_result_account_id(self):
        for wizard in self:
            wizard.result_account_id = wizard.company_id.closing_result_account_id

    def _get_closing_scope_vals(self):
        """Values of the closing that define which moves it takes.

        Empty here: the closing takes every journal. Extensions add their
        fields (e.g. the journal type) so the checks, the preview and the
        generated closing use the same scope.
        """
        return {}

    def _get_scope(self):
        """Unsaved closing with the wizard's company, period and scope."""
        self.ensure_one()
        return self.env["account.fiscalyear.closing"].new(
            {
                "company_id": self.company_id.id,
                "date_start": self.date_start,
                "date_end": self.date_end,
                **self._get_closing_scope_vals(),
            }
        )

    def _get_closing_name(self, year):
        return _("Fiscal Year Closing %(year)s", year=year)

    def _get_balances(self):
        """Posted balance of each income and expense account in the period.

        Same rule as the closing calculation: an account is left out only
        when it has no balance in either currency.
        """
        self.ensure_one()
        if not (self.date_start and self.date_end):
            return []
        company = self.company_id
        accounts = self.env["account.account"].search(
            [
                ("account_type", "in", PL_ACCOUNT_TYPES),
                ("company_ids", "parent_of", company.ids),
            ]
        )
        groups = self.env["account.move.line"]._read_group(
            [
                ("company_id", "=", company.id),
                ("account_id", "in", accounts.ids),
                ("parent_state", "=", "posted"),
                ("date", ">=", self.date_start),
                ("date", "<=", self.date_end),
            ]
            + self._get_scope()._journal_filter(),
            groupby=["account_id"],
            aggregates=["balance:sum", "foreign_balance:sum"],
        )
        balances = [
            (account, balance, foreign or 0.0)
            for account, balance, foreign in groups
            if not (
                company.currency_id.is_zero(balance)
                and float_is_zero(foreign or 0.0, precision_digits=2)
            )
        ]
        return sorted(balances, key=lambda item: item[0].with_company(company).code)

    @api.depends("company_id", "date_start", "date_end")
    def _compute_line_ids(self):
        for wizard in self:
            wizard.line_ids = [Command.clear()] + [
                Command.create(
                    {
                        "account_id": account.id,
                        "balance": balance,
                        "foreign_balance": foreign,
                    }
                )
                for account, balance, foreign in wizard._get_balances()
            ]

    @api.depends("line_ids")
    def _compute_result(self):
        for wizard in self:
            wizard.result_amount = -sum(wizard.line_ids.mapped("balance"))
            wizard.result_foreign = -sum(wizard.line_ids.mapped("foreign_balance"))

    def _get_blocking_issues(self):
        """Reasons why the closing cannot be generated, as a list of strings."""
        self.ensure_one()
        issues = []
        if not (self.date_start and self.date_end):
            return [_("Set the start and end dates of the period.")]
        if self.date_end < self.date_start:
            return [_("The end date must be after the start date.")]
        if self.date_end > self.date_start + relativedelta(years=1, days=-1):
            issues.append(_("The period cannot be longer than 12 months."))
        if not self.result_account_id:
            issues.append(
                _(
                    "Choose the result account, or set a default one in "
                    "Accounting settings."
                )
            )
        company = self.company_id
        overlap = self.env["account.fiscalyear.closing"].search(
            [
                ("company_id", "=", company.id),
                ("state", "!=", "cancelled"),
                ("date_start", "<=", self.date_end),
                ("date_end", ">=", self.date_start),
            ]
            + self._get_scope()._get_overlap_extra_domain(),
            limit=1,
        )
        if overlap:
            issues.append(
                _(
                    "The closing %(closing)s already covers part of this "
                    "period. Cancel it first.",
                    closing=overlap.display_name,
                )
            )
        lock_date = max(company.user_fiscalyear_lock_date, company.user_hard_lock_date)
        if lock_date and lock_date >= self.date_end:
            issues.append(
                _(
                    "The period is already locked: the lock date is %(date)s.",
                    date=lock_date,
                )
            )
        draft_count = self.env["account.move"].search_count(
            [
                ("company_id", "=", company.id),
                ("state", "=", "draft"),
                ("date", ">=", self.date_start),
                ("date", "<=", self.date_end),
            ]
            + self._get_scope()._journal_filter()
        )
        if draft_count:
            issues.append(
                _(
                    "There are %(count)s draft entries in the period. Post or "
                    "delete them first.",
                    count=draft_count,
                )
            )
        foreign_currency = company.foreign_currency_id
        # Posting the closing moves looks up the exact rate of their date
        # (the end of the period) and fails without it.
        if foreign_currency and not self.env["res.currency.rate"].with_company(
            company
        ).compute_rate(foreign_currency.id, self.date_end, raise_if_not_found=False):
            issues.append(
                _(
                    "There is no %(currency)s rate on %(date)s. Load it first: "
                    "the closing moves are posted on that date.",
                    currency=foreign_currency.name,
                    date=self.date_end,
                )
            )
        if not self.line_ids:
            issues.append(
                _("No income or expense account has a posted balance in the period.")
            )
        return issues

    @api.depends(
        "company_id", "date_start", "date_end", "result_account_id", "line_ids"
    )
    def _compute_checks(self):
        for wizard in self:
            issues = wizard._get_blocking_issues()
            wizard.can_generate = not issues
            if not issues:
                wizard.check_html = Markup(
                    '<p><i class="fa fa-check-circle text-success"/> %s</p>'
                ) % _("Everything is ready to generate the closing.")
                continue
            items = Markup("").join(
                Markup('<li><i class="fa fa-times-circle text-danger"/> %s</li>')
                % issue
                for issue in issues
            )
            wizard.check_html = Markup('<ul class="list-unstyled">%s</ul>') % items

    def _get_journal(self):
        """Chosen journal, or the 'Fiscal Year Closing <year>' one (CF<yy>)."""
        self.ensure_one()
        if self.journal_id:
            return self.journal_id
        Journal = self.env["account.journal"]
        year = self.date_end.year
        code = f"CF{str(year)[-2:]}"
        journal = Journal.search(
            [("company_id", "=", self.company_id.id), ("code", "=", code)],
            limit=1,
        )
        if not journal:
            journal = Journal.create(
                {
                    "name": _("Fiscal Year Closing %(year)s", year=year),
                    "code": code,
                    "type": "general",
                    "company_id": self.company_id.id,
                }
            )
        return journal

    def _prepare_closing_vals(self):
        self.ensure_one()
        year = self.date_end.year
        name = self._get_closing_name(year)
        mappings = [
            Command.create(
                {
                    "name": line.account_id.name,
                    "src_accounts": line.account_id.with_company(
                        self.company_id
                    ).code,
                    # Exact account, even if another company repeats the code.
                    "src_account_id": line.account_id.id,
                    "dest_account_id": self.result_account_id.id,
                }
            )
            for line in self.line_ids
        ]
        return {
            "name": name,
            "year": year,
            "company_id": self.company_id.id,
            "date_start": self.date_start,
            "date_end": self.date_end,
            "date_opening": self.date_end + relativedelta(days=1),
            "check_draft_moves": True,
            "result_account_id": self.result_account_id.id,
            "lock_on_post": self.lock_on_post,
            **self._get_closing_scope_vals(),
            "move_config_ids": [
                Command.create(
                    {
                        "name": name,
                        "code": f"CF{year}",
                        "sequence": 1,
                        "move_type": "loss_profit",
                        "closing_type_default": "balance",
                        "journal_id": self._get_journal().id,
                        "date": self.date_end,
                        "enabled": True,
                        "mapping_ids": mappings,
                    }
                )
            ],
        }

    def action_generate(self):
        """Create and calculate the closing; post it if asked."""
        self.ensure_one()
        issues = self._get_blocking_issues()
        if issues:
            raise UserError(
                _("The closing cannot be generated:")
                + "\n- "
                + "\n- ".join(issues)
            )
        result, result_foreign = self.result_amount, self.result_foreign
        closing = self.env["account.fiscalyear.closing"].create(
            self._prepare_closing_vals()
        )
        res = closing.button_calculate()
        if res is not True:
            # Unbalanced move: calculate() returns the wizard that shows it
            # and the closing stays in draft.
            return res
        closing._post_result_summary(result, result_foreign)
        if self.post:
            closing.button_post()
        return {
            "type": "ir.actions.act_window",
            "res_model": "account.fiscalyear.closing",
            "res_id": closing.id,
            "view_mode": "form",
            "target": "current",
        }


class AccountFiscalyearClosingAutoWizardLine(models.TransientModel):
    _name = "account.fiscalyear.closing.auto.wizard.line"
    _description = "Automatic Fiscal Year Closing Preview Line"

    wizard_id = fields.Many2one(
        comodel_name="account.fiscalyear.closing.auto.wizard",
        required=True,
        ondelete="cascade",
    )
    account_id = fields.Many2one(comodel_name="account.account", required=True)
    currency_id = fields.Many2one(related="wizard_id.currency_id")
    foreign_currency_id = fields.Many2one(related="wizard_id.foreign_currency_id")
    balance = fields.Monetary()
    foreign_balance = fields.Monetary(
        string="Balance (Foreign Currency)",
        currency_field="foreign_currency_id",
    )
    closing_debit = fields.Monetary(compute="_compute_closing_amounts")
    closing_credit = fields.Monetary(compute="_compute_closing_amounts")

    @api.depends("balance")
    def _compute_closing_amounts(self):
        """The closing move reverses the balance of the account."""
        for line in self:
            line.closing_debit = -line.balance if line.balance < 0 else 0.0
            line.closing_credit = line.balance if line.balance > 0 else 0.0
