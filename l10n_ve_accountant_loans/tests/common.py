"""Shared fixture of the multicurrency loan tests.

Own company in Bs (alternate currency USD) with EUR active and daily BCV rates seeded from the
disbursement (24/11/2026) with the series of the reference cases: on month-end days
USD = 888.1183 × 1.025^k (910.3213; 933.0793; ...). "Today" is 01/12/2026: the first installment
(30/11) is already due and is posted on confirmation; the others stay in draft with automatic
posting.
"""

import inspect
from datetime import date

from dateutil.relativedelta import relativedelta

from odoo import Command
from odoo.tests import Form, TransactionCase, freeze_time

from odoo.addons.l10n_ve_accountant.tests.common_rates import set_rate

TODAY = "2026-12-01"
START = date(2026, 11, 24)
USD_BASE = 888.1183
EUR_BASE = 989.7190  # BCV of 25/11/2026; also used on 24/11


def month_index(day):
    """Index of the last month end <= day (30/11/2026 is 1; 24/11/2026 is 0)."""
    is_month_end = (day + relativedelta(days=1)).day == 1
    index = (day.year - 2026) * 12 + day.month - 11 + 1
    return index if is_month_end else index - 1


def statement_field_mismatch(env):
    """True if Enterprise uses account.bank.statement.line.sanitized_account_number but the
    installed community does not define it (misaligned images): creating statement lines fails
    in _retrieve_partner, unrelated to this module. In aligned environments the test runs."""
    line = env["account.bank.statement.line"]
    if "sanitized_account_number" in line._fields:
        return False
    try:
        source = inspect.getsource(type(line)._retrieve_partner)
    except (AttributeError, OSError, TypeError):
        return False
    return "sanitized_account_number" in source


class LoanCommon(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        vef, usd, eur = (cls.env.ref(f"base.{code}") for code in ("VEF", "USD", "EUR"))
        (vef | usd | eur).active = True
        cls.vef, cls.usd, cls.eur = vef, usd, eur
        company = cls.env["res.company"].create({"name": "Loans VE", "currency_id": vef.id})
        company.foreign_currency_id = usd
        cls.env.user.company_ids |= company
        # The tests compare messages and number formats in English, whatever language is loaded.
        cls.env["res.lang"]._activate_lang("en_US")
        cls.env.user.lang = "en_US"
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=company.ids, tz="America/Caracas", lang="en_US"))
        cls.company = company
        cls._create_accounts()
        cls.journal = cls.env["account.journal"].create(
            {"name": "Préstamos bancarios", "code": "LOAN", "type": "general", "company_id": company.id}
        )
        cls._create_exchange_and_pending_accounts()
        cls._seed_rates()

    @classmethod
    def _create_exchange_and_pending_accounts(cls):
        """What an installed chart of accounts brings: exchange difference journal and accounts, and
        the outstanding payments account (assigned to each bank journal when created in the tests)."""
        Account = cls.env["account.account"]
        cls.pending_payments = Account.create(
            {"code": "1.1.09.001", "name": "Pagos pendientes", "account_type": "asset_current", "reconcile": True}
        )
        cls.company.write(
            {
                "currency_exchange_journal_id": cls.env["account.journal"]
                .create({"name": "Diferencia de cambio", "code": "EXCH", "type": "general", "company_id": cls.company.id})
                .id,
                "income_currency_exchange_account_id": Account.create(
                    {"code": "7.2.01.001", "name": "Ganancia cambiaria", "account_type": "income_other"}
                ).id,
                "expense_currency_exchange_account_id": Account.create(
                    {"code": "7.1.01.001", "name": "Pérdida cambiaria", "account_type": "expense"}
                ).id,
            }
        )

    @classmethod
    def _create_accounts(cls):
        Account = cls.env["account.account"]

        def make(code, name, account_type):
            return Account.create({"code": code, "name": name, "account_type": account_type})

        cls.bank_bs = make("1.1.01.001", "Banco Bs", "asset_cash")
        cls.bank_usd = make("1.1.02.001", "Banco USD", "asset_cash")
        cls.short_term = make("2.1.02.001", "Préstamos bancarios CP", "liability_current")
        cls.long_term = make("2.2.01.001", "Préstamos bancarios LP", "liability_non_current")
        cls.expense = make("6.1.05.001", "Gastos por intereses", "expense")

    @classmethod
    def _seed_rates(cls, usd_growth=1.025, eur_growth=1.025):
        """One rate per day from the disbursement to the end of 2027."""
        day = START
        while day <= date(2027, 12, 31):
            k = month_index(day)
            set_rate(cls.env, cls.usd, day.isoformat(), cls.company, round(USD_BASE * usd_growth**k, 4))
            set_rate(cls.env, cls.eur, day.isoformat(), cls.company, round(EUR_BASE * eur_growth**k, 4))
            day += relativedelta(days=1)

    # ------------------------------------------------------------------
    @classmethod
    def usd_rate(cls, day, growth=1.025):
        return round(USD_BASE * growth ** month_index(day), 4)

    def _new_loan(self, **values):
        """Create the loan as the user does: by filling in the form (Form)."""
        values = {
            "name": "Préstamo",
            "journal_id": self.journal,
            "long_term_account_id": self.long_term,
            "short_term_account_id": self.short_term,
            "expense_account_id": self.expense,
            **values,
        }
        with Form(self.env["account.loan"]) as form:
            for key, value in values.items():
                field = self.env["account.loan"]._fields[key]
                if field.type == "many2one" and not hasattr(value, "_name"):
                    value = self.env[field.comodel_name].browse(value or [])
                setattr(form, key, value)
        return form.save()

    def _bank_journal(self, account, code):
        journal = self.env["account.journal"].create(
            {
                "name": f"Banco {code}",
                "code": code,
                "type": "bank",
                "company_id": self.company.id,
                "default_account_id": account.id,
            }
        )
        # outgoing payments go through the outstanding payments account before the statement
        journal.outbound_payment_method_line_ids.payment_account_id = self.pending_payments
        return journal

    # Without a payment journal the module requires the disbursement account: tests that do not
    # care about it get the bank of the loan currency.
    default_disbursement = True

    def _set_default_disbursement(self, loan):
        if self.default_disbursement and not loan.payment_journal_id and not loan.disbursement_account_id:
            loan.disbursement_account_id = self.bank_usd if loan.loan_currency_id == self.usd else self.bank_bs

    def _compute_loan(
        self,
        loan,
        amount,
        rate,
        term,
        term_unit="years",
        currency=None,
        alternate=None,
        payment="end_of_month",
        method="30E/360",
        mode="bcv",
        disbursement_rate=None,
    ):
        """Open the wizard as the user does (Form), fill it in and click Apply."""
        action = loan.action_open_compute_wizard()
        wizard = self.env["account.loan.compute.wizard"].browse(action["res_id"])
        with Form(wizard) as form:
            if currency:
                form.loan_currency_id = currency
            if alternate:
                form.alternate_currency_id = alternate
            form.loan_amount = amount
            form.interest_rate = rate
            form.loan_term = term
            form.term_unit = term_unit
            form.start_date = START
            form.payment_end_of_month = payment
            if payment == "at_anniversary":
                form.first_payment_date = START + relativedelta(months=1)
            form.compounding_method = method
            form.installment_rate_mode = mode
            if disbursement_rate:
                form.disbursement_rate = disbursement_rate
        wizard.action_save()
        self._set_loan_account_currency(loan)
        self._set_default_disbursement(loan)
        return wizard

    def _set_loan_account_currency(self, loan):
        """The standard revaluation only includes accounts with a currency: those of a foreign
        currency loan carry it (one pair per foreign currency); those of a Bs loan do not. If the
        account was already used with another currency in the same test, its pair for that foreign
        currency is used."""
        currency = loan.loan_currency_id if loan.is_foreign_loan else self.env["res.currency"]
        for field in ("short_term_account_id", "long_term_account_id"):
            account = loan[field]
            if account.currency_id == currency:
                continue
            if not account.currency_id and not self.env["account.move.line"].search_count([("account_id", "=", account.id)]):
                account.currency_id = currency
                continue
            code = f"{account.code}.{currency.name or 'VEF'}"
            sibling = self.env["account.account"].search([("code", "=", code)], limit=1) or account.copy(
                {"code": code, "currency_id": currency.id}
            )
            loan[field] = sibling

    def _full_flow(self, amount, rate, term, **kwargs):
        loan_values = kwargs.pop("loan_values", {})
        with freeze_time(TODAY):
            loan = self._new_loan(**loan_values)
            wizard = self._compute_loan(loan, amount, rate, term, **kwargs)
            loan.action_confirm()
        return loan, wizard

    # ------------------------------------------------------------------
    def _moves(self, loan, entry_type=None, state=None):
        moves = loan.line_ids.generated_move_ids
        if entry_type:
            moves = moves.filtered(lambda m: m.loan_entry_type == entry_type)
        if state:
            moves = moves.filtered(lambda m: m.state == state)
        return moves.sorted(lambda m: (m.date, m.id))

    def _post_due(self, day):
        """What the automatic posting cron does on ``day``."""
        # The cron does a real commit: neutralize it so nothing persists outside the test.
        self.patch(
            self.registry["ir.cron"],
            "_commit_progress",
            lambda cron_model, processed=0, remaining=None, **kwargs: 1,
        )
        # At noon: at midnight UTC it is still the previous day in Caracas.
        with freeze_time(f"{day} 16:00:00"):
            self.env["account.move"]._autopost_draft_entries()

    def _balance_of(self, *accounts):
        """(balance in Bs, amount_currency) of the accounts, posted entries only. The amount_currency
        of Bs lines is the Bs amount itself: only that of foreign currency lines is added, to get the
        balance in the loan currency."""
        lines = self.env["account.move.line"].search(
            [("account_id", "in", [a.id for a in accounts]), ("parent_state", "=", "posted"),
             ("company_id", "=", self.company.id)]
        )
        return sum(lines.mapped("balance")), sum(lines.mapped("amount_currency"))

    def _settle_and_close(self, loan, day):
        """Reconcile the bank payments against the loan entries and close it with the wizard."""
        for account in loan.short_term_account_id | loan.long_term_account_id:
            open_lines = self.env["account.move.line"].search(
                [("account_id", "=", account.id), ("parent_state", "=", "posted"),
                 ("reconciled", "=", False), ("company_id", "=", self.company.id)]
            ).filtered(lambda l: l.move_id in loan.line_ids.generated_move_ids or not l.move_id.loan_entry_type)
            if open_lines:
                open_lines.reconcile()
        with freeze_time(f"{day} 16:00:00"):
            action = loan.action_close()
            self.env["account.loan.close.wizard"].browse(action["res_id"]).action_save()

    def _pay_installment(self, loan, line, amount, day, bank=None, rate=None):
        """Installment payment from the bank, against the loan account (what the statement
        reconciliation would do): an entry filled in with Form."""
        rate = rate or self.usd_rate(day)
        foreign = loan.is_foreign_loan
        balance = self.company.currency_id.round(amount * rate) if foreign else amount
        bank = bank or (self.bank_usd if foreign else self.bank_bs)
        with Form(self.env["account.move"].with_context(default_move_type="entry")) as form:
            form.date = day
            form.journal_id = self.journal
            for account, debit, credit in (
                (loan.short_term_account_id, balance, 0.0),
                (bank, 0.0, balance),
            ):
                with form.line_ids.new() as move_line:
                    move_line.account_id = account
                    if foreign:
                        move_line.currency_id = loan.loan_currency_id
                        move_line.amount_currency = amount if debit else -amount
                    move_line.debit = debit
                    move_line.credit = credit
        move = form.save()
        move.action_post()
        return move
