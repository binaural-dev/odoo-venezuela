from collections import defaultdict

from odoo import models, fields, api, _, Command
from odoo.exceptions import UserError, ValidationError

# Names of the bolivar currency (the current VES and the former VEF).
BOLIVAR_CURRENCY_NAMES = ("VES", "VEF")


class AccountMove(models.Model):
    _inherit = "account.move"

    is_donation = fields.Boolean(string="Is Donation", tracking=True)
    is_donation_withdrawal = fields.Boolean(
        string="Donation Withdrawal",
        copy=False,
        readonly=True,
        help="The document is the inventory withdrawal by donation of a delivery.",
    )
    donation_marked_from_statement = fields.Boolean(
        copy=False,
        help="Technical field: the donation mark was set automatically because the entry of a "
        "bank statement line was reconciled against a received donations account. Only those "
        "marks are removed again when the entry stops being a donation received.",
    )

    can_reverse_donation_move = fields.Boolean(compute="_compute_can_reverse_donation_move")

    is_stock_valuation_entry = fields.Boolean(compute="_compute_is_stock_valuation_entry")

    is_incoming_donation = fields.Boolean(
        string="Received Donation",
        compute="_compute_is_incoming_donation",
        help="The entry is a donation received by the company: a manual entry "
        "marked as donation with a line on one of the received donations "
        "accounts of the company. Its document is the Donation Certificate; "
        "the one of a donation given is the Donation Receipt.",
    )

    @api.depends("is_donation", "move_type", "company_id.donation_income_account_ids", "line_ids.account_id")
    def _compute_is_incoming_donation(self):
        for move in self:
            move.is_incoming_donation = move._is_incoming_donation()

    def _is_incoming_donation(self, donation=None):
        """True if the entry is a donation RECEIVED by the company: a manual
        entry marked as donation with some line on one of the received
        donations accounts of the company. The direction is told by the
        account and not by the journal: one journal can hold both directions.
        Only manual entries (`entry`): a donation invoice (given) can use the
        same income account through the donation product. `donation` tells
        the mark to consider when the entry is about to be marked."""
        self.ensure_one()
        income_accounts = self.company_id.donation_income_account_ids
        if donation is None:
            donation = self.is_donation
        return bool(
            donation
            and self.move_type == "entry"
            and income_accounts
            and income_accounts & self.line_ids.account_id
        )

    @api.depends("stock_move_ids")
    def _compute_is_stock_valuation_entry(self):
        for move in self:
            move.is_stock_valuation_entry = bool(move.stock_move_ids)

    def _compute_can_reverse_donation_move(self):
        for move in self:
            move.can_reverse_donation_move = (
                self.env.user.has_group("l10n_ve_donation.group_donation_manager")
            )

    @api.constrains("is_donation", "line_ids", "line_ids.partner_id")
    def _check_partner_donation(self):
        """Validate journal items of a donation move use the company partner.
        The entries of a donation RECEIVED are not validated: their lines
        carry the donor (see `_is_incoming_donation`).

        Only the LINES are validated here -- the header (`move.partner_id`)
        is intentionally NOT constrained to the company partner: it
        represents the real counterparty (donor, when the company receives;
        beneficiary, when the company gives), so the donation certificate can
        show who it actually is instead of always "the company donates to
        the company".

        The line check itself only applies to move_type == 'entry' (manual
        journal entries, e.g. the stock picking accounting hook) -- that is
        the ONLY flow the donation certificate button is actually reachable
        from (invoices are out of scope: the invoice itself is already the
        certificate). For invoice-type moves (out_invoice/out_refund/...),
        Odoo's own core forces the receivable/payment-term line's partner to
        match the move's header partner for correct reconciliation -- that
        is not optional, so once the header is free to be the real
        beneficiary (see sale_order.py), invoice lines are expected and
        allowed to follow it, exactly like any regular sale."""
        for move in self:
            # The entry of a bank statement line takes the contact of the statement
            # line in its lines: it is not asked to have the company partner.
            if (
                not move.is_donation
                or move.move_type != "entry"
                or move.statement_line_id
                or move._is_incoming_donation()
            ):
                continue
            company_partner = move.company_id.partner_id or self.env.company.partner_id
            for line in move.line_ids.filtered(lambda l: l.partner_id):
                if line.partner_id != company_partner:
                    raise ValidationError(
                        _(
                            "The contact on journal item '%(line)s' must be the company partner "
                            "('%(expected)s') when the entry is a donation. "
                            "Found: '%(found)s'.",
                            line=line.name or line.display_name,
                            expected=company_partner.name,
                            found=line.partner_id.name,
                        )
                    )

    def print_donation_receipt(self):
        """The receipt of the journal entry is the one of a money donation
        given. The valuation entry of a donation delivery has no receipt of
        its own: the receipt of its picking lists the products and their
        cost."""
        self.ensure_one()
        if not (self.is_donation and self.move_type == "entry"):
            raise UserError(_(
                "This journal entry is not a donation: only the donation entries have a "
                "Donation Receipt."
            ))
        if self.reversed_entry_id:
            raise UserError(self._get_donation_reversal_error())
        if self.is_stock_valuation_entry:
            pickings = self.stock_move_ids.picking_id
            raise UserError(_(
                "This entry is the stock valuation of a donation delivery and has no donation "
                "receipt. Print the Donation Receipt from the donation picking: %(pickings)s.",
                pickings=", ".join(pickings.mapped("name")) or "-",
            ))
        if self.is_incoming_donation:
            raise UserError(_(
                "This entry is a donation received: its document is the Donation Certificate."
            ))
        if self.state != "posted":
            raise UserError(_("The Donation Receipt is printed once the entry is posted."))
        return self.env.ref("l10n_ve_donation.action_donation_receipt_account_move").report_action(self)

    def _get_donation_reversal_error(self):
        """A reversal copies `is_donation` and the accounts of the entry it
        cancels, so it looks like a donation of its own: it has no Donation
        Receipt or Certificate, which belong to the original entry."""
        self.ensure_one()
        return _(
            "This entry is the reversal of %(entry)s and has no donation document. Print the "
            "Donation Receipt or Certificate of the original entry.",
            entry=self.reversed_entry_id.display_name,
        )

    def print_donation_certificate(self):
        """The certificate of the journal entry is the one of a money
        donation received, delivered to the donor."""
        self.ensure_one()
        if not self.is_incoming_donation:
            raise UserError(_(
                "This entry is not a donation received: only those have a Donation "
                "Certificate. A donation given has a Donation Receipt."
            ))
        if self.reversed_entry_id:
            raise UserError(self._get_donation_reversal_error())
        if self.is_stock_valuation_entry:
            pickings = self.stock_move_ids.picking_id
            raise UserError(_(
                "This entry is the stock valuation of a donation reception and has no donation "
                "certificate. Print the Donation Certificate from the donation picking: "
                "%(pickings)s.",
                pickings=", ".join(pickings.mapped("name")) or "-",
            ))
        if self.state != "posted":
            raise UserError(_("The Donation Certificate is printed once the entry is posted."))
        return self.env.ref("l10n_ve_donation.action_donation_certificate_account_move").report_action(self)

    def _get_donation_counterparty(self):
        """Contact of the donor of a donation received: the contact of the
        header or, when there is none (or it is the company, as in an entry
        where the donor lives only in the lines), the contact of the lines."""
        self.ensure_one()
        company_partner = self.company_id.partner_id
        partner = self.partner_id
        if not partner or partner == company_partner:
            partner = (self.line_ids.partner_id - company_partner)[:1]
        return partner

    def _check_incoming_donation_before_post(self):
        """The lines of a donation received carry the donor, the same one in
        all of them, so that it is known from whom the income comes. Checked
        before posting, while the entry is a draft: nothing is written to a
        posted entry. Extension point: other modules add their own checks
        with `super()`."""
        self.ensure_one()
        company_partner = self.company_id.partner_id
        donors = set()
        for line in self.line_ids:
            if not line.partner_id or line.partner_id == company_partner:
                raise UserError(_("All the journal items must have the donor as contact."))
            donors.add(line.partner_id.id)
        if len(donors) > 1:
            raise UserError(_("All the journal items must have the same donor as contact."))

    def _get_donation_beneficiary(self):
        """Contact of the beneficiary of a donation entry: the contact of the
        header, unless it is the company itself (an entry without a
        beneficiary)."""
        self.ensure_one()
        partner = self.partner_id
        return partner if partner != self.company_id.partner_id else partner.browse()

    def _get_donation_concept_lines(self):
        """Descriptions of the concept of the receipt of a money donation:
        the debit lines that are not cash, bank or receivable/payable
        accounts (the expense of the donation), without repeating them. When
        there is no text, the concept is "Donation"."""
        self.ensure_one()
        liquidity_and_partner_types = ("asset_cash", "asset_receivable", "liability_payable")
        names = []
        for line in self.line_ids:
            if not line.debit or line.account_id.account_type in liquidity_and_partner_types:
                continue
            name = (line.name or "").strip()
            if name and name != self.ref and name not in names:
                names.append(name)
        # A line without a label of its own (or one that is the reference,
        # which is already printed as the observation) leaves no text: the
        # concept is the donation itself and not an empty line.
        return names or [_("Donation")]

    def _get_donation_amounts(self):
        """Amounts of the donation for its documents: the total debit and
        the alternate amount of the entry, at the rates stored in it (the
        rates of its date), so that a reprint always gives the same
        numbers. See `_compute_donation_amounts`."""
        self.ensure_one()
        return self._compute_donation_amounts(
            self.company_id.currency_id,
            self.foreign_currency_id,
            sum(self.line_ids.mapped("debit")),
            self.foreign_debit,
            self.foreign_rate,
            self.foreign_inverse_rate,
        )

    @api.model
    def _compute_donation_amounts(
        self, company_currency, foreign_currency, company_amount, foreign_amount,
        foreign_rate, foreign_inverse_rate,
    ):
        """The amount of a donation document, the bolivar first, and its
        equivalent in the other currency with the rate (bolivars per unit of
        the other currency).

        `l10n_ve_rate` stores, for the alternate currency of the entry, the
        inverse of the company rate in `foreign_rate` and the company rate
        in `foreign_inverse_rate`. So the bolivars per unit of the other
        currency are `foreign_rate` when the company currency is the
        bolivar (alternate currency USD) and `foreign_inverse_rate` when the
        alternate currency is the bolivar (company currency USD).
        Returns `currency`, `amount`, `equivalent_currency`,
        `equivalent_amount` and `rate`; the equivalent is `False` when the
        entry has no alternate amount or rate."""
        result = {
            "currency": company_currency,
            "amount": company_amount,
            "equivalent_currency": False,
            "equivalent_amount": 0.0,
            "rate": 0.0,
        }
        if not (foreign_currency and foreign_currency != company_currency and foreign_amount):
            return result
        if (
            foreign_currency.name in BOLIVAR_CURRENCY_NAMES
            and company_currency.name not in BOLIVAR_CURRENCY_NAMES
        ):
            result.update(currency=foreign_currency, amount=foreign_amount)
            equivalent_currency, equivalent_amount, rate = company_currency, company_amount, foreign_inverse_rate
        else:
            equivalent_currency, equivalent_amount, rate = foreign_currency, foreign_amount, foreign_rate
        if rate:
            result.update(
                equivalent_currency=equivalent_currency,
                equivalent_amount=equivalent_amount,
                rate=rate,
            )
        return result

    def _post(self, soft=True):
        """The lines of a donation RECEIVED must carry the donor. It is
        checked here and not in `action_post`, so that it also covers the
        posting that does not go through it (the automatic posting of the
        draft entries). Before posting, while the entry is a draft."""
        # The entry of a bank statement line is not asked for the donor: the
        # extract is the source of the entry and it is reconciled without one.
        for move in self.filtered(
            lambda m: m.state == "draft" and not m.statement_line_id and m._is_incoming_donation()
        ):
            move._check_incoming_donation_before_post()
        for move in self.filtered(lambda m: m.state == "draft" and m._is_outgoing_money_donation()):
            move._check_donation_expense_account()
        return super()._post(soft=soft)

    def _mark_donation_received_from_statement(self):
        """The entry of a bank statement line whose lines CREDIT a received
        donations account is a donation received: it is marked as donation,
        so that it offers its certificate, without restoring the entry to
        draft to mark it. The mark is written to the entry as it is (posted),
        and the donor is not required here: the reconciliation must not fail
        because of it, the certificate shows the donor that the lines carry.

        It is evaluated again each time the lines change (reconciling,
        changing the account, undoing the reconciliation): the marks set here
        (`donation_marked_from_statement`) are removed when the entry stops
        being a donation received, and the ones set by a person are left
        alone. A payment to the donor (a debit to the income account) is not
        a donation received."""
        to_mark = self.browse()
        to_unmark = self.browse()
        for move in self.filtered(
            lambda m: m.statement_line_id and m.move_type == "entry" and not m.reversed_entry_id
        ):
            income_accounts = move.company_id.donation_income_account_ids
            received = bool(income_accounts) and sum(
                line.credit - line.debit
                for line in move.line_ids
                if line.account_id in income_accounts
            ) > 0
            if received and not move.is_donation:
                to_mark |= move
            elif not received and move.is_donation and move.donation_marked_from_statement:
                to_unmark |= move
        # One write per batch, without the "manually modified" flag of the core.
        if to_mark:
            to_mark.with_context(skip_is_manually_modified=True).write(
                {"is_donation": True, "donation_marked_from_statement": True}
            )
        if to_unmark:
            to_unmark.with_context(skip_is_manually_modified=True).write(
                {"is_donation": False, "donation_marked_from_statement": False}
            )

    def _is_outgoing_money_donation(self):
        """A manual entry marked as donation that is not a donation received,
        nor the valuation entry of a picking, nor the reversal of another
        entry: the donation given in money."""
        self.ensure_one()
        return bool(
            self.is_donation
            and self.move_type == "entry"
            and not self.reversed_entry_id
            and not self.stock_move_ids
            and not self._is_incoming_donation()
        )

    def _check_donation_expense_account(self):
        """When the company lists its donation expense accounts, a donation
        given in money has to use one of them. Without accounts there is no
        restriction. Checked before posting, while the entry is a draft."""
        self.ensure_one()
        accounts = self.company_id.donation_expense_account_ids
        if accounts and not (accounts & self.line_ids.account_id):
            raise UserError(_(
                "A donation given in money must have a journal item on one of the donation "
                "expense accounts: %(accounts)s.",
                accounts=", ".join(accounts.mapped("display_name")),
            ))

    def action_post(self):
        # Only the invoices that are posted by this call get a credit note:
        # calling it on an already posted one must not reverse it again.
        draft_invoices = self.filtered(
            lambda m: m.state == "draft" and m.is_donation and m.move_type == "out_invoice"
        )
        # Last chance to fill the partner of the lines, still in draft.
        self._fill_donation_entry_line_partner()
        res = super().action_post()

        # The l10n_ve_accountant alert wizard returns an action instead of
        # posting: the donation flow resumes when the wizard calls
        # `action_post` again.
        if isinstance(res, dict):
            return res

        donation_moves = draft_invoices.filtered(lambda m: m.state == "posted")
        # Companies that turned the setting off keep only the invoice.
        donation_moves = donation_moves.filtered("company_id.donation_auto_credit_note")
        for move in donation_moves:
            wizard = self.env["account.move.reversal"].with_context(
                active_ids=move.ids,
                active_model="account.move",
            ).create({
                "date": fields.Date.context_today(self),
                "journal_id": move.journal_id.id,
            })
            wizard.reverse_moves()
            credit_note = wizard.new_move_ids
            if credit_note.state == "draft":
                credit_note.action_post()
        return res

    def write(self, vals):
        if vals.get("is_donation"):
            # The lines that copied the contact of the header are replaced
            # before the write: the constraint runs inside it.
            self._fill_donation_entry_line_partner(marking=True)
        res = super().write(vals)
        if vals.get("is_donation"):
            self._fill_donation_entry_line_partner()
        if "line_ids" in vals:
            # Lines replaced or deleted (e.g. undoing a bank reconciliation).
            self._mark_donation_received_from_statement()
        return res

    def _check_donation_entry_manager(self, include_statement_entries=True):
        """Only the Donation Manager reverses or resets to draft a donation
        entry. The buttons are hidden for the others, but a list action or an
        RPC call reaches the same methods: it is checked here too. The entry
        of a bank statement line is not asked to reset to draft (the bank
        reconciliation does it), and what runs as superuser is not restricted."""
        if self.env.su or self.env.user.has_group("l10n_ve_donation.group_donation_manager"):
            return
        entries = self.filtered(
            lambda m: m.is_donation and m.move_type == "entry"
            and (include_statement_entries or not m.statement_line_id)
        )
        if entries:
            raise UserError(_(
                "Only the Donation Manager can reverse or reset to draft a donation entry: "
                "%(entries)s.",
                entries=", ".join(entries.mapped("display_name")),
            ))

    def button_draft(self):
        self._check_donation_entry_manager(include_statement_entries=False)
        return super().button_draft()

    def _fill_donation_entry_line_partner(self, marking=False):
        """The journal items of a donation entry carry the company partner
        (see `_check_partner_donation`). It is set while the entry is a
        draft, not when it is posted: a journal that locks the posted
        entries with a hash does not accept to write the partner of the
        lines of a posted entry. The lines that already have a partner are
        left as they are, except the ones that copied the beneficiary of the
        header or its commercial partner (the line takes the commercial
        partner of the header when it is created without one): the beneficiary
        stays in the header only. The entries of a donation RECEIVED are not
        filled: their lines carry the donor. `marking` fills the entries that
        are about to be marked as donation (before the mark is written)."""
        for move in self.filtered(
            lambda m: (m.is_donation or marking) and m.move_type == "entry" and m.state == "draft"
            and not m._is_incoming_donation(donation=True)
        ):
            partner = move.company_id.partner_id or self.env.company.partner_id
            # A line copies the commercial partner of the header, which is
            # the parent of the contact when the beneficiary is a child one.
            copied = move.partner_id | move.partner_id.commercial_partner_id
            move.line_ids.filtered(
                lambda line: not line.partner_id or line.partner_id in copied
            ).partner_id = partner

    def _l10n_ve_skip_refund_origin_validation(self):
        # La NC de donación nunca repite el producto de la factura original
        # (usa el producto de donación dedicado). La validación de
        # `l10n_ve_invoice` corre al publicar, y esta NC suele publicarse en
        # una llamada aparte (a mano, tras el wizard de alerta) donde ya no
        # existe la clave de contexto puesta en `_reverse_moves()` -- por
        # eso se excluye por el campo guardado `is_donation`.
        return self.is_donation or super()._l10n_ve_skip_refund_origin_validation()

    def _reverse_moves(self, default_values_list=None, cancel=False):
        """Reverse a recordset of account.move.
        If cancel parameter is true, the reconcilable or liquidity lines
        of each original move will be reconciled with its reverse's.
        :param default_values_list: A list of default values to consider per move.
        ('type' & 'reversed_entry_id' are computed in the method).
        :return: An account.move recordset, reverse of the current self.
        """
        self._check_donation_entry_manager()
        donation_moves = self.filtered(lambda move: move.is_donation and move.move_type != "entry")
        if donation_moves:
            reverse_moves = self.env['account.move']
            other_moves = self.env['account.move']
            other_default_values_list = []
            default_values_list = default_values_list or [{} for _move in self]
            for move, default_values in zip(self, default_values_list):
                if move not in donation_moves:
                    # A batch can mix donation invoices with other moves:
                    # the others are reversed by the standard flow below.
                    other_moves += move
                    other_default_values_list.append(default_values)
                    continue
                invoice_line_vals = move.product_line_donation()
                move_vals = {
                    "move_type": "out_refund",
                    "journal_id": move.journal_id.id,
                    # The lines take the amounts of the invoice, in its own
                    # currency: without it the note is created in the one of
                    # the company and a 100 USD invoice is reversed by 100 Bs.
                    "currency_id": move.currency_id.id,
                    "date": default_values.get("date", fields.Date.context_today(self)),
                    "invoice_date": move.invoice_date,
                    "ref": default_values.get("ref", move.ref),
                    "reversed_entry_id": move.id,
                    "partner_id": move.partner_id.id,
                    "is_donation": True,
                    "invoice_line_ids": invoice_line_vals,
                }
                # `account_invoice_pricelist` asks a sales document to have the currency
                # of its pricelist, and it takes the pricelist from the customer: a note
                # in the currency of the invoice with the pricelist of the customer
                # (which can be in another one, a customer buys in both) is rejected.
                # The note keeps the pricelist of the invoice, so that both agree.
                if "pricelist_id" in move._fields and move.pricelist_id:
                    move_vals["pricelist_id"] = move.pricelist_id.id
                # `binaural_subsidiary` defaults the subsidiary of the note to the
                # one of the user and rejects a journal from another subsidiary:
                # the note keeps the subsidiary of the invoice so both match.
                if "account_analytic_id" in move._fields and move.account_analytic_id:
                    move_vals["account_analytic_id"] = move.account_analytic_id.id
                # The exemption from the origin validation of
                # `l10n_ve_invoice` is decided by the stored `is_donation`
                # (see `_l10n_ve_skip_refund_origin_validation()`), not by a
                # context key: the credit note is posted in a later call.
                # Sin `skip_invoice_sync`: con esa llave el core no genera las
                # líneas de impuesto ni de cobro y la nota queda en cero (ver
                # `ea52357301`, que ya la quitó en 17.0).
                reverse_move = self.env['account.move'].with_context(
                    check_move_validity=False,
                ).create(move_vals)
                reverse_moves += reverse_move
            if other_moves:
                reverse_moves += super(AccountMove, other_moves)._reverse_moves(
                    other_default_values_list, cancel
                )
            return reverse_moves

        return super()._reverse_moves(default_values_list, cancel)

    def _stock_account_prepare_realtime_out_lines_vals(self):
        """The document of an inventory withdrawal by donation has no cost of
        goods sold: the goods already left the inventory with the valuation
        entry of the delivery (Debit donation expense / Credit Inventory), so
        its COGS lines would credit the inventory a second time."""
        return super(
            AccountMove, self.filtered(lambda move: not move.is_donation_withdrawal)
        )._stock_account_prepare_realtime_out_lines_vals()

    def _create_donation_withdrawal_closing_entry(self):
        """Closing entry of the document of an inventory withdrawal by donation:
        it cancels the receivable of the invoice against the accounts of its
        base and, if the withdrawal has VAT, debits the configured expense
        account with it. With the output VAT of the invoice, the net effect is
        Debit the configured account / Credit output VAT."""
        self.ensure_one()
        company = self.company_id
        partner = company.partner_id
        receivable_lines = self.line_ids.filtered(lambda l: l.display_type == "payment_term")
        product_lines = self.line_ids.filtered(lambda l: l.display_type == "product")
        tax = sum(-l.balance for l in self.line_ids if l.display_type == "tax")
        journal = company.donation_withdrawal_journal_id or self.env["account.journal"].search([
            ("type", "=", "general"), ("company_id", "=", company.id),
        ], limit=1)
        if not journal:
            raise UserError(_("There is no miscellaneous journal for the closing entry of the withdrawal."))
        line_vals = []
        bases = defaultdict(float)
        for line in product_lines:
            bases[line.account_id] += -line.balance
        for account, amount in bases.items():
            line_vals.append(Command.create({
                "name": self.name, "account_id": account.id, "debit": amount if amount > 0 else 0.0,
                "credit": -amount if amount < 0 else 0.0, "partner_id": partner.id,
            }))
        if not company.currency_id.is_zero(tax):
            line_vals.append(Command.create({
                "name": self.name, "account_id": company.donation_withdrawal_vat_account_id.id,
                "debit": tax if tax > 0 else 0.0, "credit": -tax if tax < 0 else 0.0,
                "partner_id": partner.id,
            }))
        total = sum(receivable_lines.mapped("balance"))
        line_vals.append(Command.create({
            "name": self.name, "account_id": receivable_lines[:1].account_id.id,
            "debit": -total if total < 0 else 0.0, "credit": total if total > 0 else 0.0,
            "partner_id": partner.id,
        }))
        entry = self.env["account.move"].with_company(company).create({
            "move_type": "entry",
            "journal_id": journal.id,
            "date": self.invoice_date or self.date,
            "ref": _("Closing of %s", self.name),
            "line_ids": line_vals,
        })
        entry.with_context(move_action_post_alert=True).action_post()
        (receivable_lines | entry.line_ids.filtered(
            lambda l: l.account_id == receivable_lines[:1].account_id
        )).reconcile()
        return entry

    def product_line_donation(self):
        """Adds the donation product lines to invoice_line_ids grouped by tax.
        The tax and payment term lines are generated by the core when the
        credit note is created in `_reverse_moves`.
        """
        product = self.env["product.template"].with_company(self.company_id).search(
            [("is_donation_product", "=", True)], limit=1
        )
        if not product:
            raise UserError(_("Please configure a donation product in the company settings. The product is type to service."))

        company = self.company_id or self.env.company
        donation_account_id = company.donation_account_id.id if company else False
        if not donation_account_id:
            raise UserError(_("Please configure a donation account in the company settings."))

        tax_data = self._get_tax_grouped_lines()

        invoice_line_vals = []
        for tax_key, data in tax_data.items():
            invoice_line_vals.append(
                Command.create(
                        {
                            "product_id": product.product_variant_ids[:1].id,
                            "account_id": donation_account_id,
                            "name": self.ref or product.name,
                            "quantity": 1,
                            "price_unit": data["base_amount"],
                            "tax_ids": [Command.set(data["taxes"].ids)],
                        }
                    )
                )
        return invoice_line_vals
 