from math import copysign

from odoo import models, fields, api, _
from odoo.exceptions import ValidationError
from odoo.tools import float_compare


class PosPaymentMethod(models.Model):
    _inherit = "pos.payment.method"

    split_transactions = fields.Boolean(
        string="Identify Customer",
        default=False,
        help="The customer must be identified in the PoS to pay with this "
        "method, and the cross move of its foreign-currency payments is "
        "created per payment instead of one per currency and session.",
    )

    currency_setting_ids = fields.One2many(
        "pos.payment.method.currency",
        "payment_method_id",
        string="Currency Settings",
        help="Cross journals of the foreign currencies this method accepts.",
    )

    def _check_cross_move_configuration(self):
        """Todo lo que el cruce exige a los métodos de pago. Cada validación
        solo aplica si la compañía del método usa los cruces
        (``res.company.pos_use_cross_moves``)."""
        self._check_distinct_suspense_accounts()

    @api.constrains("journal_id", "type", "currency_setting_ids", "company_id")
    def _check_distinct_suspense_accounts(self):
        """Los asientos de cruce de un método de efectivo mueven el dinero de su
        diario transitorio (``journal_id``) al diario de cada moneda
        (``cross_journal`` de ``pos.payment.method.currency``). Si los dos
        comparten la cuenta transitoria, el cruce queda en la misma cuenta y el
        dinero nunca pasa de un diario al otro, así que cada uno debe tener la
        suya. Sin los cruces (``pos_use_cross_moves``) no se exige.
        """
        self.currency_setting_ids._check_distinct_suspense_accounts()

    @api.constrains("journal_id", "config_ids")
    def _check_journal_currency_in_pos(self):
        """El diario de un método con moneda tiene que estar en la moneda de
        cada caja del método. Es la regla del core (``pos.config._check_currencies``),
        que solo se revisa al guardar la caja o al abrirla: aquí también se
        revisa al guardar el método, para no esperar a la apertura (ticket 15399).
        Un diario sin moneda se permite: trabaja en la moneda de la compañía.

        Un método sin caja no se valida: se valida cuando se le asigna una,
        desde aquí o desde la caja.
        """
        for method in self:
            journal_currency = method.journal_id.currency_id
            if not journal_currency:
                continue
            configs = method.config_ids.filtered(lambda c: c.currency_id != journal_currency)
            if configs:
                raise ValidationError(_(
                    "The journal %(journal)s of the payment method %(method)s is in "
                    "%(journal_currency)s, but the Point of Sale %(pos)s works in "
                    "%(pos_currency)s. The journal of a payment method must be in the currency "
                    "of its Point of Sale.",
                    journal=method.journal_id.display_name,
                    method=method.name,
                    journal_currency=journal_currency.name,
                    pos=configs[0].name,
                    pos_currency=configs[0].currency_id.name,
                ))

    def write(self, vals):
        res = super().write(vals)
        if "currency_ids" in vals:
            for method in self:
                method.currency_setting_ids.filtered(
                    lambda setting: setting.currency_id not in method.currency_ids
                ).unlink()
        return res

    def _get_currency_settings(self, currency):
        """Settings of this method for ``currency``: cross journals, and what
        the modules that extend ``pos.payment.method.currency`` add (IGTF).
        Empty when the method has none for that currency."""
        self.ensure_one()
        return self.currency_setting_ids.filtered(
            lambda setting: setting.currency_id == currency
        )[:1]

    def _get_foreign_cash_journal(self, currency):
        """Cash journal that receives the cash this method takes in ``currency``.

        It is the ``cross_journal`` of the currency settings when this is the
        cash method and that journal is a cash journal in ``currency`` or in the
        company currency: the cash paid in dollars goes to «Efectivo $» and the
        one paid in euros to «Efectivo EUR», as Odoo 19 booked it with a cash
        method per currency. Empty otherwise, and then the cash goes to the
        journal of the method and its cross move runs at the closing.
        """
        self.ensure_one()
        journal = self._get_currency_settings(currency).cross_journal if currency else False
        if (
            self.type != "cash"
            or not journal
            or journal.type != "cash"
            or journal == self.journal_id
        ):
            return self.env["account.journal"]
        company_currency = journal.company_id.currency_id
        if (journal.currency_id or company_currency) not in (currency | company_currency):
            return self.env["account.journal"]
        return journal

    @api.model
    def _load_pos_data_fields(self, config):
        res = super()._load_pos_data_fields(config)
        for name in ("split_transactions", "currency_setting_ids"):
            if name not in res:
                res.append(name)
        return res

    def _create_cash_payment_line(
        self, session, amount, account=None, message=None, partner=None,
        foreign_currency=None, amount_currency=None,
    ):
        """Cash paid in a foreign currency goes to the cash journal of that
        currency (``_get_foreign_cash_journal``) instead of the journal of the
        method, so «Efectivo Bs.» only holds bolivares.

        Same line as the core, out of the cash statement of the session (that
        one is the main drawer, in bolivares):

        - in a journal in the currency paid (dollars in «Efectivo $») the line
          is in that currency and its exact bolivares go to the company columns
          (``pos_company_amount``): ``l10n_ve_accountant`` accepts no line in
          another currency in that journal;
        - in a journal in the company currency the line is in bolivares, like
          the bank payments (R-126): the alternate amount is stamped by
          ``_create_payment_line``.

        Either way the receivable line settles the invoice in bolivares
        without leaving an amount in another currency behind. Registers in
        another currency keep the core flow.
        """
        currency = self.env["res.currency"].browse(foreign_currency or [])
        journal = session._get_foreign_cash_journal(self, currency)
        if not journal or not amount_currency:
            return super()._create_cash_payment_line(
                session, amount, account, message, partner, foreign_currency, amount_currency
            )
        company_currency = session.company_id.currency_id
        profit_account = self.journal_id.profit_account_id
        loss_account = self.journal_id.loss_account_id
        destination_account = account or (profit_account if amount > 0 else loss_account)
        session_ref = message or _(
            "%(payment_method)s POS session %(session)s",
            payment_method=self.name,
            session=session.name,
        )
        vals = {
            "amount": amount,
            "company_id": session.company_id.id,
            "journal_id": journal.id,
            "date": fields.Date.context_today(self),
            "partner_id": partner.id if partner else None,
            "pos_session_id": session.id,
            "counterpart_account_id": destination_account.id,
            "payment_ref": session_ref,
        }
        if (journal.currency_id or company_currency) != company_currency:
            vals.update({
                "amount": copysign(abs(amount_currency), amount),
                "pos_company_amount": amount,
            })
        statement_line = (
            self.env["account.bank.statement.line"]
            .with_context(no_retrieve_partner=True)
            .sudo()
            .create(vals)
        )
        statement_line.move_id.ref = session_ref
        return statement_line.move_id.line_ids.filtered(
            lambda line, acc=destination_account: line.account_id == acc,
        )

    def _create_bank_payment_line(
        self, session, amount, account=None, message=None, partner=None,
        foreign_currency=None, amount_currency=None,
    ):
        """Settle a bank payment in the currency of the register, with the
        alternate amount stamped by ``_create_payment_line``, as Odoo 19 did.

        Core creates the ``account.payment`` in the currency the customer paid
        with and lets it convert to the company currency at the rate of the
        day: $12.04 at 917.246984 is 11,043.65, not the 11,043.20 the order
        was sold for, and the difference came out as an exchange difference
        entry at the reconciliation (Odoo 19 posted exactly the amount of the
        order). The currency the customer paid with stays on
        ``pos.payment.foreign_currency_id`` and ``amount_currency``.
        """
        return super()._create_bank_payment_line(
            session, amount, account, message, partner, None, None
        )

    def _create_payment_line(
        self, session, amount, account=None, message=None, partner=None,
        foreign_currency=None, amount_currency=None,
    ):
        """Stamp the rate and the alternate amount the register charged on the
        entry that settles a POS payment, before core reconciles it.

        Core creates that entry (a cash statement line or an ``account.payment``)
        from the grouped amount of the payments and reconciles it with the
        ``payment_term`` line of the closing entry or of the invoice right
        after. ``l10n_ve_accountant`` would value its lines at the rate of the
        day, so the alternate amounts are written while the lines are still
        open: written after the reconciliation they would leave an exchange
        difference entry behind.

        ``pos.session._create_session_account_move`` and
        ``pos.order._generate_pos_order_invoice`` leave in the context the
        payments they group (``l10n_ve_pos_payments_data``); any other caller
        (cash in/out, differences) is left untouched.
        """
        lines = super()._create_payment_line(
            session, amount, account, message, partner, foreign_currency, amount_currency
        )
        data = self.env.context.get("l10n_ve_pos_payments_data")
        if not data or not lines or self.type == "pay_later":
            return lines
        entry = self._get_payments_entry(session, amount, foreign_currency)
        if not entry:
            return lines
        payments = entry["metadata"]["payments"]
        foreign_amount = abs(entry["metadata"]["foreign_amount"])
        self._restore_term_foreign_amounts_once(session, data, payments)
        for payment_move in lines.move_id:
            self._set_payment_move_rate(payment_move, payments, data["session_closing"])
            for line in payment_move.line_ids:
                line.write(
                    {
                        "not_foreign_recalculate": True,
                        "foreign_debit": foreign_amount if line.debit > 0 else 0.0,
                        "foreign_credit": foreign_amount if line.credit > 0 else 0.0,
                    }
                )
        return lines

    def _restore_term_foreign_amounts_once(self, session, data, payments):
        """Give the ``payment_term`` lines of the entry being settled their
        alternate amount before the first of them is reconciled.

        The closing entry is not linked to its session yet (core does it when
        the closing returns): ``account.move._post`` keeps it in ``data`` when
        core posts it.

        ``l10n_ve_accountant`` nets the alternate amount of both lines when it
        reconciles them: with the term line still valued at the rate of its
        date, and the payment line at the rate of the sale, the difference is
        booked as an alternate currency exchange difference entry.
        """
        if data.get("term_lines_restored"):
            return
        data["term_lines_restored"] = True
        if data["session_closing"]:
            move = data.get("move")
            if move:
                session._restore_closing_foreign_amounts(move, data["entries"])
            return
        move = payments.pos_order_id.account_move[:1]
        if move:
            payments.pos_order_id[:1]._restore_term_foreign_amounts(move, data["entries"])

    def _get_payments_entry(self, session, amount, foreign_currency):
        """The entry of ``l10n_ve_pos_payments_data`` that groups the payments
        a payment line of ``amount`` settles: same method, currency and amount.
        Modules that add accounting to the payments of an entry (IGTF) find it
        with this."""
        self.ensure_one()
        data = self.env.context.get("l10n_ve_pos_payments_data")
        if not data:
            return None
        rounding = session.currency_id.rounding
        return next(
            (
                entry
                for entry in data["entries"]
                if entry["metadata"]["payment_method_id"] == self
                and (entry["metadata"]["foreign_currency_id"].id or False)
                == (foreign_currency or False)
                and float_compare(entry["metadata"]["amount"], amount, precision_rounding=rounding) == 0
            ),
            None,
        )

    def _set_payment_move_rate(self, payment_move, payments, session_closing):
        """Rate of a payment entry: the one of the config when the session
        closes (a single entry per method), the one of its own payment when it
        settles an invoice."""
        config = payments.pos_order_id.config_id[:1]
        if session_closing:
            rate_vals = {
                "foreign_rate": config.foreign_rate,
                "foreign_inverse_rate": config.foreign_inverse_rate,
            }
            if payment_move.origin_payment_id:
                payment_move.origin_payment_id.write(rate_vals)
            return
        payment = payments.filtered(lambda p: not p.is_change)[:1] or payments[:1]
        rate_vals = config._get_move_foreign_rate_vals(payment.foreign_rate)
        if not rate_vals:
            return
        payment_move.write(rate_vals)
        if payment_move.origin_payment_id:
            payment_move.origin_payment_id.write(
                {
                    "foreign_rate": rate_vals["foreign_rate"],
                    "foreign_inverse_rate": rate_vals["foreign_inverse_rate"],
                }
            )
