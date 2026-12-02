"""Fixture compartido de las pruebas de préstamos multimoneda.

Compañía propia en Bs (moneda alterna USD) con EUR activo y tasas BCV diarias sembradas desde el
desembolso (24/11/2026) con la serie de los casos de referencia: en los días de cierre de mes
USD = 888,1183 × 1,025^k (910,3213; 933,0793; ...). "Hoy" es 01/12/2026: la primera cuota
(30/11) ya venció y se publica al confirmar; las demás quedan en borrador con publicación
automática.
"""

from datetime import date

from dateutil.relativedelta import relativedelta

from odoo import Command
from odoo.tests import Form, TransactionCase, freeze_time

from odoo.addons.l10n_ve_accountant.tests.common_rates import set_rate

TODAY = "2026-12-01"
START = date(2026, 11, 24)
USD_BASE = 888.1183
EUR_BASE = 989.7190  # BCV del 25/11/2026; se usa también el 24/11


def month_index(day):
    """Índice del último cierre de mes <= day (30/11/2026 es 1; 24/11/2026 es 0)."""
    is_month_end = (day + relativedelta(days=1)).day == 1
    index = (day.year - 2026) * 12 + day.month - 11 + 1
    return index if is_month_end else index - 1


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
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=company.ids, tz="America/Caracas"))
        cls.company = company
        cls._create_accounts()
        cls.journal = cls.env["account.journal"].create(
            {"name": "Préstamos bancarios", "code": "LOAN", "type": "general", "company_id": company.id}
        )
        cls._seed_rates()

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
        cls.loss = make("7.1.01.001", "Pérdida por diferencial cambiario", "expense")
        cls.gain = make("7.2.01.001", "Ganancia por diferencial cambiario", "income_other")

    @classmethod
    def _seed_rates(cls, usd_growth=1.025, eur_growth=1.025):
        """Una tasa por día desde el desembolso hasta fines de 2027."""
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
        vals = {
            "name": "Préstamo",
            "company_id": self.company.id,
            "journal_id": self.journal.id,
            "long_term_account_id": self.long_term.id,
            "short_term_account_id": self.short_term.id,
            "expense_account_id": self.expense.id,
            "exchange_loss_account_id": self.loss.id,
            "exchange_gain_account_id": self.gain.id,
        }
        vals.update(values)
        return self.env["account.loan"].create(vals)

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
        mode="projected",
        devaluation=2.5,
        disbursement_rate=None,
    ):
        """Abre el asistente como el usuario (Form), lo llena y pulsa Aplicar."""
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
            if mode == "projected":
                form.estimated_devaluation = devaluation
            if disbursement_rate:
                form.disbursement_rate = disbursement_rate
        wizard.action_save()
        return wizard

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
        """Lo que hace el cron de publicación automática en ``day``."""
        # El cron hace commit real: se neutraliza para no persistir fuera del test.
        self.patch(
            self.registry["ir.cron"],
            "_commit_progress",
            lambda cron_model, processed=0, remaining=None, **kwargs: 1,
        )
        # A mediodía: a medianoche UTC en Caracas todavía es el día anterior.
        with freeze_time(f"{day} 16:00:00"):
            self.env["account.move"]._autopost_draft_entries()

    def _balance_of(self, *accounts):
        """(balance en Bs, amount_currency) de las cuentas, solo asientos publicados. El
        amount_currency de las líneas en Bs es el propio Bs: se suma solo el de las líneas en
        divisa para tener el saldo en la moneda del préstamo."""
        lines = self.env["account.move.line"].search(
            [("account_id", "in", [a.id for a in accounts]), ("parent_state", "=", "posted"),
             ("company_id", "=", self.company.id)]
        )
        return sum(lines.mapped("balance")), sum(lines.mapped("amount_currency"))

    def _pay_installment(self, loan, line, amount, day, bank=None, rate=None):
        """Pago de la cuota desde el banco, contra la cuenta del préstamo (lo que haría la
        conciliación con el extracto)."""
        rate = rate or self.usd_rate(day)
        foreign = loan.is_foreign_loan
        balance = self.company.currency_id.round(amount * rate) if foreign else amount
        bank = bank or (self.bank_usd if foreign else self.bank_bs)
        vals = {
            "move_type": "entry",
            "date": day,
            "journal_id": self.journal.id,
            "line_ids": [
                Command.create(
                    {
                        "account_id": loan.short_term_account_id.id,
                        "debit": balance,
                        **({"currency_id": loan.loan_currency_id.id, "amount_currency": amount} if foreign else {}),
                    }
                ),
                Command.create(
                    {
                        "account_id": bank.id,
                        "credit": balance,
                        **({"currency_id": loan.loan_currency_id.id, "amount_currency": -amount} if foreign else {}),
                    }
                ),
            ],
        }
        move = self.env["account.move"].create(vals)
        move.action_post()
        return move
