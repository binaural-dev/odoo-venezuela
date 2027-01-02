from odoo import api, fields, models, _
from odoo.exceptions import UserError

import logging

_logger = logging.getLogger(__name__)


class AccountPayment(models.Model):
    _name = "account.payment"
    _inherit = ["account.payment", "l10n_ve.payment.date.check.mixin"]

    destination_account_id = fields.Many2one(
        "account.account",
        domain="[('account_type', 'in', ('asset_receivable', 'liability_payable', 'asset_current', 'liability_current'))]",
    )
    def default_alternate_currency(self):
        """
        This method is used to get the foreign currency of the company and set it as the default
        value of the foreign currency field.

        Returns
        -------
        type = int
            The id of the foreign currency of the company
        """
        return self.env.company.foreign_currency_id.id or False

    foreign_currency_id = fields.Many2one(
        "res.currency", default=default_alternate_currency
    )

    foreign_rate = fields.Float(
        compute="_compute_rate",
        digits="Tasa",
        store=True,
        readonly=False,
    )
    foreign_inverse_rate = fields.Float(
        help="Rate that will be used as factor to multiply of the foreign currency for this move.",
        compute="_compute_rate",
        digits=(16, 15),
        store=True,
        readonly=False,
    )

    concept = fields.Char()
    is_foreign_currency = fields.Boolean(
        compute="_compute_is_foreign_currency",
        store=True,
    )

    block_change_partner_after_post = fields.Boolean(default=False, copy=False)

    other_rate = fields.Float(
        compute="_compute_other_rate",
        digits="Tasa",
        store=True,
        readonly=False,
        help="This field is shown when the payment is different from the company currency and the company foreign currency. Show the rate of the currency of the payment. NOTE: This field is not the same as the foreign_rate field.",
    )
    other_rate_inverse = fields.Float(
        compute="_compute_other_rate",
        digits=(16, 15),
        store=True,
        readonly=False,
        help="This field is shown when the payment is different from the company currency and the company foreign currency. Show the inverse rate of the currency of the payment. NOTE: This field is not the same as the foreign_inverse_rate field.",
    )
    custom_rate_currency_name = fields.Char(compute="_compute_rate_currency_name")
    company_currency_symbol = fields.Char(related="company_id.currency_id.symbol")

    foreign_amount = fields.Monetary('foreign_amount',currency_field="foreign_currency_id",  compute="_compute_foreign_amount", store=True, readonly=False)

    def _prepare_move_lines_per_type(self, write_off_line_vals=None, force_balance=None):
        """
        Same as the core method (account.payment), except the liquidity line is
        converted to company currency using the l10n_ve_conversion_date context key
        instead of always using the payment date. The payment wizard does not set it
        (it always converts at the payment date); external integrations that create
        payments with a given conversion date do. No field is persisted.
        Duplicated instead of temporarily reassigning self.date, since that would
        trigger a real write() on a stored field and cascade recomputes.
        """
        self.ensure_one()
        conversion_date = self.env.context.get('l10n_ve_conversion_date')
        
        if not conversion_date:
            return super()._prepare_move_lines_per_type(
                write_off_line_vals=write_off_line_vals, force_balance=force_balance
            )

        if not self.outstanding_account_id:
            raise UserError(_(
                "You can't create a new payment without an outstanding payments/receipts account set either on the company or the %(payment_method)s payment method in the %(journal)s journal.",
                payment_method=self.payment_method_line_id.name, journal=self.journal_id.display_name))

        line_name = ''.join(x[1] for x in self._get_aml_default_display_name_list() if x[1])

        write_off_lines = write_off_line_vals or []
        write_off_amount_currency = sum(x['amount_currency'] for x in write_off_lines)
        write_off_balance = sum(x['balance'] for x in write_off_lines)

        withholding_lines = self._prepare_move_withholding_lines({})
        withholding_amount_currency = sum(x['amount_currency'] for x in withholding_lines)
        withholding_balance = sum(x['balance'] for x in withholding_lines)

        if withholding_lines and write_off_lines:
            write_off_lines = []
            write_off_amount_currency = 0.0
            write_off_balance = 0.0

        if self.payment_type == 'inbound':
            liquidity_amount_currency = self.amount
        elif self.payment_type == 'outbound':
            liquidity_amount_currency = -self.amount
        else:
            liquidity_amount_currency = 0.0

        if not write_off_line_vals and force_balance is not None:
            sign = 1 if liquidity_amount_currency > 0 else -1
            liquidity_balance = sign * abs(force_balance)
        else:
            liquidity_balance = self.currency_id._convert(
                liquidity_amount_currency,
                self.company_id.currency_id,
                self.company_id,
                conversion_date,
            )
        liquidity_amount_currency -= withholding_amount_currency
        liquidity_balance -= withholding_balance

        liquidity_lines = self._prepare_move_liquidity_lines({
            'name': line_name,
            'balance': liquidity_balance,
            'amount_currency': liquidity_amount_currency,
        })

        counterpart_amount_currency = -liquidity_amount_currency - write_off_amount_currency - withholding_amount_currency
        counterpart_balance = -liquidity_balance - write_off_balance - withholding_balance
        counterpart_lines = self._prepare_move_counterpart_lines({
            'name': line_name,
            'balance': counterpart_balance,
            'amount_currency': counterpart_amount_currency,
        })

        return {
            'liquidity_lines': liquidity_lines,
            'counterpart_lines': counterpart_lines,
            'write_off_lines': write_off_lines,
            'withholding_lines': withholding_lines,
        }

    @api.depends("amount", "currency_id","date")
    def _compute_foreign_amount(self):
        for payment in self:
            if payment.date and payment.currency_id != payment.foreign_currency_id:
                payment.foreign_amount = payment.currency_id._convert(
                    payment.amount,
                    payment.foreign_currency_id,
                    payment.company_id,
                    payment.date 
                )
            else:
                payment.foreign_amount = 0.0



    @api.depends("company_id", "currency_id")
    def _compute_rate_currency_name(self):
        for payment in self:
            if (
                 payment.currency_id == payment.company_id.currency_id
                 or payment.currency_id == payment.company_id.foreign_currency_id
             ):
                payment.custom_rate_currency_name = payment.company_id.foreign_currency_id.name
            else:
                payment.custom_rate_currency_name = payment.currency_id.name

    

    @api.depends("currency_id", "company_id")
    def _compute_is_foreign_currency(self):
        for payment in self:
            payment.is_foreign_currency = (
                payment.currency_id == payment.company_id.foreign_currency_id
            )

    @api.depends('payment_type')
    def _compute_available_journal_ids(self):
        """Restrict available journals to bank journals with a filled payment account.

        This only depends on payment_type, but reads payment_account_id off
        the journal's payment method lines: if a line's account is changed
        within the same environment/transaction, available_journal_ids won't
        recompute until the field is read fresh again (e.g. reopening the
        form/wizard). Not adding the line accounts as extra dependencies on
        purpose, to avoid recompute overhead on every line edit; documented
        here as a known limitation instead.
        """
        super(AccountPayment, self)._compute_available_journal_ids()
        for pay in self:
            if pay.payment_type == 'inbound':
                pay.available_journal_ids = pay.available_journal_ids.filtered(
                    lambda journal: journal.type != 'bank' or journal.inbound_payment_method_line_ids.payment_account_id
                )
            else:
                pay.available_journal_ids = pay.available_journal_ids.filtered(
                    lambda journal: journal.type != 'bank' or journal.outbound_payment_method_line_ids.payment_account_id
                )

    @api.model_create_multi
    def create(self, vals_list):
        """
        Override the create method to set the rate of the payment to its move.
        """
        payments = super().create(vals_list)
        for payment in payments.with_context(skip_account_move_synchronization=True):
            payment.move_id.write(
                {
                    "foreign_rate": payment.foreign_rate,
                    "foreign_inverse_rate": payment.foreign_inverse_rate,
                }
            )
        return payments

    def _synchronize_to_moves(self, changed_fields):
        """
        Override the _syncrhonize_to_moves method to set the rate of the payment to its move.
        """
        res = super()._synchronize_to_moves(changed_fields)
        if not (
            "foreign_rate" in changed_fields or "foreign_inverse_rate" in changed_fields
        ):
            return
        for payment in self.with_context(skip_account_move_synchronization=True):
            payment.move_id.write(
                {
                    "foreign_rate": payment.foreign_rate,
                    "foreign_inverse_rate": payment.foreign_inverse_rate,
                }
            )
        return res

    @api.depends("date", "currency_id")
    def _compute_rate(self):
        """
        Compute the rate of the payment using the compute_rate method of the res.currency.rate model.

        foreign_rate/foreign_inverse_rate are stored+readonly=False, so the wizard's
        create() call can set them explicitly with the indexation-aware rate. But
        being @api.depends("date", "currency_id") means ANY later write to those
        fields (e.g. a manual date correction) silently recomputes and overwrites
        that value with today's rate, discarding the rate set at creation. Honor
        l10n_ve_conversion_date here too so a recompute never reverts what an
        integration set.
        """
        Rate = self.env["res.currency.rate"]
        for payment in self:
            conversion_date = self.env.context.get('l10n_ve_conversion_date') or payment.date or fields.Date.context_today(payment)
            rate_values = Rate.compute_rate(
                payment.foreign_currency_id.id, conversion_date
            )
            payment.update(rate_values)

    @api.depends("date", "currency_id")
    def _compute_other_rate(self):
        """
        Compute the visual rate of the payment using the compute_rate method of the res.currency.rate model.
        """
        Rate = self.env["res.currency.rate"]
        for payment in self:
            conversion_date = self.env.context.get('l10n_ve_conversion_date') or payment.date or fields.Date.context_today(payment)
            if (
                payment.currency_id != payment.company_id.currency_id
                and payment.currency_id != payment.company_id.foreign_currency_id
            ):
                rate_values = Rate.compute_rate(
                    payment.currency_id.id, conversion_date
                )
                payment.other_rate = rate_values.get("foreign_rate", 0)
                payment.other_rate_inverse = rate_values.get("foreign_inverse_rate", 0)
            else:
                payment.other_rate = 0
                payment.other_rate_inverse = 0

    @api.onchange("foreign_rate")
    def _onchange_foreign_rate(self):
        """
        Onchange the foreign rate and compute the foreign inverse rate
        """
        Rate = self.env["res.currency.rate"]
        for payment in self:
            if not bool(payment.foreign_rate):
                return
            payment.foreign_inverse_rate = Rate.compute_inverse_rate(
                payment.foreign_rate
            )

    @api.onchange("other_rate")
    def _onchange_other_rate(self):
        """
        Onchange the other rate and compute the other inverse rate
        """
        Rate = self.env["res.currency.rate"]
        for payment in self:
            if not bool(payment.other_rate):
                return
            payment.other_rate_inverse = Rate.compute_inverse_rate(payment.other_rate)

    def _get_outstanding_account(self, payment_type):
        """Disable core's silent fallback (company.transfer_account_id or a
        chart template account) for bank journals whose payment method line
        has no payment_account_id configured.

        Without this, create() (account_payment.py core) picks that generic
        account instead of raising or leaving outstanding_account_id empty --
        exactly the "silently-picked account" the task 81735 validations
        elsewhere in this module are meant to prevent. Returning an empty
        recordset here (instead of calling super()) leaves
        outstanding_account_id False, which the action_post() guard below
        turns into an explicit error at confirmation time.

        Scoped to bank journals only, and only when accounting_installed is
        False in core's create() (this method is never called by core
        otherwise) -- doesn't affect POS, hr_expense or
        l10n_account_withholding_tax, which set outstanding_account_id
        directly rather than through this method (confirmed via code
        review, PR #1344 / task 81735).
        """
        if self.journal_id.type == 'bank' and not self.payment_method_line_id.payment_account_id:
            return self.env['account.account']
        return super()._get_outstanding_account(payment_type)

    @api.constrains("date")
    def _check_date_not_in_future(self):
        self._l10n_ve_check_payment_date_not_in_future("date")

    def action_post(self):
        """Block confirming a bank payment that would end up with no
        outstanding account and therefore no journal entry -- core silently
        allows this when the full Accounting app is installed (see
        _get_outstanding_account override above for the other half of this
        gap, found in code review, PR #1344 / task 81735): create() then
        skips the fallback entirely, _generate_journal_entry()'s need_move
        filter skips payments without outstanding_account_id, and
        _check_move_id's own constrains only fires when outstanding_account_id
        is truthy. Must run before super() flips the state, since that
        assignment is what triggers write()'s journal-entry generation.
        """
        for payment in self:
            if payment.journal_id.type == 'bank' and not payment.outstanding_account_id:
                raise UserError(_(
                    "Payment method \"%(method)s\" on bank journal \"%(journal)s\" has no account "
                    "configured; the payment cannot be confirmed without a journal entry.",
                    method=payment.payment_method_line_id.name,
                    journal=payment.journal_id.display_name,
                ))
        # El POS agrupa pagos de banco por neto (venta y devolución pueden netear 0)
        # y debe poder cerrar la sesión: se exime con el contexto from_pos.
        if not self.env.context.get("from_pos"):
            for payment in self:
                if payment.currency_id.is_zero(payment.amount):
                    raise UserError(
                        _(
                            "You cannot confirm a payment with an amount of 0.0. "
                            "If the payment was converted to %(currency)s, the converted "
                            "amount is lower than the minimum unit of the currency "
                            "(%(rounding)s) and was rounded to zero.",
                            currency=payment.currency_id.name,
                            rounding=payment.currency_id.rounding,
                        )
                    )
        res = super().action_post()
        self._l10n_ve_post_pending_liquidity_moves()
        # Establecer el booleano en todos los pagos en una sola escritura para mayor eficiencia
        self.write({"block_change_partner_after_post": True})
        return res
            

    def _l10n_ve_post_pending_liquidity_moves(self):
        """Post the entries that core leaves in draft on payments already paid.

        ``action_post`` in core only writes ``state = 'paid'`` on payments that are
        still draft or in process, and that write is what posts the entry. A
        pending ``_compute_state`` (for instance after the wizard adjusts the
        entry lines to match the invoice rate) can turn the payment into ``paid``
        in the middle of ``action_post``, so nothing posts the entry. That happens with
        any liquidity account that cannot be reconciled (cash, credit card, transit).
        """
        pending = self.filtered(
            lambda payment: payment.state == "paid"
            and payment.move_id.state == "draft"
        )
        pending.move_id.action_post()

    def action_cancel(self):
        """Cancel payments preserving fiscal traceability.

        Odoo's native behavior physically deletes ('unlink') draft moves
        associated with the payment. This override protects previously
        posted moves (posted_before=True) by cancelling them instead of
        letting them be deleted, while handling the rest of the standard
        flow (posted moves reversal, draft moves cleanup) explicitly.
        """
        for payment in self:
            move = payment.move_id
            if not move:
                continue
            if move.state == 'draft' and not move.posted_before:
                move.unlink()
            elif move.state != 'cancel':
                move.button_cancel()
        self.state = 'canceled'
