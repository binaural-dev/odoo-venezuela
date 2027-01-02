import logging
import re
from collections import defaultdict

from markupsafe import Markup
from lxml import etree
from contextlib import ExitStack, contextmanager
from odoo import _, api, fields, models,Command
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare, format_date
from odoo.tools.sql import drop_index, index_definition
from odoo.tools.float_utils import float_round, float_is_zero
from odoo.tools.misc import formatLang
from odoo.tools.misc import clean_context


_logger = logging.getLogger(__name__)


class AccountMove(models.Model):
    _inherit = "account.move"
    
    invoice_date = fields.Date(copy=True, string="Rate Date")
    invoice_date_display = fields.Date(string="Invoice Date", default=fields.Date.context_today, copy=True)
    is_purchase_international = fields.Boolean(related="journal_id.is_purchase_international")
    
    @api.depends("suitable_journal_ids")
    def _compute_show_journal(self):
        """El diario se muestra siempre.

        Odoo (commit 6dca29109, 24-10-2026) lo oculta cuando solo hay un diario adecuado.
        La localización lo necesita visible en la factura: es el que define la serie, el libro fiscal y la
        numeración, y así lo ven los usuarios y escriben los formularios de prueba (Form) desde siempre.
        """
        for move in self:
            move.show_journal = True

    @api.depends('invoice_date_display', 'company_id', 'move_type', 'taxable_supply_date')
    def _compute_date(self):
        """
        Overriding just to swap the trigger from core's `invoice_date` to
        `invoice_date_display` (this localization's actual accounting-date
        source, see `_get_accounting_date_source` below) would silently
        drop the other three dependencies core's own `_compute_date`
        already relies on (`company_id`, `move_type`, `taxable_supply_date`
        - used internally via `_get_accounting_date`/`is_sale_document`/
        `_affect_tax_report`) if not re-declared here: `@api.depends` on an
        override replaces the parent's list, it doesn't extend it.
        """
        super()._compute_date()

    def get_currency_rate(self, company_id, to_currency_id, requested_date):
        """Return the rate of ``requested_date`` without the next-day shift of Odoo 20.

        The core adds a day because its rates apply from the day after their date;
        ``l10n_ve_rate`` makes the rate of a day apply on that same day.
        """
        company = self.env["res.company"].browse(company_id)
        return self.env["res.currency"]._get_conversion_rate(
            from_currency=company.currency_id,
            to_currency=self.env["res.currency"].browse(to_currency_id),
            company=company,
            date=requested_date,
        )

    def _get_accounting_date_source(self):
        """
        Overrides the base method to substitute invoice_date with invoice_date_display
        as the primary source for determining the accounting date (date).
        This allows invoice_date to be used exclusively for exchange rate calculations.
        """
        self.ensure_one()
        return self.invoice_date_display or self.date

    _unique_name = models.UniqueIndex(
        "(name, partner_id, company_id, journal_id) WHERE (state = 'posted' AND name != '/')",
        "Another entry with the same name already exists.",
    )

    @api.model
    def _sql_error_to_message(self, exc):
        """Dice qué nombre se repite y en qué diario (tarea 90435).

        No sirve poner el mensaje en ``_unique_name``: Odoo usa antes el que
        guardó ``account`` para el índice del mismo nombre."""
        if exc.diag.constraint_name == "account_move_unique_name":
            # "... (name, partner_id, company_id, journal_id)=(F/0001, 5, 1, 9) ..."
            values = re.search(r"\)=\((.+)\)", exc.diag.message_detail or "")
            values = values and values[1].rsplit(", ", 3)
            if values and len(values) == 4 and values[3].isdigit():
                journal = self.env["account.journal"].sudo().browse(int(values[3])).exists()
                return _(
                    "There is already a posted entry named %(name)s for the same "
                    "partner in journal %(journal)s. Change the number or, if it was "
                    "assigned automatically, check the sequences of the journal.",
                    name=values[0],
                    journal=journal.display_name,
                )
        return super()._sql_error_to_message(exc)

    company_currency_rate = fields.Float(
        string="Tasa de moneda de la compañía",
        compute="_compute_company_currency_rate",
        store=True,
        copy=False,
        help="Tasa de la moneda seleccionada en la compañía (campo inverse_rate_company de res.currency)",
    )

    @api.depends('currency_id')
    def _compute_company_currency_rate(self):
        for move in self:
            currency = move.currency_id
            currency_search = move.env["res.currency"].search([("id", "=", currency.id)], limit=1)
            if currency_search and hasattr(currency_search, "inverse_rate"):
                move.company_currency_rate = currency_search.inverse_rate or 1.0
            else:
                move.company_currency_rate = 1.0

    def _auto_init(self):
        """Check that the wider unique index declared in _unique_name can be created.

        _unique_name replaces core's index on (name, journal_id) by one that also includes
        partner_id and company_id. The ORM applies it at the end of super()._auto_init(); with
        duplicates it would only log an error during an install and leave account_move without a
        unique index. So, while the index in the database is not the wider one yet, look for
        posted entries with the same number for the same partner/journal/company first and stop
        with the list of cases. Nothing is renamed: renaming them changed the number of correct
        vendor bills.
        """
        cr = self.env.cr
        definition, _comment = index_definition(cr, "account_move_unique_name")
        if not definition or "partner_id" not in definition:
            self._check_unique_name_duplicates()
            # An index of that name without comment would be kept by the ORM as it is (it is
            # how support tweaks indexes): drop it so super() creates the wider one.
            drop_index(cr, "account_move_unique_name", self._table)
        # Marker of the previous implementation, which created the wider index by hand: the
        # declared _unique_name replaces it.
        drop_index(cr, "account_move_unique_name_ve", self._table)
        return super()._auto_init()

    def _check_unique_name_duplicates(self):
        """Raise if posted entries share number, partner, journal and company (first 20 cases)."""
        self.env.cr.execute(
            """
            SELECT partner.name, COALESCE(journal.name->>'en_US', journal.name::text),
                   move.name, COUNT(*)
              FROM account_move move
              JOIN res_partner partner ON partner.id = move.partner_id
              JOIN account_journal journal ON journal.id = move.journal_id
             WHERE move.state = 'posted'
               AND move.name != '/'
               AND move.partner_id IS NOT NULL
             GROUP BY move.partner_id, move.journal_id, move.company_id,
                      move.name, partner.name, journal.name
            HAVING COUNT(*) > 1
             ORDER BY COUNT(*) DESC
             LIMIT 20
            """
        )
        collisions = self.env.cr.fetchall()
        if not collisions:
            return
        cases = [
            self.env._(
                "- %(partner)s / %(journal)s / %(name)s: %(count)s entries",
                partner=partner,
                journal=journal,
                name=name,
                count=count,
            )
            for partner, journal, name, count in collisions
        ]
        if len(collisions) == 20:
            cases.append(self.env._("- ... (showing the first 20, there may be more)"))
        raise UserError(
            self.env._(
                "l10n_ve_accountant: cannot create the unique index on the number of the "
                "accounting entries because there are posted entries with the same number for "
                "the same partner/journal/company. No data was changed -- review these cases "
                "manually before installing or updating the module:\n%(cases)s",
                cases="\n".join(cases),
            )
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
        "res.currency",
        default=default_alternate_currency,
    )

    @api.onchange("move_type")
    def _onchange_move_type(self):
        self.invoice_date = False if self.move_type == "entry" else fields.Date.context_today(self)
        self.invoice_date_display = False if self.move_type == "entry" else fields.Date.context_today(self)

    @api.depends("partner_id", "company_id")
    def _compute_pricelist_id(self):
        """account_invoice_pricelist recomputes the pricelist when `partner_id`
        or `company_id` change, and changing the journal recomputes
        `company_id` (core `_compute_company_id`), and the web client also
        sends `company_id` in the write. The pricelist of an invoice created
        from a sales order in USD was replaced by the customer's default one
        (VEF) while the client still sent the USD currency, so saving failed
        with "Pricelist and Invoice need to use the same currency" (task
        16820): `_check_currency` of account_invoice_pricelist, and
        `_compute_currency_id`, make the currency follow the pricelist.

        An invoice that already has a pricelist only gets it recomputed when
        its customer changes: in the form (onchange) by comparing with the
        saved customer, in `write` through the marks set there (each mark is
        consumed here, so a later journal change in the same transaction keeps
        the pricelist). The pricelist is also recomputed when it does not belong
        to the invoice company or one of its parents.
        """
        partner_changed = self.env.cr.cache.get("_pricelist_partner_changed", set())
        keep = {}
        for invoice in self:
            pricelist = invoice.pricelist_id
            changed = invoice.id in partner_changed
            partner_changed.discard(invoice.id)
            if not pricelist:
                continue
            if pricelist.company_id and pricelist.company_id not in invoice.company_id.parent_ids:
                continue
            if invoice.id:
                if not changed:
                    keep[invoice] = pricelist
            elif invoice._origin and invoice._origin.partner_id == invoice.partner_id:
                keep[invoice] = pricelist
        super()._compute_pricelist_id()
        for invoice, pricelist in keep.items():
            invoice.pricelist_id = pricelist

    @api.onchange("journal_id")
    def _onchange_journal_id_reset_international_exempt(self):
        for move in self:
            if not move.journal_id.is_purchase_international:
                move.invoice_line_ids.update({"international_purchase_exent_product": False})

    foreign_rate = fields.Float(
        compute="_compute_rate",
        digits="Tasa",
        store=True,
        tracking=True,
    )
    


    foreign_inverse_rate = fields.Float(
        help="Rate that will be used as factor to multiply of the foreign currency for this move.",
        compute="_compute_rate",
        digits=(16, 15),
        store=True,
        index=True,
    )

    move_currency_to_company_currency_rate = fields.Float(
        string="Move Currency to Company Currency Rate",
        compute="_compute_move_currency_to_company_currency_rate",
        copy=False,
        help="The conversion rate between the move currency and the company currency at the move date.",
    )

    manually_set_rate = fields.Boolean(default=False)
    last_foreign_rate = fields.Float(copy=False)

    can_edit_tax_totals = fields.Boolean(
        compute="_compute_can_edit_tax_totals",
        help="Gates the pencil-edit on the tax_totals widget -- same "
        "group as res.currency.edit_rate, which already gates manually "
        "overriding an otherwise auto-computed fiscal figure.",
    )

    def _compute_can_edit_tax_totals(self):
        can_edit = self.env.user.has_group("l10n_ve_accountant.group_fiscal_config_support")
        for move in self:
            move.can_edit_tax_totals = can_edit

    def _inverse_tax_totals(self):
        """Gates the pencil-edit's actual write: only
        `group_fiscal_config_support` may change a tax group's amount,
        and only within `company_id.tax_totals_edit_tolerance`."""
        with self._disable_recursion({'records': self}, 'skip_invoice_sync') as disabled:
            if disabled:
                return super()._inverse_tax_totals()
        pending_chatter_entries = defaultdict(list)
        for move in self:
            if not move.is_invoice(include_receipts=True):
                continue
            invoice_totals = move.tax_totals
            if not invoice_totals:
                continue
            tolerance = move.company_id.tax_totals_edit_tolerance
            for subtotal in invoice_totals.get('subtotals') or []:
                for tax_group in subtotal.get('tax_groups') or []:
                    tax_lines = move.line_ids.filtered(
                        lambda line: line.tax_group_id.id == tax_group['id']
                    )
                    if not tax_lines:
                        continue
                    tax_group_old_amount = sum(tax_lines.mapped('amount_currency'))
                    sign = -1 if move.is_inbound() else 1
                    old_amount_currency = (
                        tax_group_old_amount - tax_group.get('non_deductible_tax_amount_currency', 0.0)
                    ) * sign
                    delta_amount = old_amount_currency - tax_group['tax_amount_currency']
                    if move.currency_id.is_zero(delta_amount):
                        continue
                    if not move.can_edit_tax_totals:
                        raise UserError(_(
                            "You are not allowed to manually edit the tax amount."
                        ))
                    if move.currency_id.compare_amounts(abs(delta_amount), tolerance) > 0:
                        raise UserError(_(
                            "The manually edited tax amount differs by %(diff)s from the "
                            "computed value, which is more than the allowed tolerance of "
                            "%(tolerance)s for %(company)s.",
                            diff=formatLang(self.env, abs(delta_amount), currency_obj=move.currency_id),
                            tolerance=formatLang(self.env, tolerance, currency_obj=move.currency_id),
                            company=move.company_id.display_name,
                        ))
                    pending_chatter_entries[move].append((
                        tax_group.get('group_name', ''),
                        old_amount_currency,
                        tax_group['tax_amount_currency'],
                    ))
        super()._inverse_tax_totals()
        self.invalidate_recordset(['tax_totals'])
        for move, entries in pending_chatter_entries.items():
            lines = [
                _(
                    "%(group)s: %(old)s → %(new)s",
                    group=group_name,
                    old=formatLang(self.env, old_amount, currency_obj=move.currency_id),
                    new=formatLang(self.env, new_amount, currency_obj=move.currency_id),
                )
                for group_name, old_amount, new_amount in entries
            ]
            body = Markup("<p>%s</p>%s") % (
                _("Manual tax amount edit by %(user)s:", user=self.env.user.display_name),
                Markup().join(Markup("<br/>%s") % line for line in lines),
            )
            move.message_post(body=body)

    vat = fields.Char(
        string="VAT",
        help="VAT of the partner",
        compute="_compute_vat",
    )

    financial_document = fields.Boolean(default=False, copy=False)

    foreign_taxable_income = fields.Monetary(
        help="Foreign Taxable Income of the invoice",
        compute="_compute_foreign_taxable_income",
        currency_field="foreign_currency_id",
    )
    total_taxed = fields.Many2one(
        "account.tax",
        help="Total Taxed of the invoice",
    )
    foreign_total_billed = fields.Monetary(
        help="Foreign Total Billed of the invoice",
        compute="_compute_foreign_total_billed",
        currency_field="foreign_currency_id",
        store=True,
    )

    detailed_amounts = fields.Json(compute="_compute_detailed_amounts")

    foreign_debit = fields.Monetary(
        compute="_compute_total_debit_credit", currency_field="foreign_currency_id"
    )
    foreign_credit = fields.Monetary(
        compute="_compute_total_debit_credit", currency_field="foreign_currency_id"
    )
    foreign_balance = fields.Monetary(
        compute="_compute_total_debit_credit", currency_field="foreign_currency_id"
    )
    foreign_untaxed_total = fields.Monetary(string="foreign untaxed total", currency_field="foreign_currency_id", store=True,
                                            compute='_compute_foreign_untaxed_total' )

    # ── Alternate-currency exchange difference traceability ──
    # No custom reversal/idempotency machinery: the standalone entry's own
    # `account.partial.reconcile.exchange_move_id` (native field) carries
    # that -- core already reverses it automatically when the partial is
    # removed (`account.partial.reconcile.unlink()`, core). `copy=True`
    # here only so that automatic reversal (a `.copy()` under the hood)
    # keeps this flag on the reversal move too, for consistent filtering.
    l10n_ve_exchange_foreign_diff_entry = fields.Boolean(
        string='Is Alternate Currency Exchange Difference Entry',
        default=False,
        copy=True,
        help="Set when this entry carries an alternate-currency exchange "
             "difference amount, native or standalone.",
    )
    l10n_ve_exchange_foreign_source_move_id = fields.Many2one(
        'account.move',
        string='Source Document (Alternate Currency Exchange Difference)',
        copy=False,
        check_company=True,
        help="Document whose reconciliation produced a standalone "
             "alternate-currency exchange difference entry -- kept even "
             "after the underlying `account.partial.reconcile` is later "
             "deleted (e.g. the settlement gets undone), since that's the "
             "only place this information would otherwise survive.",
    )
    l10n_ve_exchange_foreign_payment_move_id = fields.Many2one(
        'account.move',
        string='Settling Document (Alternate Currency Exchange Difference)',
        copy=False,
        check_company=True,
        help="Counterpart document (payment/settlement) whose reconciliation "
             "produced this standalone alternate-currency exchange "
             "difference entry -- informational only, human-readable.",
    )
    amount = fields.Float(tracking=True)

    real_portion_amount = fields.Monetary(
        string="Real Portion",
        currency_field='company_currency_id',
        help="Accumulated remainder from cross-currency rounding.",
    )
    real_portion_count = fields.Integer(
        string="Real Portion Adjustments",
        default=0,
    )
    # Stored to avoid KeyError in trigger tree when
    # account.move.line.company_currency_id (stored related)
    # forces the dependency move_id.company_currency_id
    company_currency_id = fields.Many2one(
        related='company_id.currency_id', readonly=True, store=True, precompute=True,
    )

    amount_residual_company = fields.Monetary(
        string='residual amount',
        compute='_compute_amount',
        store=True,
        currency_field='company_currency_id'
    )

    company_currency_line_totals = fields.Json(
        string="Company Currency Line Totals",
        compute="_compute_company_currency_line_totals",
        store=True,
        help="Per line, in company currency: price_unit, quantity, "
        "subtotal, subtotal_taxed, tax_amount, discount_amount, "
        "discount_type, taxes. Dict keyed by line id (str).",
    )

    @api.depends(
        'line_ids.matched_debit_ids.debit_move_id.move_id.origin_payment_id.is_matched',
        'line_ids.matched_debit_ids.debit_move_id.move_id.line_ids.amount_residual',
        'line_ids.matched_debit_ids.debit_move_id.move_id.line_ids.amount_residual_currency',
        'line_ids.matched_credit_ids.credit_move_id.move_id.origin_payment_id.is_matched',
        'line_ids.matched_credit_ids.credit_move_id.move_id.line_ids.amount_residual',
        'line_ids.matched_credit_ids.credit_move_id.move_id.line_ids.amount_residual_currency',
        'line_ids.balance',
        'line_ids.currency_id',
        'line_ids.amount_currency',
        'line_ids.amount_residual',
        'line_ids.amount_residual_currency',
        'line_ids.payment_id.state',
        'line_ids.full_reconcile_id',
        'state')
    def _compute_amount(self):
        super()._compute_amount()

        for move in self:
            total_residual_company = 0.0
            
            for line in move.line_ids:
                if line.display_type == 'payment_term':
                    total_residual_company += line.amount_residual
            sign = move.direction_sign
            move.amount_residual_company = -sign * total_residual_company

    @api.model
    def _prorate_company_currency_amount(self, lines, amount, currency):
        """Split `amount` across `lines` by |balance| share, largest-remainder
        rounded (same technique as _distribute_to_lines) so shares add up
        exactly. Returns {line.id: share}.
        """
        shares = {line.id: 0.0 for line in lines}
        if currency.is_zero(amount) or not lines:
            return shares
        weights = {line.id: abs(line.balance) for line in lines}
        total_weight = sum(weights.values())
        if currency.is_zero(total_weight):
            return shares

        sign = 1 if amount > 0 else -1
        abs_amount = abs(amount)
        remaining_units = round(abs_amount / currency.rounding)
        sorted_ids = sorted(weights, key=lambda lid: -weights[lid])
        n = len(sorted_ids)
        for i, line_id in enumerate(sorted_ids):
            if remaining_units <= 0:
                break
            if i < n - 1:
                ratio = weights[line_id] / total_weight
                units = round(currency.round(ratio * abs_amount) / currency.rounding)
                units = min(units, remaining_units)
            else:
                units = remaining_units
            shares[line_id] = sign * units * currency.rounding
            remaining_units -= units
        return shares

    @api.depends(
        "move_type",
        "invoice_line_ids.quantity",
        "invoice_line_ids.discount",
        "invoice_line_ids.tax_ids",
        "invoice_line_ids.tax_ids.price_include",
        "invoice_line_ids.display_type",
        "line_ids.display_type",
        "line_ids.tax_repartition_line_id",
        "line_ids.balance",
    )
    def _compute_company_currency_line_totals(self):
        """subtotal = each product line's own balance (already exact, post
        real-portion correction). tax_amount prorates each tax line's
        balance across the lines carrying that tax, by |balance| share.
        """
        precision = self.env['decimal.precision'].precision_get('Product Price')
        for move in self:
            if not move.is_invoice(include_receipts=True):
                move.company_currency_line_totals = {}
                continue

            cc = move.company_currency_id
            product_lines = move.line_ids.filtered(lambda l: l.display_type == 'product')
            tax_lines = move.line_ids.filtered('tax_repartition_line_id')

            lines_by_tax = defaultdict(lambda: self.env['account.move.line'])
            for line in product_lines:
                for tax in line.tax_ids.flatten_taxes_hierarchy():
                    lines_by_tax[tax] |= line

            tax_balance_by_tax = defaultdict(float)
            for tax_line in tax_lines:
                tax_balance_by_tax[tax_line.tax_repartition_line_id.tax_id] += tax_line.balance

            tax_amount_by_line_id = defaultdict(float)
            for tax, tax_balance in tax_balance_by_tax.items():
                shares = move._prorate_company_currency_amount(
                    lines_by_tax.get(tax, self.env['account.move.line']), tax_balance, cc
                )
                for line_id, share in shares.items():
                    tax_amount_by_line_id[line_id] += share

            totals = {}
            for line in product_lines:
                line_sign = -1 if float_compare(
                    line.price_subtotal, 0.0, precision_rounding=line.currency_id.rounding
                ) < 0 else 1
                subtotal = line_sign * abs(line.balance)
                tax_amount = line_sign * abs(tax_amount_by_line_id.get(line.id, 0.0))

                discount_percent = line._get_effective_discount_percent()
                discount_type = 'percent'
                denominator = line.quantity * (1 - discount_percent / 100.0)
                price_unit = (
                    float_round(subtotal / denominator, precision_digits=precision)
                    if not float_is_zero(denominator, precision_digits=precision)
                    else 0.0
                )
                discount_amount = cc.round(price_unit * line.quantity - subtotal)

                totals[str(line.id)] = {
                    'price_unit': price_unit,
                    'quantity': line.quantity,
                    'subtotal': subtotal,
                    'subtotal_taxed': subtotal + tax_amount,
                    'tax_amount': tax_amount,
                    'discount_amount': discount_amount,
                    'discount_type': discount_type,
                    'taxes': [
                        {
                            'id': tax.id,
                            'name': tax.name,
                            'price_include': tax.price_include,
                        }
                        for tax in line.tax_ids
                    ],
                }
            move.company_currency_line_totals = totals

    @api.onchange('invoice_date_display')
    def _onchange_invoice_date_display(self):
        """`invoice_date` ("Rate Date") tracks the document's own fiscal
        date for regular sale documents. Debit/Credit Notes are the
        exception: `debit_origin_id`/`reversed_entry_id` mark them as the
        SAME transaction as their origin, and their Rate Date is set to
        the origin's `invoice_date` on creation (`account_debit_note.py`,
        `account_move_reversal.py`) precisely so both documents price at
        the same rate. Re-deriving it here from the note's OWN fiscal
        date the moment someone touches the form would silently undo
        that and manufacture a spurious exchange difference between the
        two documents."""
        for move in self:
            if move.debit_origin_id or move.reversed_entry_id:
                continue
            if move._is_rate_date_locked():
                continue
            if move.invoice_date_display and move.is_sale_document(include_receipts=True):
                move.invoice_date = move.invoice_date_display

    l10n_ve_purchase_date_follows_rate = fields.Boolean(
        related="company_id.l10n_ve_purchase_date_follows_rate",
    )
    l10n_ve_can_edit_purchase_dates = fields.Boolean(
        string="Can Edit Purchase Dates",
        compute="_compute_l10n_ve_can_edit_purchase_dates",
    )

    @api.depends_context("uid")
    def _compute_l10n_ve_can_edit_purchase_dates(self):
        allowed = self.env.user.has_group("l10n_ve_accountant.group_edit_purchase_dates")
        for move in self:
            move.l10n_ve_can_edit_purchase_dates = allowed

    def _l10n_ve_purchase_date_follows_rate(self):
        """True when the Invoice Date (`invoice_date_display`) of this
        purchase document must take its Rate Date (`invoice_date`): the
        company enables "Purchase Invoice Date Follows the Rate Date"."""
        self.ensure_one()
        return bool(
            self.is_purchase_document(include_receipts=True)
            and self.company_id.l10n_ve_purchase_date_follows_rate
        )

    @api.onchange("invoice_date")
    def _onchange_invoice_date_purchase_follows_rate(self):
        """Vendor bills: the Invoice Date follows the Rate Date when the
        company enables it. Only the form is affected: documents created
        by code (other modules, integrations) keep the dates they send."""
        for move in self:
            if move.invoice_date and move._l10n_ve_purchase_date_follows_rate():
                move.invoice_date_display = move.invoice_date

    def _l10n_ve_manual_note_document_date(self, note_date):
        """Invoice Date of a credit/debit note created by hand from this
        document (`self` is the origin). With "Purchase Invoice Date
        Follows the Rate Date" the note takes its Rate Date, which is
        always the origin's, as long as the origin itself has both dates
        equal (a bill posted before enabling it may not, and its note keeps
        the wizard date so it is not blocked as earlier than the bill).

        Notes created automatically by other modules pass the context
        `l10n_ve_note_keeps_document_date` and keep the wizard date."""
        self.ensure_one()
        if (
            self.invoice_date
            and self.invoice_date == self.invoice_date_display
            and not self.env.context.get("l10n_ve_note_keeps_document_date")
            and self._l10n_ve_purchase_date_follows_rate()
        ):
            return self.invoice_date
        return note_date

    def _l10n_ve_check_note_date(self, note_date):
        """A Credit/Debit Note is the same transaction as its origin, so its
        document date (`invoice_date_display`) must fall between the
        origin's own document date and today. `self` are the origin
        documents the note is issued against."""
        today = fields.Date.context_today(self)
        for origin in self.filtered(lambda m: m.is_invoice(include_receipts=True)):
            origin_date = origin.invoice_date_display or origin.date
            if note_date > today:
                raise ValidationError(_(
                    "The note date (%(value)s) cannot be later than today (%(today)s).",
                    value=format_date(self.env, note_date),
                    today=format_date(self.env, today),
                ))
            if origin_date and note_date < origin_date:
                raise ValidationError(_(
                    "The note date (%(value)s) cannot be earlier than the date "
                    "of the original document %(origin)s (%(origin_date)s).",
                    value=format_date(self.env, note_date),
                    origin=origin.display_name,
                    origin_date=format_date(self.env, origin_date),
                ))

    @api.model
    def search_read(self, domain=None, fields=None, offset=0, limit=None, order=None):
        context = self.with_context(active_test=False)
        return super(AccountMove, context).search_read(domain, fields, offset, limit, order)
    
    @api.depends("tax_totals", "currency_id", "invoice_date", "amount_untaxed")
    def _compute_foreign_untaxed_total(self):
        """
        Compute the foreign total untaxed of the invoice using the tax_totals
        """
        for move in self:
            move.foreign_untaxed_total = 0
            if not (
                move.invoice_line_ids
                and move.is_invoice(include_receipts=True)
                and move.tax_totals
            ):
                continue
            fc = move.company_id.foreign_currency_id
            if (
                move.currency_id
                and move.currency_id != move.company_id.currency_id
                and move.currency_id != fc
            ):
                move.foreign_untaxed_total = move.currency_id._convert(
                    move.amount_untaxed,
                    fc,
                    move.company_id,
                    move.invoice_date or fields.Date.context_today(move),
                )
            else:
                move.foreign_untaxed_total = move.tax_totals.get(
                    "base_amount_foreign_currency", 0
                )
         
    @api.depends('currency_id', 'invoice_date', 'invoice_currency_rate', 'foreign_rate')
    def _compute_move_currency_to_company_currency_rate(self):
        '''
        Rate of the move currency read from the document's stored rate, so it
        keeps the one it was confirmed with. Falls back to the rate of the date
        when the document has none.'''
        for move in self:
            if move.currency_id == move.company_currency_id:
                stored_rate = move.foreign_rate
            else:
                stored_rate = 1 / move.invoice_currency_rate if move.invoice_currency_rate else 0.0
            if stored_rate:
                move.move_currency_to_company_currency_rate = stored_rate
            elif move.currency_id == move.company_currency_id:
                move.move_currency_to_company_currency_rate = move.currency_id._get_conversion_rate(
                    from_currency=move.foreign_currency_id,
                    to_currency=move.company_currency_id,
                    company=move.company_id,
                    date=move._get_invoice_currency_rate_date(),
                )
            else:
                move.move_currency_to_company_currency_rate = move.currency_id._get_conversion_rate(
                    from_currency=move.currency_id,
                    to_currency=move.company_currency_id,
                    company=move.company_id,
                    date=move._get_invoice_currency_rate_date(),
                )

    @api.depends("line_ids.foreign_debit", "line_ids.foreign_credit", "currency_id", "amount_total", "invoice_date")
    def _compute_total_debit_credit(self):
        for move in self:
            fc = move.company_id.foreign_currency_id
            if (
                move.is_invoice(include_receipts=True)
                and move.currency_id
                and move.currency_id != move.company_id.currency_id
                and move.currency_id != fc
            ):
                total = move.currency_id._convert(
                    move.amount_total,
                    fc,
                    move.company_id,
                    move.invoice_date or fields.Date.context_today(move),
                )
                move.foreign_debit = total
                move.foreign_credit = total
            else:
                move.foreign_debit = sum(move.line_ids.mapped("foreign_debit"))
                move.foreign_credit = sum(move.line_ids.mapped("foreign_credit"))
            move.foreign_balance = move.foreign_debit - move.foreign_credit

    @api.depends("invoice_line_ids", "tax_totals")
    def _compute_detailed_amounts(self):
        """Gross, discount, base and taxes of the Sales Details report, in the
        document currency. Base and taxes come from `tax_totals`. The gross of a
        discounted line is its exact (unrounded) base before the discount, as
        the taxes computation gives it, so it leaves price-included taxes out
        and is not rebuilt from the rounded subtotal; its discount is what it
        loses from there down to its subtotal. A line without discount adds its
        subtotal, so gross minus discount stays the sum of the subtotals."""
        AccountTax = self.env["account.tax"]
        for record in self:
            if not record.tax_totals:
                record.detailed_amounts = dict()
                continue
            base_amount = record.tax_totals.get("base_amount_currency", 0)
            amount_taxed = record.tax_totals.get("tax_amount_currency", 0)
            total = 0
            discount_amount = 0
            for line in record.invoice_line_ids.filtered(lambda il: il.display_type == "product"):
                if not line._get_effective_discount_percent():
                    total += line.price_subtotal
                    continue
                base_line = record._prepare_product_base_line_for_taxes_computation(line)
                base_line["discount"] = 0.0
                AccountTax._add_tax_details_in_base_line(
                    base_line, record.company_id, rounding_method="round_globally"
                )
                gross = base_line["tax_details"]["raw_total_excluded_currency"]
                total += gross
                discount_amount += gross - line.price_subtotal

            record.detailed_amounts = dict(
                {
                    "gross_amount": total,
                    "formatted_gross_amount": formatLang(
                        self.env, total, currency_obj=record.currency_id
                    ),
                    "discount_amount": discount_amount,
                    "formatted_discount_amount": formatLang(
                        self.env, discount_amount, currency_obj=record.currency_id
                    ),
                    "gross_discount_amount": base_amount,
                    "formatted_gross_discount_amount": formatLang(
                        self.env, base_amount, currency_obj=record.currency_id
                    ),
                    "taxes_amount": amount_taxed,
                    "formatted_taxes_amount": formatLang(
                        self.env, amount_taxed, currency_obj=record.currency_id
                    ),
                }
            )

    @api.model
    def get_view(self, view_id=None, view_type="form", **options):
        """
        This method is used to get the view of the account move form and add the foreign currency
        symbol to the page title.

        Parameters
        ----------
        view_id : int
            The id of the view

        view_type : str
            The type of the view

        options : dict
            The options of the view

        Returns
        -------
        type = dict
            The view of the account move form with the foreign currency symbol added to the page
            title.
        """
        foreign_currency_id = self.env.company.foreign_currency_id.id
        res = super().get_view(view_id, view_type, **options)

        if foreign_currency_id:
            foreign_currency_record = self.env["res.currency"].search(
                [("id", "=", int(foreign_currency_id))]
            )
            foreign_currency_name = foreign_currency_record.name or ""
            company_currency_symbol = self.env.company.currency_id.symbol or ""
            if view_type == "form":
                view_id = self.env.ref(
                    "l10n_ve_accountant.view_account_move_form_l10n_ve_accountant"
                ).id
                doc = etree.XML(res["arch"])
                foreign_subtotal_line = doc.xpath("//page[@id='invoice_tab'][1]/field[1]/list[1]/field[@name='foreign_subtotal']")
                foreign_price_line = doc.xpath("//page[@id='invoice_tab'][1]/field[1]/list[1]/field[@name='foreign_price']")
                if foreign_subtotal_line:
                    foreign_subtotal_line[0].set("string", _("Subtotal") + " " + foreign_currency_name)
                if foreign_price_line:
                    foreign_price_line[0].set("string", _("Price") + " " + foreign_currency_name)
                res["arch"] = etree.tostring(doc, encoding="unicode")

            if view_type == "list":
                view_id = self.env.ref(
                    "l10n_ve_accountant.l10n_ve_accountant_view_invoice_tree_inherit"
                ).id
                doc = etree.XML(res["arch"])
                foreign_total_billed_column = doc.xpath("//list/field[@name='foreign_total_billed']")
                foreign_untaxed_total_column = doc.xpath("//list/field[@name='foreign_untaxed_total']")
                amount_total_signed_column = doc.xpath("//list/field[@name='amount_total_signed']")
                amount_untaxed_signed_column = doc.xpath("//list/field[@name='amount_untaxed_signed']")
                if foreign_total_billed_column:
                    foreign_total_billed_column[0].set(
                        "string", _("Total") + " " + foreign_currency_name
                    )
                if foreign_untaxed_total_column:
                    foreign_untaxed_total_column[0].set(
                        "string", _("Untaxed Total") + " " + foreign_currency_name
                    )
                if amount_total_signed_column:
                    amount_total_signed_column[0].set(
                        "string", _("Total") + " " + company_currency_symbol
                    )
                if amount_untaxed_signed_column:
                    amount_untaxed_signed_column[0].set(
                        "string", _("Untaxed Total") + " " + company_currency_symbol
                    )
                
                res["arch"] = etree.tostring(doc, encoding="unicode")
        return res

    @api.model_create_multi
    def create(self, vals_list):
        """
        Ensure that the foreign_rate and foreign_inverse_rate are computed and computes the foreign
        debit and foreign credit of the line_ids fields (journal entries) when the move is created.
        """
        moves = super().create(vals_list)
        precision = self.env["decimal.precision"].precision_get("Tasa")

        for move in moves:
            move._compute_rate()
            if move.move_type in ["out_refund", "in_refund"] and move.reversed_entry_id:
                move.foreign_rate = move.reversed_entry_id.foreign_rate
                move.foreign_inverse_rate = move.reversed_entry_id.foreign_inverse_rate
            # Reverso de un asiento: hereda la tasa del original igual que en
            # _compute_rate_for_documents, aunque su fecha no tenga tasa. Se omite la consulta
            # de abajo (que lanzaria) y el mensaje de tasa manual no aplica.
            if (
                move.move_type == "entry"
                and move.reversed_entry_id
                and move.reversed_entry_id._has_foreign_rate()
            ):
                move.foreign_rate = move.reversed_entry_id.foreign_rate
                move.foreign_inverse_rate = move.reversed_entry_id.foreign_inverse_rate
                continue
            Rate = self.env["res.currency.rate"]
            # La tasa de un asiento (entry) es la de su fecha contable (`date`), como en
            # _compute_rate_for_documents; invoice_date no es su fecha de tasa y trae el "hoy"
            # por defecto, asi que un asiento con fecha pasada o futura fallaba si hoy no tenia
            # tasa. Los demas documentos conservan invoice_date (o el hoy del usuario si falta).
            if move.move_type == "entry":
                rate_date = move.date or fields.Date.context_today(move)
            else:
                rate_date = move.invoice_date or move.date or fields.Date.context_today(move)
            # Esta consulta solo alimenta el mensaje de chatter de abajo. Un asiento manual
            # diferible (ver _is_rate_deferrable) puede no tener tasa todavia: se busca sin
            # lanzar y, si no hay, no se publica el mensaje. El resto sigue lanzando.
            deferrable = move._is_rate_deferrable()
            rate_values = Rate.compute_rate(
                move.foreign_currency_id.id,
                rate_date,
                raise_if_not_found=not deferrable,
            )
            if deferrable and move.foreign_currency_id and not rate_values:
                continue
            last_foreign_rate = rate_values.get("foreign_rate", 0)
            if move.manually_set_rate and rate_values and float_compare(
                move.foreign_rate, last_foreign_rate, precision_digits=precision
            ):
                move.message_post(
                    body=_(
                        "The rate has been updated from %(last_rate)s to %(rate)s ",
                    )
                    % ({"rate": move.foreign_rate, "last_rate": last_foreign_rate})
                )

        return moves

    RATE_DATE_FIELDS = ("invoice_date", "invoice_date_display", "date")

    def _drop_unchanged_rate_dates(self, vals):
        """
        Remove from ``vals`` the date fields that would not change anything on
        documents that were already confirmed once (``posted_before``).

        Why: ``foreign_rate`` / ``foreign_inverse_rate`` (``_compute_rate``,
        which depends on ``invoice_date`` and ``date``) and core's
        ``invoice_currency_rate`` (which depends on ``invoice_date``,
        ``taxable_supply_date``, ``currency_id`` and ``company_id``) are stored
        computed fields. Odoo recomputes them every time one of their
        dependencies is *written*, even when the value written is the one it
        already has. So ``move.write({'invoice_date': move.invoice_date})`` on
        a document reset to draft replaces the rates it was confirmed with by
        the rate of that date *as it is today*, which may have been edited
        after confirming: the alternate-currency columns stop matching the
        amounts in company currency.

        The web client does not send an unchanged date on its own (it only
        sends what the user changed; ``foreign_rate`` travels hidden with
        ``force_save``), so this guards against any other caller (RPC,
        imports, other modules).

        Scope and limits:
        - Only the date fields in ``RATE_DATE_FIELDS``. Writing the same
          ``currency_id``, ``company_id`` or ``taxable_supply_date`` still
          recomputes ``invoice_currency_rate``.
        - Only when every record of the recordset has ``posted_before``; in a
          mixed batch nothing is dropped. A draft never confirmed keeps
          recomputing as before.
        - A date that really changes is never dropped, so the rates follow it.
        - Nothing is dropped if any record is ``posted``: core keeps raising
          its read-only error there. It does not look at ``manually_set_rate``.
        """
        keys = [f for f in self.RATE_DATE_FIELDS if f in vals]
        if (
            not keys
            or not self
            or not all(self.mapped("posted_before"))
            or any(move.state == "posted" for move in self)
        ):
            return vals
        vals = dict(vals)
        for fname in keys:
            new_value = self._fields[fname].convert_to_cache(vals[fname], self)
            if all(move[fname] == new_value for move in self):
                del vals[fname]
        return vals

    def _clear_transient_rate_caches(self):
        """Forget the per-transaction "already done" marks, as a new web
        request would start without them."""
        cache = self.env.cr.cache
        for move in self:
            cache.pop(("_real_portion_distributed", move.id), None)
        cache.pop("_dynamic_lines_in_progress", None)

    def write(self, vals):
        """
        Drops date writes that change nothing on documents confirmed before
        (see ``_drop_unchanged_rate_dates``), then records ``last_foreign_rate``
        and posts the "rate updated" note when ``foreign_rate`` is edited by hand.
        """
        vals = self._drop_unchanged_rate_dates(vals)
        # TODO: To be done for flexible integration
        if vals.get("foreign_rate", False):
            for move in self:
                vals.update({"last_foreign_rate": move.foreign_rate})
        # The pricelist is only recomputed when the customer changes (task 16820).
        if "partner_id" in vals:
            marks = self.env.cr.cache.setdefault("_pricelist_partner_changed", set())
            marks.update(move.id for move in self if move.partner_id.id != vals["partner_id"])
        res = super().write(vals)
        for move in self:
            if (
                vals.get("foreign_rate", False)
                and move.manually_set_rate
                and float_compare(
                    move.foreign_rate,
                    move.last_foreign_rate,
                    precision_digits=self.env["decimal.precision"].precision_get("Tasa"),
                )
            ):
                move.message_post(
                    body=_(
                        "The rate has been updated from %(last_rate)s to %(rate)s ",
                    )
                    % ({"rate": move.foreign_rate, "last_rate": move.last_foreign_rate})
                )

        return res

    def button_update_prices_from_pricelist(self):
        """The button applies the pricelist to every line, including the manual
        prices that _compute_price_unit protects (task 84438)."""
        return super(
            AccountMove, self.with_context(force_price_recomputation=True)
        ).button_update_prices_from_pricelist()

    @api.constrains("invoice_line_ids")
    def _check_taxes_id(self):
        for moves in self:
            if moves.move_type == "entry":
                continue

            for line in moves.invoice_line_ids:
                if (
                    len(line.tax_ids) != 1
                    and line.display_type == "product"
                    and self.env.company.unique_tax
                ):
                    raise ValidationError(_("This product must have only one tax."))

    def legacy_compute_line_ids_foreign_debit_and_credit(self):
        """
        This method is used to compute the foreign debit and foreign credit of the line_ids field
        (journal entries) based on certain parameters.

        As each product line of the invoice lines has an equivalent in the journal entries, the
        foreign debit and foreign credit of the journal entries that corresponds to each invoice
        line will be the foreign subtotal of its equivalent product line.

        The tax lines of the journal entries does not have an equivalent on the invoice lines, so
        the foreign debit and foreign credit of the journal entries that corresponds to each tax
        will be the sum of the foreign subtotal of the lines from which the tax line is computed
        multiplied by the tax rate.

        When the entry has a payable or receivable account, the foreign debit and foreign credit
        will be the sum of the foreign credit or the foreign credit of all the other entries
        (line_ids) of the move (if the line has debit it will be the sum of the foreign credits,
        if it has credit it will be the sum of the foreign debits).

        If none of this is true and the currency of the journal entry is the same as the foreign
        currency of the company, the currency amount will be the one used to set the foreign debit
        or foreign credit on the corresponding line.

        And if there are two lines and one of them is in foreign currency, the amount placed in
        amount in currency will be placed in both corresponding lines in foreign debit and credit.

        If all the lines are made in the alternate currency, it will take the amount in amount in
        currency

        If the adjustment is placed, it overwrites both lines so that they are the same amount

        Ohterwise, if the move is not an invoice the foreign debit and foreign credit will be the
        debit and credit of the line multiplied by the inverse rate.

        In any case, if the foreign debit or foreign credit adjustments are set, the foreign debit
        and foreign credit will be the foreign debit or foreign credit adjustments.
        """
        self.ensure_one()
        subtotals_by_name = self.get_invoice_line_ids_subtotals_by_name()
        is_invoice = self.is_invoice(include_receipts=True)
        receivable_and_payable_account_types = {"asset_receivable", "liability_payable"}
        # self.line_ids.update({"foreign_debit": 0, "foreign_credit": 0})
        payment = self.origin_payment_id

        # If the move is a retention payment we need to use the retention_foreign_amount of the
        # payment to compute the foreign debit/credit.
        if (
            payment
            and "retention_foreign_amount" in self.env["account.payment"]._fields
            and payment.is_retention
        ):
            for line in self.line_ids:
                line.update({"foreign_debit": 0, "foreign_credit": 0})
                if line.debit != 0:
                    line.foreign_debit = payment.retention_foreign_amount
                if line.credit != 0:
                    line.foreign_credit = payment.retention_foreign_amount
        else:
            line_foreign_currency_id = [
                line
                for line in self.line_ids
                if line.currency_id == self.env.company.foreign_currency_id
            ]

            for line in self.line_ids.sorted(lambda l: l.tax_ids, reverse=True):
                # If the line is an adjustment line, the foreign debit and foreign credit will be
                # the foreign debit and foreign credit adjustment fields.
                if line.not_foreign_recalculate:
                    continue

                line.update({"foreign_debit": 0, "foreign_credit": 0})

                # If the line is an adjustment line, the foreign debit and foreign credit will be
                # the foreign debit and foreign credit adjustment fields.
                if (
                    line.foreign_debit_adjustment + line.foreign_credit_adjustment
                ) != 0:
                    line.foreign_debit = abs(line.foreign_debit_adjustment)
                    line.foreign_credit = abs(line.foreign_credit_adjustment)
                    continue

                if (
                    len(self.line_ids) == 2
                    and len(line_foreign_currency_id) == 1
                    and line_foreign_currency_id[0].id != line.id
                ):
                    line_foreign_id = line_foreign_currency_id[0]
                    if (
                        line_foreign_id.foreign_debit_adjustment
                        + line_foreign_id.foreign_credit_adjustment
                    ) != 0:
                        line.foreign_debit = abs(line.foreign_debit_adjustment)
                        line.foreign_credit = abs(line.foreign_credit_adjustment)
                    else:
                        line.foreign_debit = (
                            abs(line_foreign_id.amount_currency)
                            if line_foreign_id.amount_currency < 0
                            else 0
                        )
                        line.foreign_credit = (
                            abs(line_foreign_id.amount_currency)
                            if line_foreign_id.amount_currency > 0
                            else 0
                        )
                    continue

                if (
                    len(line_foreign_currency_id) == len(self.line_ids)
                    and line.amount_currency != 0
                ):
                    if line.amount_currency > 0:
                        line.foreign_debit = abs(line.amount_currency)

                    if line.amount_currency < 0:
                        line.foreign_credit = abs(line.amount_currency)

                    continue

                line_name = line.name or False
                currency_id = self.env.company.currency_id
                subtotal_found = False
                if is_invoice and line_name in subtotals_by_name:
                    for subtotals in subtotals_by_name[line_name]:
                        if (
                            float_compare(
                                line.debit,
                                subtotals["price_subtotal"],
                                precision_digits=currency_id.decimal_places,
                            )
                            == 0
                        ):
                            line.foreign_debit = subtotals["foreign_subtotal"]
                            subtotal_found = True
                        if (
                            float_compare(
                                line.credit,
                                subtotals["price_subtotal"],
                                precision_digits=currency_id.decimal_places,
                            )
                            == 0
                        ):
                            line.foreign_credit = subtotals["foreign_subtotal"]
                            subtotal_found = True
                        if subtotal_found:
                            subtotals_by_name[line_name].remove(subtotals)
                            break
                    continue

                lines_with_same_tax = self.line_ids.filtered(
                    lambda l: l.tax_ids and l.tax_ids.name == line_name
                )

                if not (lines_with_same_tax and line_name):
                    line.foreign_debit = line.debit * self.foreign_inverse_rate
                    line.foreign_credit = line.credit * self.foreign_inverse_rate
                    continue

                def amount_by_line(lines, balance="debit"):
                    amount = 0
                    for line in lines:
                        balance_amount = line.foreign_debit
                        if balance == "credit":
                            balance_amount = line.foreign_credit
                        tax_amount = line.tax_ids._get_tax_details(
                            line.price_unit,
                            line.quantity,
                        )
                        if (
                            self.env.company.tax_calculation_rounding_method
                            == "round_globally"
                        ):
                            amount += tax_amount
                        else:
                            amount += float_round(
                                tax_amount,
                                precision_rounding=line.foreign_currency_id.rounding,
                            )
                    return amount

                line.foreign_debit = amount_by_line(lines_with_same_tax, "debit")
                line.foreign_credit = amount_by_line(lines_with_same_tax, "credit")

        account_payable_or_receivable_line = self.line_ids.filtered(
            lambda l: l.account_id.account_type in receivable_and_payable_account_types
        )

        # We need to do this because the POS moves can have more than 1 journal entries with a
        # payable or receivable account, and in those cases is necessary that the foreign
        # debit/credit of that entry is computed using the rate, the same applies to the moves that
        # are not invoices.
        if (
            len(account_payable_or_receivable_line) > 1
            or (
                payment
                and "is_igtf_on_foreign_exchange" in self.env["account.payment"]._fields
                and payment.is_igtf_on_foreign_exchange
            )
            or not self.is_invoice(include_receipts=True)
        ):
            return

        if (
            account_payable_or_receivable_line.currency_id
            != self.env.company.foreign_currency_id
        ):
            if account_payable_or_receivable_line.debit > 0:
                account_payable_or_receivable_line.foreign_debit = sum(
                    self.line_ids.mapped("foreign_credit")
                )
            if account_payable_or_receivable_line.credit > 0:
                account_payable_or_receivable_line.foreign_credit = sum(
                    self.line_ids.mapped("foreign_debit")
                )

    def get_invoice_line_ids_subtotals_by_name(self):
        """
        This method is used to get the subtotal and foreign_subtotal of the invoice lines grouped
        by the lines names.

        It is meant to be used on the compute_line_ids_foreign_debit_and_credit method of this same
        model, and as there we use it to set the amounts of the foreign debit and foreign credit
        of the move lines and that values shoudn't be negative, we pass the absolute value of the
        subtotals.

        Returns
        -------
        type = defaultdict(list(dict))
            The subtotal and foreign subtotal of the invoice lines grouped by the lines names.
        """
        self.ensure_one()
        subtotals_by_name = defaultdict(list)
        for line in self.invoice_line_ids:
            subtotals_by_name[line.name].append(
                {
                    "price_subtotal": abs(line.price_subtotal),
                    "foreign_subtotal": abs(line.foreign_subtotal),
                }
            )
        return subtotals_by_name

    @api.depends("partner_id")
    def _compute_vat(self):
        """
        Compute the vat of the partner and add the prefix to it if it exists in the partner record
        """
        for move in self:
            if move.partner_id.prefix_vat and move.partner_id.vat:
                vat = str(move.partner_id.prefix_vat) + str(move.partner_id.vat)
            else:
                vat = str(move.partner_id.vat) if move.partner_id.vat else ''
            move.vat = vat.upper()

    @api.depends("invoice_date", "date")
    def _compute_rate(self):
        """
        Compute the rate of the invoice using the compute_rate method of the res.currency.rate model.

        Depends on both dates because `_compute_rate_for_documents` reads
        `invoice_date` ("Rate Date") for invoices and `date` (accounting
        date) for entries, falling back to `date` when `invoice_date` is empty.
        """
        self._compute_rate_for_documents(self)

    def _has_foreign_rate(self):
        """True si la tasa ya tiene un valor util (con la precision de "Tasa", no solo != 0)."""
        self.ensure_one()
        precision = self.env["decimal.precision"].precision_get("Tasa")
        return not float_is_zero(self.foreign_rate, precision_digits=precision)

    def _is_rate_date_locked(self):
        """Hook: True si la Rate Date esta bloqueada por la configuracion (la factura usa la
        fecha de tasa de su orden) y no debe seguir a la fecha de la factura. Ventas la
        implementa para sus facturas."""
        self.ensure_one()
        return False

    def _is_rate_deferrable(self):
        """Hook: True si el documento puede quedar sin tasa en borrador y calcularla al
        publicar; False si la exige exacta desde que se crea.

        Regla: facturas, notas, recibos y pagos exigen siempre la tasa exacta de su fecha.
        Solo un asiento manual (`move_type == 'entry'`) se puede crear en borrador con fecha
        futura o sin tasa (queda con `foreign_rate` en 0); al publicar, `_post` recalcula la
        tasa exacta de `date` y lanza UserError si no existe.

        No son diferibles, aunque sean `entry`, los asientos que genera otro proceso y que
        deben tener tasa desde su creacion:
        - asiento de pago (`origin_payment_id`);
        - asiento de extracto bancario (`statement_line_id`, o el contexto
          `is_statement_line`: el core crea el asiento con ese contexto y escribe
          `statement_line_id` DESPUES, ver account.bank.statement.line);
        - asiento de inventario (`stock_move_ids`, solo si stock_account esta instalado);
        - asiento de sesion de PdV (`pos_session_ids`, solo si point_of_sale esta instalado);
        - reverso (`reversed_entry_id`): hereda la tasa del original;
        - asiento de diferencia cambiaria (`l10n_ve_exchange_foreign_diff_entry`) o del
          diario de diferencia cambiaria de la compania: sus lineas no usan la tasa de
          cabecera (`_skip_foreign_compute`)."""
        self.ensure_one()
        if self.move_type != "entry":
            return False
        if (
            self.origin_payment_id
            or self.statement_line_id
            or self.env.context.get("is_statement_line")
            or self.reversed_entry_id
            or self.l10n_ve_exchange_foreign_diff_entry
        ):
            return False
        # campos de modulos opcionales (stock_account / point_of_sale)
        if "stock_move_ids" in self._fields and self.stock_move_ids:
            return False
        if "pos_session_ids" in self._fields and self.pos_session_ids:
            return False
        return not self._is_exchange_journal_entry()

    def _is_exchange_journal_entry(self):
        """True si el asiento esta en el diario de diferencia cambiaria de la compania."""
        self.ensure_one()
        exchange_journal = self.company_id.currency_exchange_journal_id
        return bool(exchange_journal and self.journal_id == exchange_journal)

    def _get_rate_date(self):
        """Fecha con la que se busca la tasa: la Rate Date en facturas (la fecha contable de
        respaldo) y la fecha contable en asientos, cuyo invoice_date solo trae el "hoy"."""
        self.ensure_one()
        if self.move_type == "entry":
            return self.date
        return self.invoice_date or self.date

    @api.model
    def _compute_rate_for_documents(self, documents):
        """
        Compute the rate for a set of documents (sale or purchase invoices, entries).
        """
        Rate = self.env["res.currency.rate"]

        for move in documents:
            if move.manually_set_rate and move._has_foreign_rate():
                continue
            # "Rate Date" (invoice_date) drives the rate for every invoice,
            # purchases included. An entry's invoice_date is just the default
            # "today", so entries use the accounting date.
            rate_date = move._get_rate_date() or fields.Date.context_today(move)
            # Registro virtual del form (onchange) de un borrador ya guardado: si la
            # fecha vuelve a la original se conserva la tasa que ya tenia, en vez de
            # recalcularla con la tasa actual del dia.
            origin = move._origin
            if (
                origin
                and isinstance(move.id, api.NewId)
                and origin._has_foreign_rate()
                and origin._get_rate_date() == rate_date
            ):
                move.foreign_rate = origin.foreign_rate
                move.foreign_inverse_rate = origin.foreign_inverse_rate
                continue
            # Reverso de un asiento: mantiene la tasa del original (no la de su propia fecha).
            if (
                move.move_type == "entry"
                and move.reversed_entry_id
                and move.reversed_entry_id._has_foreign_rate()
            ):
                move.foreign_rate = move.reversed_entry_id.foreign_rate
                move.foreign_inverse_rate = move.reversed_entry_id.foreign_inverse_rate
                continue
            # Un asiento manual en borrador puede quedar sin tasa (se calcula al publicar,
            # ver _post); el resto exige la tasa exacta y lanza si no existe.
            deferrable = move._is_rate_deferrable() and move.state == "draft"
            rate_values = Rate.compute_rate(
                move.foreign_currency_id.id,
                rate_date,
                raise_if_not_found=not deferrable,
            )
            if deferrable and move.foreign_currency_id and not rate_values:
                move.foreign_rate = 0
                move.foreign_inverse_rate = 0
                continue
            move.foreign_rate = rate_values.get("foreign_rate", 0)
            move.foreign_inverse_rate = rate_values.get("foreign_inverse_rate", 0)

    @api.depends("tax_totals")
    def _compute_foreign_taxable_income(self):
        """
        Compute the foreign taxable income of the invoice
        """
        for move in self:
            move.foreign_taxable_income = False
            if move.is_invoice() and move.invoice_line_ids:
                move.foreign_taxable_income = move.tax_totals.get(
                    "base_amount_foreign_currency", 0
                )

    @api.depends(
        "tax_totals",
        "currency_id",
        "invoice_date",
        "amount_total",
        "move_type",
        "line_ids.foreign_debit",
    )
    def _compute_foreign_total_billed(self):
        for move in self:
            move.foreign_total_billed = 0
            if not move.is_invoice(include_receipts=True):
                # Asientos que no son factura (pagos, cierres del PdV, diversos): no
                # tienen tax_totals. Se usa la suma del debe en moneda alterna, el mismo
                # criterio con el que Odoo calcula amount_total de un asiento (suma del
                # debe), para que la columna "Total USD" equivalga al "Total" en Bs.
                move.foreign_total_billed = sum(move.line_ids.mapped("foreign_debit"))
                continue
            if not (move.invoice_line_ids and move.tax_totals):
                continue
            # Una sola via de conversion: tax_totals ya trae el total en
            # moneda alterna, tambien cuando el documento esta en una tercera
            # moneda, porque total_amount_foreign_currency se arma desde el
            # foreign_price de cada linea. Convertir aparte con _convert()
            # daria un valor que no cuadra con la suma de los foreign_subtotal
            # de las lineas.
            move.foreign_total_billed = move.tax_totals.get(
                "total_amount_foreign_currency", 0
            )

    #override of base
    @api.depends(
        'invoice_line_ids.currency_rate',
        'invoice_line_ids.tax_base_amount',
        'invoice_line_ids.tax_line_id',
        'invoice_line_ids.price_total',
        'invoice_line_ids.price_subtotal',
        'invoice_payment_term_id',
        'currency_id',
        'foreign_rate',
    )
    def _compute_tax_totals(self):
        """Delegates straight to `super()`, without the per-record
        `with_context(active_id=..., active_model=...)` this used to set
        before iterating -- `with_context()` builds a new `Environment`
        for every invoice (walking the transaction's live environment
        registry), which in this project (with very deep `super()`
        chains) is one of several spots that could end in a real
        `RecursionError` while reconciling payments.

        `account_tax._get_tax_totals_summary` (`l10n_ve_accountant`)
        derives `record` (the invoice) FIRST from
        `base_lines[0]['record'].move_id` -- only falling back to the
        context's `active_id`/`active_model` if that fails -- but that
        method's currency/rate/discount branch used to compare the
        STRING `active_model == "account.move"` (never set by this
        `base_lines`-derived path) instead of `record._name`, so removing
        the per-record `with_context()` without also fixing that
        condition left that branch permanently dead outside a real UI
        action (crons, reconciliation-triggered recomputes, reports) --
        see the fix in `account_tax.py`.

        The `@api.depends` above is kept (needed for `foreign_rate`,
        specific to this project) but the call itself is delegated
        directly, with no per-record context."""
        super()._compute_tax_totals()

    @api.onchange("foreign_rate")
    def _onchange_foreign_rate(self):
        """
        Onchange the foreign rate and compute the foreign inverse rate
        """
        if self.foreign_rate < 0 or self.foreign_inverse_rate < 0:
            raise ValidationError(_("The rate entered cannot be negative"))
        Rate = self.env["res.currency.rate"]
        for move in self:
            if not move.foreign_rate:
                return
            move.foreign_inverse_rate = Rate.compute_inverse_rate(move.foreign_rate)

    @api.onchange("foreign_inverse_rate")
    def _onchange_foreign_inverse_rate(self):
        """
        Onchange the foreign rate and compute the foreign inverse rate
        """
        if self.foreign_inverse_rate < 0:
            raise ValidationError(_("The rate entered cannot be negative."))
        elif self.foreign_inverse_rate == 0:
            raise ValidationError(_("The rate entered cannot be zero."))

    def _get_payments(self, line_ids):
        self.ensure_one()

        move_ids = line_ids.mapped("move_id.id")

        if not move_ids:
            return []

        payment_related = self.env["account.payment"].search(
            [("move_id", "in", move_ids)], order="id desc"
        )

        return payment_related

    def _get_account_move_line_related(self):
        self.ensure_one()

        account_move_line_ids = []

        reconciled_lines = self.line_ids._all_reconciled_lines()

        if not reconciled_lines:
            return account_move_line_ids

        account_move_line_ids = reconciled_lines.mapped("move_id.line_ids").ids

        return account_move_line_ids

    def _account_analytic_by_line_id(self, line_ids):
        self.ensure_one()

        account_analytic_by_line_id = {}

        for line_id in line_ids:
            if not line_id.analytic_distribution:
                account_analytic_by_line_id[line_id.id] = ""
                continue

            # Claves combinadas como "12,9" (cuentas de distintos planes en una fila).
            account_analytic_ids = list(dict.fromkeys(
                int(analytic_id)
                for key in line_id.analytic_distribution
                for analytic_id in key.split(",")
            ))
            account_analytic_ids = self.env["account.analytic.account"].browse(
                account_analytic_ids
            ).exists()

            if not account_analytic_ids:
                account_analytic_by_line_id[line_id.id] = ""
                continue

            analytic_codes = []

            for code in account_analytic_ids.mapped("code"):
                if not code:
                    continue

                analytic_codes.append(code)

            account_analytic_by_line_id[line_id.id] = ", ".join(analytic_codes)

        return account_analytic_by_line_id

    #override 
    def _get_retention_payment_move_ids(self, line_ids):
        return []

    def get_account_move_report_data(self):
        self.ensure_one()

        doc_title = ""
        doc_date = ""
        main_move_concept = self.ref
        main_move_payment_concept = ""
        payment_related_move_ids = []

        main_move = {
            "name": self.name,
        }

        line_ids_ids = self._get_account_move_line_related()
        line_ids = self.env["account.move.line"].browse(line_ids_ids)
        account_analytic_by_line_id = self._account_analytic_by_line_id(line_ids)

        payment_move_ids = self._get_payments(line_ids)
        retention_payment_move_ids = self._get_retention_payment_move_ids(line_ids)

        if payment_move_ids:
            first_payment = payment_move_ids[0]
            doc_date = first_payment.date

            main_move_payment_concept = first_payment.concept
            payment_related_move_ids = payment_move_ids.mapped("move_id.id")

            if self.amount_residual == 0:
                doc_title = first_payment.name

        # Used in the custom/l10n_ve_accountant/report/account_report.py
        data = {
            "doc_ids": line_ids_ids,
            "docs": line_ids,
            "doc_title": doc_title,
            "doc_date": doc_date,
            "main_move": self,
            "main_move_concept": main_move_concept,
            "main_move_payment_concept": main_move_payment_concept,
            "payment_related_move_ids": payment_related_move_ids,
            "retention_payment_move_ids": retention_payment_move_ids,
            "account_analytic_by_line_id": account_analytic_by_line_id,
            "group_analytic_accounting": self.env.user.has_group(
                "analytic.group_analytic_accounting"
            ),
        }

        return data

    def action_register_payment(self):
        """
        Add the foreign rate and foreign inverse rate to the context of the action_register_payment.
        """
        res = super().action_register_payment()
        res["context"]["default_foreign_rate"] = self[0].foreign_rate
        res["context"]["default_foreign_inverse_rate"] = self[0].foreign_inverse_rate
        return res

    def action_force_register_payment(self):
        """
        Only documents of the same foreign rate can be paid together. The check is here because
        both buttons go through this method: the invoice form one (action_register_payment calls
        it) and the "Pay" button of the invoice list, which calls it directly.
        """
        if len(set(self.mapped("foreign_rate"))) > 1:
            raise UserError(
                _("You can only register payments for one foreign rate at a time.")
            )
        return super().action_force_register_payment()

    
    def action_update_account_id(self):
        """
        Action to update account lines if product dont have account and category dont have account
        this method update account if change de journal_id.
        """
        for move in self:
            for line in move.line_ids:
                if line.tax_ids:
                    if (
                        not line.product_id.categ_id.property_account_income_categ_id
                        and not line.product_id.property_account_income_id
                    ):
                        line.account_id = move.journal_id.default_account_id

    def _is_subject_to_credit_limit(self):
        """Whether this move must be validated against the partner's credit limit.

        Only documents that *increase* the customer's receivable are checked.
        Excluded on purpose:

        - ``out_refund``: credit notes reduce the receivable.
        - ``entry``: payments, advances and IVA/ISLR withholding vouchers, all of
          which either reduce the receivable or do not affect it.
        - ``in_*``: vendor documents do not touch the customer's receivable.

        Blocking those made it impossible to collect from a customer that was
        already over the limit, which is the opposite of what the limit is for.

        The ``skip_credit_limit_check`` context key bypasses the check for flows
        that carry an explicit authorization (e.g. a manually unlocked sale
        order). It is opt-in and never set by default.
        """
        self.ensure_one()
        if self.env.context.get("skip_credit_limit_check"):
            return False
        return self.move_type in ("out_invoice", "out_receipt")

    def _check_draftable(self):
        """Alternate currency exchange difference entries (native or
        standalone) work like Odoo's own exchange difference entry: they can
        never be reset to draft. This guard was missing from the original
        implementation: by their nature (generated by the reconciliation, not
        typed by the user) breaking the reconciliation is what reverses them,
        not a manual draft."""
        if self.filtered('l10n_ve_exchange_foreign_diff_entry'):
            raise UserError(_('You cannot reset to draft an alternate currency exchange difference journal entry.'))
        return super()._check_draftable()

    def action_post(self):
        if not self.env.context.get("move_action_post_alert"):
            for move in self:
                if move.move_type in ("out_invoice", "out_refund"):
                    return {
                        'name': _('Alert'),
                        'type': 'ir.actions.act_window',
                        'res_model': 'move.action.post.alert.wizard',
                        'view_mode': 'form',
                        'view_id': False,
                        'target': 'new',
                        'context': {'default_move_id': move.id},
                    }

        for invoice in self.filtered(lambda move: move._is_subject_to_credit_limit()):
            if (
                invoice.company_id.account_use_credit_limit
                and invoice.partner_id.use_partner_credit_limit
            ):
                total_pay = invoice.partner_id.credit + invoice.amount_residual
                if total_pay > invoice.partner_id.credit_limit:
                    decimal_places = invoice.currency_id.decimal_places
                    raise ValidationError(
                        _(
                            "No se ha confirmado la factura. Límite de crédito excedido. La cuenta por cobrar del cliente es de %s más %s en factura da un total de %s superando el límite de ventas de %s. Por favor cancele la factura o comuníquese con el administrador para aumentar el límite de crédito del cliente.",
                            round(invoice.partner_id.credit, decimal_places),
                            round(invoice.amount_residual, decimal_places),
                            round(total_pay, decimal_places),
                            round(invoice.partner_id.credit_limit, decimal_places),
                        )
                    )
        return super().action_post()

    def _post(self, soft=True):
        """EXTENDS core. Override justificado: es el unico punto por el que pasan
        action_post, el cron `_autopost_draft_entries` y cualquier publicacion
        programatica, y es donde un asiento manual diferido (creado en borrador sin tasa o
        con fecha futura, ver `_is_rate_deferrable`) debe recibir la tasa exacta de su
        fecha. Un onchange/depends/constrains no puede hacerlo: no corren al publicar.

        Antes del super: recalcula la tasa exacta de `date` de los asientos diferibles que
        se publican hoy. Con `soft=True` los de fecha futura solo se programan (no se
        recalcula nada). No se recalcula una tasa manual ya cargada (p. ej. cuotas de
        depreciacion) ni la de un asiento que ya se publico antes y volvio a borrador
        (conserva la tasa con la que se confirmo). Lanza UserError si no existe la tasa
        exacta.

        Despues del super: red de seguridad. Un asiento que quedo publicado sin tasa (p. ej.
        porque una fecha de periodo bloqueado movio `date` dentro del core a un dia sin
        tasa, o porque es un asiento de inventario/PdV que el core vincula despues de
        crearlo) revierte la transaccion con UserError."""
        today = fields.Date.context_today(self)
        for move in self:
            if soft and move.date > today:
                continue
            if not move.foreign_currency_id or not move._is_rate_deferrable():
                continue
            if move.manually_set_rate and move._has_foreign_rate():
                continue
            if move.posted_before and move._has_foreign_rate():
                continue
            move._apply_exact_rate_on_post()
        res = super()._post(soft)
        for move in self.filtered(lambda m: m.state == "posted"):
            # Cualquier asiento (no solo los diferibles): el de inventario y el de sesion de
            # PdV se crean sin vinculo (el core escribe stock_move_ids/pos_session_ids
            # DESPUES de crearlos), asi que al crearse eran diferibles y aqui ya no lo son.
            # Se excluyen los de diferencia cambiaria, cuyas lineas no usan la tasa de
            # cabecera. Facturas, notas, recibos y pagos no se tocan: exigieron la tasa al
            # crearse.
            if (
                move.move_type == "entry"
                and move.foreign_currency_id
                and not move.l10n_ve_exchange_foreign_diff_entry
                and not move._is_exchange_journal_entry()
                and not move._has_foreign_rate()
            ):
                raise UserError(
                    _(
                        "The entry %(name)s cannot be posted without an exchange rate "
                        "for its accounting date (%(date)s). Create the rate for that "
                        "date and try again.",
                        name=move.display_name,
                        date=format_date(self.env, move.date),
                    )
                )
        return res

    def _apply_exact_rate_on_post(self):
        """Recalcula la tasa exacta de la fecha del asiento (`_get_rate_date`) y, solo si
        cambio, la escribe y fuerza el recalculo de foreign_debit/foreign_credit de sus
        lineas (como `_set_foreign`: add_to_compute, no asignacion directa).

        Se busca con la compania del asiento (`with_company`) porque desde el cron
        `_autopost_draft_entries` la compania activa es la del usuario del cron, no la del
        asiento, y las tasas se buscan en la compania activa y su raiz."""
        self.ensure_one()
        rate_values = (
            self.env["res.currency.rate"]
            .with_company(self.company_id)
            .compute_rate(
                self.foreign_currency_id.id,
                self._get_rate_date() or fields.Date.context_today(self),
                raise_if_not_found=True,
            )
        )
        precision = self.env["decimal.precision"].precision_get("Tasa")
        new_rate = rate_values.get("foreign_rate", 0)
        if not float_compare(self.foreign_rate, new_rate, precision_digits=precision):
            return
        old_rate = self.foreign_rate
        self.write(
            {
                "foreign_rate": new_rate,
                "foreign_inverse_rate": rate_values.get("foreign_inverse_rate", 0),
            }
        )
        lines = self.line_ids
        self.env.add_to_compute(lines._fields["foreign_debit"], lines)
        self.env.add_to_compute(lines._fields["foreign_credit"], lines)
        if not self.manually_set_rate:
            # con tasa manual write() ya publica la nota "The rate has been updated"
            self.message_post(
                body=_(
                    "The rate has been updated from %(last_rate)s to %(rate)s ",
                    last_rate=old_rate,
                    rate=new_rate,
                )
            )

    @api.onchange("date")
    def _onchange_date_rate_warning(self):
        """Aviso no bloqueante: un asiento manual sin tasa para su fecha se puede guardar
        en borrador y la tasa se calcula al publicar."""
        self.ensure_one()
        if (
            not self.date
            or not self.foreign_currency_id
            or not self._is_rate_deferrable()
        ):
            return None
        rate_values = (
            self.env["res.currency.rate"]
            .with_company(self.company_id)
            .compute_rate(
                self.foreign_currency_id.id, self.date, raise_if_not_found=False
            )
        )
        if rate_values:
            return None
        return {
            "warning": {
                "title": _("Rate not found"),
                "message": _(
                    "There is no rate for the date %(date)s; it will be calculated "
                    "when the entry is posted.",
                    date=format_date(self.env, self.date),
                ),
            }
        }

    @api.depends(
        "invoice_line_ids",
        "invoice_line_ids.price_subtotal",
        "foreign_inverse_rate",
        "foreign_currency_id",
        "foreign_rate",
        "invoice_date_display",
        "invoice_payment_term_id",
    )
    def _compute_needed_terms(self):
        # El core cuenta el plazo de pago desde `invoice_date` (aqui, la Fecha de
        # tasa). El vencimiento debe contarse desde la Fecha de factura
        # (`invoice_date_display`); se agrupa por esa fecha y se pasa al
        # `account.payment.term._compute_terms` por contexto.
        by_date = defaultdict(lambda: self.browse())
        for invoice in self:
            ref = invoice.invoice_date_display if invoice.is_invoice(include_receipts=True) else False
            by_date[ref] |= invoice
        for ref, invoices in by_date.items():
            if ref:
                invoices = invoices.with_context(l10n_ve_term_date_ref=ref)
            super(AccountMove, invoices)._compute_needed_terms()
        for invoice in self:
            if not invoice.needed_terms:
                continue
            if not invoice.is_invoice(include_receipts=True) or not invoice.invoice_line_ids:
                continue
            if not invoice.foreign_currency_id:
                continue
            rate_date = invoice._get_invoice_currency_rate_date() or fields.Date.context_today(invoice)
            invoice.needed_terms = [
                (key, dict(values, foreign_balance=invoice.company_id.currency_id._convert(
                    values.get('balance', 0), invoice.foreign_currency_id,
                    invoice.company_id, rate_date,
                )))
                for key, values in invoice.needed_terms
            ]

    @api.constrains("invoice_line_ids")
    def _check_product_id(self):
        for moves in self:
            if moves.move_type == "entry":
                continue
            for line in moves.invoice_line_ids:
                if (
                    len(line.product_id) != 1
                    and line.display_type == "product"
                ):
                    raise ValidationError(_("All added lines must indicate the product."))
    # TODO: Functions duplicated from Odoo business logic for foreign currency handling.
    # FOREIGN FUNCTIONS
    def _get_rounded_foreign_base_and_tax_lines(self, round_from_tax_lines=True):
        """ Small helper to extract the base and tax lines for the taxes computation from the current move.
        This is a duplicate of Odoo's logic for handling foreign currency.

        The move could be stored or not and could have some features generating extra journal items acting as
        base lines for the taxes computation (e.g. epd, rounding lines).

        :param round_from_tax_lines:    Indicate if the manual tax amounts of tax journal items should be kept or not.
                                        It only works when the move is stored.
        :return:                        A tuple <base_lines, tax_lines> for the taxes computation.
        """
        self.ensure_one()
        AccountTax = self.env['account.tax']
        is_invoice = self.is_invoice(include_receipts=True)

        if self.id or not is_invoice:
            base_amls = self.line_ids.filtered(lambda line: line.display_type == 'product')
        else:
            base_amls = self.invoice_line_ids.filtered(lambda line: line.display_type == 'product')
        # Product type lines
        base_lines = [self._prepare_product_foreign_base_line_for_taxes_computation(line) for line in base_amls]
        tax_lines = []
        if self.id:
            # The move is stored so we can add the early payment discount lines directly to reduce the
            # tax amount without touching the untaxed amount.
            epd_amls = self.line_ids.filtered(lambda line: line.display_type == 'epd')

            # Discount type lines
            base_lines += [self._prepare_epd_foreign_base_line_for_taxes_computation(line) for line in epd_amls]
            cash_rounding_amls = self.line_ids \
                .filtered(lambda line: line.display_type == 'rounding' and not line.tax_repartition_line_id)
            # Rounding lines
            base_lines += [self._prepare_cash_rounding_foreign_base_line_for_taxes_computation(line) for line in cash_rounding_amls]
            AccountTax._add_tax_details_in_base_lines(base_lines, self.company_id)
            tax_amls = self.line_ids.filtered('tax_repartition_line_id')
            tax_lines = [self._prepare_tax_line_for_taxes_computation(tax_line) for tax_line in tax_amls]
            AccountTax._round_base_lines_tax_details(base_lines, self.company_id, tax_lines=tax_lines if round_from_tax_lines else [])
        else:
            # The move is not stored yet so the only thing we have is the invoice lines.
            base_lines += self._prepare_epd_base_lines_for_taxes_computation_from_base_lines(base_amls)
            AccountTax._add_tax_details_in_base_lines(base_lines, self.company_id)
            AccountTax._round_base_lines_tax_details(base_lines, self.company_id)
        return base_lines, tax_lines

    def _prepare_product_foreign_base_line_for_taxes_computation(self, product_line):
        """ Convert an account.move.line having display_type='product' into a base line for the taxes computation.
        This is a duplicate of Odoo's logic for handling foreign currency.

        :param product_line: An account.move.line.
        :return: A base line returned by '_prepare_base_line_for_taxes_computation'.
        """
        self.ensure_one()
        is_invoice = self.is_invoice(include_receipts=True)
        sign = self.direction_sign if is_invoice else 1
        if is_invoice:
            # `foreign_rate` es solo informativa (TA-74966): esta redondeada a
            # la precision "Tasa" (6 decimales), mientras que `foreign_price`
            # sale de `_convert()` con la precision completa de la tabla de
            # tasas. Usarla aca desalinea el `rate` que ve el motor de
            # impuestos del monto que realmente se esta reportando. Se
            # deriva del propio par ya convertido de la linea -- igual que
            # la rama no-factura -- para que ambos sean consistentes por
            # construccion.
            rate = (
                abs(product_line.foreign_price) / abs(product_line.price_unit)
                if product_line.price_unit
                else self.foreign_rate
            )
        else:
            rate = (abs(product_line.amount_currency) / abs(product_line.balance)) if product_line.balance else 0.0

        return self.env['account.tax']._prepare_base_line_for_taxes_computation(
            product_line,
            price_unit=product_line.foreign_price,
            quantity=product_line.quantity if is_invoice else 1.0,
            discount=product_line.discount if is_invoice else 0.0,
            currency_id=product_line.foreign_currency_id,
            rate=rate,
            sign=sign,
            special_mode=False if is_invoice else 'total_excluded',
            l10n_ve_fixed_tax_rate=product_line._get_foreign_fixed_tax_rate(),
        )

    def _prepare_epd_foreign_base_line_for_taxes_computation(self, epd_line):
        """ Convert an account.move.line having display_type='epd' into a base line for the taxes computation.
        This is a duplicate of Odoo's logic for handling foreign currency.

        :param epd_line: An account.move.line.
        :return: A base line returned by '_prepare_base_line_for_taxes_computation'.
        """
        self.ensure_one()
        sign = self.direction_sign
        rate_date = self.invoice_date if self.is_invoice(include_receipts=True) else self.date
        converted = epd_line.currency_id._convert(
            epd_line.amount_currency,
            self.company_id.foreign_currency_id,
            self.company_id,
            rate_date or fields.Date.context_today(self),
        )
        # Igual que en _prepare_product_foreign_base_line_for_taxes_computation:
        # derivado de la propia conversion, no de self.foreign_rate (informativo).
        rate = (abs(converted) / abs(epd_line.amount_currency)) if epd_line.amount_currency else self.foreign_rate
        price_unit = sign * converted

        return self.env['account.tax']._prepare_base_line_for_taxes_computation(
            epd_line,
            price_unit=price_unit,
            quantity=1.0,
            sign=sign,
            special_mode='total_excluded',
            special_type='early_payment',
            currency_id=epd_line.foreign_currency_id,
            is_refund=self.move_type in ('out_refund', 'in_refund'),
            rate=rate,
        )

    def _prepare_cash_rounding_foreign_base_line_for_taxes_computation(self, cash_rounding_line):
        """ Convert an account.move.line having display_type='rounding' into a base line for the taxes computation.
        This is a duplicate of Odoo's logic for handling foreign currency.

        :param cash_rounding_line: An account.move.line.
        :return: A base line returned by '_prepare_base_line_for_taxes_computation'.
        """
        self.ensure_one()
        sign = self.direction_sign
        rate_date = self.invoice_date if self.is_invoice(include_receipts=True) else self.date
        converted = cash_rounding_line.currency_id._convert(
            cash_rounding_line.amount_currency,
            self.company_id.foreign_currency_id,
            self.company_id,
            rate_date or fields.Date.context_today(self),
        )
        # Igual que en _prepare_product_foreign_base_line_for_taxes_computation:
        # derivado de la propia conversion, no de self.foreign_rate (informativo).
        rate = (
            (abs(converted) / abs(cash_rounding_line.amount_currency))
            if cash_rounding_line.amount_currency
            else self.foreign_rate
        )
        price_unit = sign * converted

        return self.env['account.tax']._prepare_base_line_for_taxes_computation(
            cash_rounding_line,
            price_unit=price_unit,
            quantity=1.0,
            sign=sign,
            special_mode='total_excluded',
            special_type='cash_rounding',
            currency_id=cash_rounding_line.foreign_currency_id,
            is_refund=self.move_type in ('out_refund', 'in_refund'),
            rate=rate,
        )
# Unbalanced Lines Synchronization
    @api.model
    def _get_base_line_sync_extra_fields(self):
        """Invoice line fields whose change forces `_sync_tax_lines` to
        resynchronize the journal items. Extend it from other modules that
        alter the line amounts through a field of their own."""
        return ['price_unit', 'quantity', 'discount']

    def _l10n_ve_get_fixed_tax_amounts(self, repartition, group_tax):
        """Company and document currency amounts of the tax line of a fixed tax.

        A fixed tax is already in company currency: on foreign currency invoices
        its tax line takes that amount from the quantities, instead of going to
        the document currency and back and losing cents (#17379).

        :return: (balance, amount_currency), or None when it does not apply.
        """
        self.ensure_one()
        company_currency = self.company_id.currency_id
        rate = self.invoice_currency_rate
        tax = repartition.tax_id if repartition else False
        if (
            not tax
            or tax.amount_type != "fixed"
            or self.company_id.account_fiscal_country_id.code != "VE"
            or not self.is_invoice(include_receipts=True)
            or self.currency_id == company_currency
            or not rate
        ):
            return None
        total = 0.0
        for line in self.line_ids.filtered(lambda line: line.display_type == "product"):
            if tax not in line.tax_ids and (not group_tax or group_tax not in line.tax_ids):
                continue
            sign = -1 if line.price_unit < 0.0 else 1
            total += sign * line.quantity * tax.amount
        balance = company_currency.round(total * self.direction_sign * repartition.factor_percent / 100.0)
        return balance, self.currency_id.round(balance * rate)

    def _l10n_ve_keep_fixed_tax_amounts(self, tax_results, round_mode):
        """Set the amounts of the tax lines of the fixed taxes being synchronized.

        When the existing tax lines are kept ('reapply_tax_lines'), an amount
        typed by hand in the document currency is respected.
        """
        self.ensure_one()
        pending = [
            (values, values.get("tax_repartition_line_id"), values.get("group_tax_id"))
            for values in tax_results["tax_lines_to_add"]
        ] + [
            (to_update, line.get("tax_repartition_line_id"), line.get("group_tax_id"))
            for line, _key, to_update in tax_results["tax_lines_to_update"]
        ]
        for to_update, repartition, group_tax in pending:
            if isinstance(repartition, int):
                repartition = self.env["account.tax.repartition.line"].browse(repartition)
            if isinstance(group_tax, int):
                group_tax = self.env["account.tax"].browse(group_tax)
            amounts = self._l10n_ve_get_fixed_tax_amounts(repartition, group_tax)
            if not amounts:
                continue
            balance, amount_currency = amounts
            if round_mode == "reapply_tax_lines" and self.currency_id.compare_amounts(
                to_update.get("amount_currency", 0.0), amount_currency
            ):
                continue
            to_update["balance"] = balance
            to_update["amount_currency"] = amount_currency

    @contextmanager
    def _sync_tax_lines(self, container):
        AccountTax = self.env['account.tax']
        fake_base_line = AccountTax._prepare_base_line_for_taxes_computation(None)

        def get_base_lines(move):
            return move.line_ids.filtered(lambda line: line.display_type in ('product', 'epd', 'rounding', 'cogs'))

        def get_tax_lines(move):
            return move.line_ids.filtered('tax_repartition_line_id')

        def get_value(record, field):
            return record._fields[field].convert_to_write(record[field], record)

        def get_tax_line_tracked_fields(line):
            return ('amount_currency', 'balance', 'analytic_distribution')

        def get_base_line_tracked_fields(line):
            grouping_key = AccountTax._prepare_base_line_grouping_key(fake_base_line)
            if line.move_id.is_invoice(include_receipts=True):
                extra_fields = self._get_base_line_sync_extra_fields()
                # discount_fixed (l10n_ve_invoice, opcional -- este modulo no
                # depende de ese) tambien cambia la base de la linea y debe
                # disparar el re-balanceo igual que discount (%); sin esto,
                # escribirlo solo no refresca balance/amount_currency y
                # quedan desincronizados de price_subtotal.
                if 'discount_fixed' in line._fields:
                    extra_fields.append('discount_fixed')
            else:
                extra_fields = ['amount_currency']
            return list(grouping_key.keys()) + extra_fields

        def field_has_changed(values, record, field):
            return get_value(record, field) != values.get(record, {}).get(field)

        def get_changed_lines(values, records, fields=None):
            return (
                record
                for record in records
                if record not in values
                or any(field_has_changed(values, record, field) for field in values[record] if not fields or field in fields)
            )

        def any_field_has_changed(values, records, fields=None):
            return any(record for record in get_changed_lines(values, records, fields))

        def is_write_needed(line, values):
            return any(
                self.env['account.move.line']._fields[fname].convert_to_write(line[fname], self) != values[fname]
                for fname in values
            )

        # ── Helpers ──────────────────────────────────────────────────
        def _snapshot(moves, line_fn, fields_fn):
            return {
                move: {
                    line: {field: get_value(line, field) for field in fields_fn(line)}
                    for line in line_fn(move)
                }
                for move in moves
            }

        def _round_mode(move, vals_before, base_before, tax_before, base_lines, tax_lines):
            if move.is_invoice(include_receipts=True) and (
                field_has_changed(vals_before, move, 'currency_id')
                or field_has_changed(vals_before, move, 'move_type')
            ):
                return False
            changed = list(get_changed_lines(base_before, base_lines))
            if changed:
                rftl = (
                    all(not line.tax_ids and not base_before.get(line, {}).get('tax_ids') for line in changed)
                    or (list(tax_before) != list(tax_lines)
                        or any(self.env.is_protected(line._fields[fname], line)
                               for line in tax_lines for fname in tax_before[line]))
                )
                if rftl and any(line[field] for line in changed for field in ('amount_currency', 'balance')):
                    return None
                return rftl
            if any(get_changed_lines(base_before, base_lines, fields=['tax_ids'])):
                return any_field_has_changed(tax_before, tax_lines)
            if any(line not in base_lines for line, values in base_before.items() if values['tax_ids']):
                return any_field_has_changed(tax_before, tax_lines)
            if any_field_has_changed(tax_before, tax_lines):
                return 'reapply_tax_lines'
            # Nada del calculo en moneda de la compañía cambió -- pero si la
            # fecha que representa la tasa sí cambió (invoice_date en
            # facturas/notas, date en asientos -- ver
            # `account_move_line._get_foreign_rate_date()`), igual hay que
            # resincronizar para refrescar `foreign_balance` de las líneas de
            # impuesto con la tasa nueva. round_from_tax_lines=True: los
            # montos en moneda de la compañía no se tocan, solo se refresca
            # la porción foránea (_write_line ya sabe escribir nada más que
            # foreign_balance cuando no hace falta más).
            if (
                field_has_changed(vals_before, move, 'invoice_date')
                or field_has_changed(vals_before, move, 'date')
            ):
                return True
            return None

        def _find_foreign_update(record_id, foreign_section):
            for item in foreign_section:
                if item[0]['record'].id == record_id:
                    return item[-1].get('amount_currency', 0)
            return None

        def _find_foreign_add(rep_line_id, account_id, foreign_section):
            for item in foreign_section:
                if item.get('tax_repartition_line_id') == rep_line_id and item.get('account_id') == account_id:
                    return item.get('amount_currency', 0)
            return None

        def _foreign_fallback(balance): 
            rate_date = move.invoice_date if move.is_invoice(include_receipts=True) else move.date
            return move.company_id.currency_id._convert(
                balance, move.foreign_currency_id, move.company_id,
                rate_date or fields.Date.context_today(move),
            )

        def _write_line(line, to_update):
            if is_write_needed(line, to_update):
                line.write(to_update)
            else:
                fb = to_update.get('foreign_balance')
                if fb is not None and getattr(line, 'foreign_balance', None) != fb:
                    line.write({'foreign_balance': fb})
        # ── End helpers ──────────────────────────────────────────────

        moves_values_before = {
            move: {
                field: get_value(move, field)
                for field in ('currency_id', 'partner_id', 'move_type', 'invoice_date', 'date')
            }
            for move in container['records']
            if move.state == 'draft'
        }
        base_lines_values_before = _snapshot(container['records'], get_base_lines, get_base_line_tracked_fields)
        tax_lines_values_before = _snapshot(container['records'], get_tax_lines, get_tax_line_tracked_fields)
        yield

        to_delete = []
        to_create = []
        touched_move_ids = set()
        for move in container['records']:
            if move.state != 'draft':
                continue

            tax_lines = get_tax_lines(move)
            base_lines = get_base_lines(move)
            move_tax_before = tax_lines_values_before.get(move, {})
            move_base_before = base_lines_values_before.get(move, {})

            round_mode = _round_mode(move, moves_values_before, move_base_before, move_tax_before, base_lines, tax_lines)
            if round_mode is None:
                continue

            blv, tlv = move._get_rounded_base_and_tax_lines(round_from_tax_lines=round_mode)
            flv, ftlv = move._get_rounded_foreign_base_and_tax_lines(
                round_from_tax_lines=round_mode == 'reapply_tax_lines'
            )
            AccountTax._add_accounting_data_in_base_lines_tax_details(blv, move.company_id, include_caba_tags=move.always_tax_exigible)
            AccountTax._add_accounting_data_in_base_lines_tax_details(flv, move.company_id, include_caba_tags=move.always_tax_exigible)
            tax_results = AccountTax._prepare_tax_lines(blv, move.company_id, tax_lines=tlv)
            foreign_tax_results = AccountTax._prepare_tax_lines(flv, move.company_id, tax_lines=ftlv)

            # ── Fix multi-currency rounding ──────────────────────────
            if (
                round_mode != 'reapply_tax_lines'
                and move.is_invoice(include_receipts=True)
                and (
                    move.currency_id != move.company_id.currency_id
                    or any(l._price_included_split() for l in move.line_ids)
                )
            ):
                rate = move.invoice_currency_rate
                if rate:
                    cc = move.company_id.currency_id

                    # Base lines: unchanged. amount_currency is fresh this
                    # cycle, so dividing by rate here is safe.
                    for (_base_line, to_update) in tax_results['base_lines_to_update']:
                        to_update['balance'] = cc.round(to_update['amount_currency'] / rate)

                    # record.id -> balance just computed above, not
                    # `record.balance` (stale this cycle if price/qty
                    # changed, which caused "entry not balanced").
                    fresh_balance_by_line_id = {
                        base_line['record'].id: to_update['balance']
                        for base_line, to_update in tax_results['base_lines_to_update']
                    }

                    # Precompute once: for each tax (or group tax) picked on
                    # ANY base line, the list of (record_id, balance_vef,
                    # amount_currency_doc) of the lines that picked it.
                    # `record.tax_ids` holds whatever the user selected --
                    # the group itself for a percent tax that is a child of
                    # a `group` tax, not the child -- so a line lands under
                    # its OWN `tax_ids` entries, which may be the child or
                    # the parent group depending on how it was set up.
                    # Avoids re-scanning all base lines for every tax
                    # repartition line below (O(n) once instead of O(n) per
                    # tax, i.e. O(n*taxes) -> O(n) for the indexing pass).
                    lines_by_tax_id = {}
                    for base_line, to_update in tax_results['base_lines_to_update']:
                        record = base_line['record']
                        entry = (
                            record.id,
                            fresh_balance_by_line_id.get(record.id, 0.0),
                            to_update.get('amount_currency', 0.0),
                        )
                        for t in record.tax_ids:
                            lines_by_tax_id.setdefault(t.id, []).append(entry)

                    def _matching_lines(tax, group_tax):
                        lines = list(lines_by_tax_id.get(tax.id, ()))
                        if group_tax:
                            lines += lines_by_tax_id.get(group_tax.id, ())
                        return lines

                    # `include_base_amount`: a tax marked this way folds its
                    # OWN computed amount into the base of the NEXT taxes on
                    # the SAME product line. Tracked here (fed only by our
                    # own freshly-computed per-line amounts below, never by
                    # Odoo's core `tax_details` -- that structure is
                    # computed with the core's own internal `rate`, which
                    # can be stale the same way `record.balance` is stale
                    # this cycle; reading from it regressed test_30 during
                    # development, see git history). Repartition lines are
                    # processed in ascending `tax.sequence` order below so a
                    # chaining tax is always folded in before its dependents
                    # are computed.
                    extra_base_by_line_id = {}

                    def _effective_entries(tax, group_tax):
                        result = []
                        for record_id, balance, doc_amount in _matching_lines(tax, group_tax):
                            extra = extra_base_by_line_id.get(record_id, (0.0, 0.0))
                            result.append((record_id, balance + extra[0], doc_amount + extra[1]))
                        return result

                    def _accumulate_extra_base(tax, entries_with_line_amounts):
                        if not tax.include_base_amount:
                            return
                        for record_id, line_vef, line_doc in entries_with_line_amounts:
                            prev_vef, prev_doc = extra_base_by_line_id.get(record_id, (0.0, 0.0))
                            extra_base_by_line_id[record_id] = (prev_vef + line_vef, prev_doc + line_doc)

                    RepLine = self.env['account.tax.repartition.line']
                    Tax = self.env['account.tax']

                    def _get_recordset(model, value):
                        # Values come as an id (tax_lines_to_add) or a
                        # recordset (tax_lines_to_update).
                        if isinstance(value, models.BaseModel):
                            return value
                        return model.browse(value) if value else model

                    def _price_included_tax(record_id, tax, factor):
                        if not tax._l10n_ve_is_simple_price_included():
                            return None
                        line = self.env['account.move.line'].browse(record_id)
                        split = line._price_included_split()
                        if split is None:
                            return None
                        base_doc, base_vef, included_doc, included_vef = split
                        share = tax.amount * factor / sum(line.tax_ids.mapped('amount'))
                        return (
                            cc.round((included_vef - base_vef) * share),
                            move.currency_id.round((included_doc - base_doc) * share),
                        )

                    def _per_line_tax_sums(tax, group_tax, factor):
                        # Fiscal-machine method: round the tax of EACH
                        # product line individually (VEF and document
                        # currency) and THEN sum the rounded amounts --
                        # instead of summing the raw bases first and
                        # rounding once (what Odoo's grouped tax line does
                        # by default, regardless of
                        # `tax_calculation_rounding_method`). Matches how
                        # `_prepare_product_foreign_base_line_for_taxes_computation`
                        # already computes the 'foreign'/alterno side.
                        #
                        # Both sums stay SIGNED (no `abs()`): a base line's
                        # own `amount_currency` (fresh this cycle, same
                        # source as `fresh_balance_by_line_id` for VEF) can
                        # be negative relative to its siblings (a global
                        # discount line, a partial refund inside the same
                        # tax). Summing signed values lets them net out
                        # correctly instead of stacking as if all positive.
                        vef_total = 0.0
                        doc_total = 0.0
                        per_line_amounts = []
                        for record_id, eff_balance, eff_doc in _effective_entries(tax, group_tax):
                            line_vef = cc.round(eff_balance * (tax.amount / 100.0) * factor)
                            line_doc = move.currency_id.round(eff_doc * (tax.amount / 100.0) * factor)
                            included_tax = _price_included_tax(record_id, tax, factor)
                            if included_tax is not None:
                                line_vef, line_doc = included_tax
                            vef_total += line_vef
                            doc_total += line_doc
                            per_line_amounts.append((record_id, line_vef, line_doc))
                        _accumulate_extra_base(tax, per_line_amounts)
                        return vef_total, doc_total

                    def _grouped_tax_sums(tax, group_tax, factor):
                        # `round_globally`: sum the (chained) bases first
                        # and round once, same shape as before -- but the
                        # base per line now includes any `include_base_amount`
                        # carried over from an earlier tax. The resulting
                        # total is distributed back to each line
                        # proportionally to its own effective base, to keep
                        # folding it forward into further chained taxes.
                        entries = _effective_entries(tax, group_tax)
                        base_vef = sum(balance for _rid, balance, _doc in entries)
                        new_balance = cc.round(base_vef * (tax.amount / 100.0) * factor)
                        new_amount_currency = move.currency_id.round(new_balance * rate)
                        if tax.include_base_amount and not cc.is_zero(base_vef):
                            per_line_amounts = [
                                (
                                    record_id,
                                    new_balance * (balance / base_vef),
                                    new_amount_currency * (doc_amount / base_vef) if not cc.is_zero(base_vef) else 0.0,
                                )
                                for record_id, balance, doc_amount in entries
                            ]
                            _accumulate_extra_base(tax, per_line_amounts)
                        return new_balance, new_amount_currency

                    def _apply_vef_first(to_update, rep_line_value, group_tax_value):
                        rep_line = _get_recordset(RepLine, rep_line_value)
                        tax = rep_line.tax_id if rep_line else False
                        if not tax or tax.amount_type != 'percent':
                            # Fixed/group/formula: keep original behavior.
                            to_update['balance'] = cc.round(to_update['amount_currency'] / rate)
                            return
                        group_tax = _get_recordset(Tax, group_tax_value)
                        factor = rep_line.factor_percent / 100.0
                        if (
                            move.company_id.tax_calculation_rounding_method == 'round_per_line'
                            or (tax.price_include and not tax.include_base_amount)
                        ):
                            new_balance, new_amount_currency = _per_line_tax_sums(tax, group_tax, factor)
                        else:
                            new_balance, new_amount_currency = _grouped_tax_sums(tax, group_tax, factor)
                        to_update['balance'] = new_balance
                        to_update['amount_currency'] = new_amount_currency

                    # Combined and sorted by tax sequence: `include_base_amount`
                    # must be folded into a dependent tax's base BEFORE that
                    # dependent tax is computed, regardless of the order
                    # `tax_lines_to_add`/`tax_lines_to_update` happen to
                    # list them in.
                    pending = [
                        (vals, vals.get('tax_repartition_line_id'), vals.get('group_tax_id'))
                        for vals in tax_results['tax_lines_to_add']
                    ] + [
                        (to_update, _line.get('tax_repartition_line_id'), _line.get('group_tax_id'))
                        for (_line, _key, to_update) in tax_results['tax_lines_to_update']
                    ]

                    def _sequence_key(item):
                        _to_update, rep_line_value, _group_tax_value = item
                        rep_line = _get_recordset(RepLine, rep_line_value)
                        tax = rep_line.tax_id if rep_line else False
                        return tax.sequence if tax else 0

                    for to_update, rep_line_value, group_tax_value in sorted(pending, key=_sequence_key):
                        _apply_vef_first(to_update, rep_line_value, group_tax_value)

            move._l10n_ve_keep_fixed_tax_amounts(tax_results, round_mode)

            # ── Base lines ───────────────────────────────────────────
            for base_line, to_update in tax_results['base_lines_to_update']:
                line = base_line['record']
                fb = _find_foreign_update(line.id, foreign_tax_results.get('base_lines_to_update', []))
                if fb is None:
                    fb = _foreign_fallback(to_update.get('balance', 0))
                to_update['foreign_balance'] = fb
                _write_line(line, to_update)

            # ── Delete stale tax lines ───────────────────────────────
            for tax_line_vals in tax_results['tax_lines_to_delete']:
                to_delete.append(tax_line_vals['record'].id)
                touched_move_ids.add(move.id)

            # ── New tax lines ────────────────────────────────────────
            for tax_line_vals in tax_results['tax_lines_to_add']:
                fb = _find_foreign_add(
                    tax_line_vals.get('tax_repartition_line_id'),
                    tax_line_vals.get('account_id'),
                    foreign_tax_results.get('tax_lines_to_add', []),
                )
                if fb is None:
                    fb = _foreign_fallback(tax_line_vals.get('balance', 0))
                to_create.append({
                    **tax_line_vals, 'display_type': 'tax', 'move_id': move.id,
                    'foreign_balance': fb,
                })
                touched_move_ids.add(move.id)

            # ── Existing tax lines ───────────────────────────────────
            for tax_line_vals, grouping_key, to_update in tax_results['tax_lines_to_update']:
                line = tax_line_vals['record']
                fb = _find_foreign_update(line.id, foreign_tax_results.get('tax_lines_to_update', []))
                if fb is None:
                    fb = _find_foreign_add(
                        tax_line_vals.get('tax_repartition_line_id').id if tax_line_vals.get('tax_repartition_line_id') else 0,
                        tax_line_vals.get('account_id').id if tax_line_vals.get('account_id') else 0,
                        foreign_tax_results.get('tax_lines_to_add', []),
                    )
                if fb is None:
                    fb = _foreign_fallback(to_update.get('balance', 0))
                to_update['foreign_balance'] = fb
                _write_line(line, to_update)

        if to_delete:
            self.env['account.move.line'].browse(to_delete).with_context(dynamic_unlink=True).unlink()
        if to_create:
            self.env['account.move.line'].create(to_create)

        # El unlink de arriba puede disparar un _check_balanced/
        # _sync_dynamic_lines anidado prematuro (IVA ya borrada, nueva aun
        # sin crear) que deja _real_portion_distributed marcado como
        # "hecho" y bloquea la corrección posterior. Se limpia aquí mismo,
        # con las líneas ya completas.
        for move_id in touched_move_ids:
            self.env.cr.cache.pop(('_real_portion_distributed', move_id), None)

    # ── Sync dynamic lines: distribute foreign in PT ─────────────────────
    @contextmanager
    def _sync_dynamic_lines(self, container):
        """The moves are marked as in progress from the start, not only once
        the core sync is done: while it runs, a write on the move itself
        (e.g. the core assigning `tax_country_id` while it creates the
        payment term line) opens a nested sync on an entry that is still
        incomplete. Distributing there takes the whole entry as a rounding
        residual and puts it on the product lines. The outer sync does it
        when the entry is complete. Moves created inside the sync have no id
        on entry: they are not marked and are distributed at the end."""
        in_progress = self.env.cr.cache.setdefault('_dynamic_lines_in_progress', set())
        owned_ids = set(container['records'].ids) - in_progress
        in_progress.update(owned_ids)
        try:
            with super()._sync_dynamic_lines(container):
                yield
            pending = container['records'].filtered(
                lambda m: m.id in owned_ids or m.id not in in_progress
            )
            if not pending:
                return
            owned_ids.update(pending.ids)
            in_progress.update(pending.ids)
            self._distribute_final_real_portion(pending)
            self._distribute_foreign_pt_residual(pending)
        finally:
            in_progress.difference_update(owned_ids)

    def _distribute_foreign_pt_residual(self, moves):
        """Distributes foreign_debit/foreign_credit across payment term
        lines proportionally to the native balance, so total
        foreign_debit = total foreign_credit for the entry."""
        for move in moves:
            if move.state != 'draft':
                continue
            if not move.is_invoice(include_receipts=True):
                continue
            lines = move.line_ids
            pt_lines = lines.filtered(
                lambda l: l.display_type == "payment_term"
            )
            if not pt_lines:
                continue
            other = lines.filtered(
                lambda l: l.display_type not in ("payment_term", "cogs")
            )
            fc = move.company_id.foreign_currency_id
            if not fc:
                continue

            # For third currency use aggregate (total conversion),
            # for base/alternate currency use line-by-line sum
            if move.currency_id not in (move.company_id.currency_id, fc):
                aggregate = move.currency_id._convert(
                    abs(move.amount_total),
                    fc,
                    move.company_id,
                    move.invoice_date or fields.Date.context_today(move),
                )
                total_debit = aggregate
                total_credit = aggregate
            else:
                gross_debit = sum(other.mapped("foreign_debit"))
                gross_credit = sum(other.mapped("foreign_credit"))
                # Neto, no bruto. Los pares autobalanceados —las líneas COGS
                # que stock_account agrega dentro de _post(), con el asiento
                # todavía en draft— aportan el mismo importe como débito y
                # como crédito. Sumar un solo lado los cuenta una vez y
                # descuadra el asiento exactamente por ese importe.
                # Sin líneas de ese tipo, gross_debit es 0 y el neto coincide
                # con el bruto: mismo comportamiento que antes.
                total_debit = gross_debit - gross_credit
                total_credit = gross_credit - gross_debit

                # Un asiento con importes alternos ya invertidos de origen
                # puede dar neto negativo: en pos2, INV/2026/0137 tiene una
                # línea de impuesto al débito con el importe alterno en el
                # haber, y arrastra 71,28 de descuadre antes de llegar aquí.
                # Ahí el neto no significa nada, y escribir un importe
                # negativo sería peor que el valor equivocado de antes, así
                # que se vuelve al bruto. Estos documentos necesitan data-fix,
                # no una fórmula distinta.
                if total_debit < 0:
                    total_debit = gross_debit
                if total_credit < 0:
                    total_credit = gross_credit

            sorted_pt = pt_lines.sorted("id")
            n = len(sorted_pt)
            total_balance = sum(abs(l.balance) for l in sorted_pt)

            for i, pt in enumerate(sorted_pt):
                is_credit_side = pt.credit > 0
                foreign_total = total_debit if is_credit_side else total_credit

                if n == 1:
                    my_foreign = foreign_total
                elif i < n - 1:
                    ratio = abs(pt.balance) / total_balance if total_balance else 0.0
                    my_foreign = fc.round(ratio * foreign_total)
                else:
                    assigned = sum(
                        fc.round(abs(l.balance) / total_balance * foreign_total)
                        if total_balance else 0.0
                        for l in list(sorted_pt)[:-1]
                    )
                    my_foreign = foreign_total - assigned

                new_fd = my_foreign if not is_credit_side else 0.0
                new_fc = my_foreign if is_credit_side else 0.0
                if not fc.is_zero(pt.foreign_debit - new_fd) or not fc.is_zero(pt.foreign_credit - new_fc):
                    pt.write({
                        'foreign_debit': new_fd,
                        'foreign_credit': new_fc,
                        'foreign_balance': new_fd - new_fc,
                        'not_foreign_recalculate': True,
                    })

            # Adjust a non-PT line to absorb the rounding
            # difference between the aggregate and the line-by-line sum,
            # keeping the entry balanced to the correct value.
            if move.currency_id not in (move.company_id.currency_id, fc):
                side_total = sum(other.mapped("foreign_credit")) if move.is_inbound() else sum(other.mapped("foreign_debit"))
                diff = aggregate - side_total
                if not fc.is_zero(diff):
                    target_key = "foreign_credit" if move.is_inbound() else "foreign_debit"
                    target = other.filtered(lambda l: l[target_key] > 0).sorted(key=lambda l: -l[target_key])[:1]
                    if target:
                        target.write({
                            target_key: target[0][target_key] + diff,
                            'not_foreign_recalculate': True,
                        })

    # ── Real Portion ────────────────────────────────────────────

    def _distribute_final_real_portion(self, moves):
        distributes_keys = []
        try:
            for move in moves:
                if move.state != 'draft':
                    continue
                if move.currency_id == move.company_currency_id:
                    continue
                if self.env.context.get('skip_real_portion_distribution'):
                    # Reversal copies balances that were already distributed
                    # on the original entry; redistributing over the
                    # half-built credit note corrupts the term lines.
                    continue
                key = ('_real_portion_distributed', move.id)
                if self.env.cr.cache.get(key):
                    continue
                if move.is_invoice(include_receipts=True) and not any(
                    line.display_type == 'payment_term' for line in move.line_ids
                ):
                    # Nested sync on an invoice still being built (e.g. the
                    # discount allocation lines are created before the
                    # payment term line): the whole missing payment term
                    # would be taken as a residual. Leave it unmarked so the
                    # sync that completes the entry distributes it.
                    continue
                self.env.cr.cache[key] = True
                distributes_keys.append(key)
                cc = move.company_currency_id
                if move.is_invoice(include_receipts=True):
                    self._distribute_invoice_real_portion(move, cc)
                else:
                    self._distribute_entry_real_portion(move, cc)
        except Exception:
            for key in distributes_keys:
                self.env.cr.cache.pop(key,None)
            raise

    def _distribute_invoice_real_portion(self, move, cc):
        rate = move.invoice_currency_rate
        if not rate:
            return

        tax_lines = move.line_ids.filtered('tax_repartition_line_id')
        for tax_line in tax_lines:
            rep_line = tax_line.tax_repartition_line_id
            tax = rep_line.tax_id if rep_line else False
            if tax and tax.amount_type == 'percent':
                # `_sync_tax_lines` already set this balance natively in
                # VEF. Recomputing via amount_currency/rate here would
                # amplify document-currency rounding into a larger VEF
                # error (confirmed by test_23/test_24). Keep it as is.
                continue
            correct_balance = cc.round(tax_line.amount_currency / rate)
            fixed_amounts = move._l10n_ve_get_fixed_tax_amounts(
                tax_line.tax_repartition_line_id, tax_line.group_tax_id
            )
            # Unless its amount was typed by hand.
            if fixed_amounts and not move.currency_id.compare_amounts(tax_line.amount_currency, fixed_amounts[1]):
                correct_balance = fixed_amounts[0]
            if not cc.is_zero(correct_balance - tax_line.balance):
                tax_line.balance = correct_balance

        non_pt = move.line_ids.filtered(
            lambda l: l.display_type not in (
                'payment_term', 'cogs', 'line_section', 'line_subsection', 'line_note',
            )
        )
        if not non_pt:
            return

        actual_non_pt = sum(non_pt.mapped('balance'))
        if cc.is_zero(actual_non_pt):
            return

        pt_lines = move.line_ids.filtered(
            lambda l: l.display_type == 'payment_term'
        )
        if pt_lines:
            target_pt = -actual_non_pt
            current_pt = sum(pt_lines.mapped('balance'))
            remaining = cc.round(target_pt - current_pt)
            if cc.is_zero(remaining):
                return
            self._distribute_to_lines(pt_lines, remaining, cc)
            move.real_portion_amount = cc.round(
                (move.real_portion_amount or 0.0) + remaining
            )
            move.real_portion_count += 1
        else:
            remaining = -actual_non_pt
            if cc.is_zero(remaining):
                return
            target_lines = move.line_ids.filtered(
                lambda l: not l.tax_repartition_line_id
                and l.display_type not in ('line_section', 'line_subsection', 'line_note')
            )
            self._distribute_to_lines(target_lines, remaining, cc)
            move.real_portion_amount = cc.round(
                (move.real_portion_amount or 0.0) + remaining
            )
            move.real_portion_count += 1

    def _distribute_entry_real_portion(self, move, cc):
        amount = cc.round(move.real_portion_amount or 0.0)
        if cc.is_zero(amount):
            return

        counterpart = move.line_ids.filtered(
            lambda l: not l.tax_repartition_line_id
            and l.account_id.account_type not in ('asset_cash', 'liability_credit_card')
        )
        if counterpart:
            self._distribute_to_lines(counterpart, amount, cc)
            move.real_portion_amount = cc.round(
                (move.real_portion_amount or 0.0) - amount
            )
            move.real_portion_count += 1

    @api.model
    def _distribute_to_lines(self, lines, amount, currency):
        if currency.is_zero(amount) or not lines:
            return

        sign = 1 if amount > 0 else -1
        abs_amount = abs(amount)
        bal_map = {line.id: line.balance for line in lines}
        total_abs = sum(abs(b) for b in bal_map.values())

        if currency.is_zero(total_abs):
            return

        sorted_ids = sorted(lines.ids, key=lambda lid: -abs(bal_map[lid]))
        remaining_units = round(abs_amount / currency.rounding)
        n = len(sorted_ids)

        for i, line_id in enumerate(sorted_ids):
            if remaining_units <= 0:
                break
            cur_bal = bal_map[line_id]
            if i < n - 1:
                ratio = abs(cur_bal) / total_abs
                share = currency.round(ratio * abs_amount)
                units = round(share / currency.rounding)
                if units > remaining_units:
                    units = remaining_units
            else:
                units = remaining_units
            new_balance = currency.round(cur_bal + sign * units * currency.rounding)
            lines.browse(line_id).balance = new_balance
            remaining_units -= units

    # `_get_all_reconciled_invoice_partials` is the one method every
    # `_compute_payments_widget_reconciled_info` variant calls (core's,
    # and `l10n_ve_igtf`'s from-scratch reimplementation that never calls
    # `super()`) -- the only honest hook to surface the standalone entry.
    def _l10n_ve_alt_diff_closing_line(self):
        """The "closing" line of an alt-diff entry: the one on the settled
        account (receivable/payable, or the advance account when the entry
        comes from crossing an advance), i.e. not the gain/loss counterpart."""
        self.ensure_one()
        company = self.company_id
        exchange_accounts = (
            company.income_currency_exchange_account_id
            | company.expense_currency_exchange_account_id
        )
        return self.line_ids.filtered(lambda l: l.account_id not in exchange_accounts)[:1]

    def _get_all_reconciled_invoice_partials(self):
        """Adds the standalone alt-diff entry as a synthetic partial (it
        never reconciles by design, so core's own SQL never finds it).
        `is_exchange=True` makes Odoo 20 group it in the widget's
        `exchange_info` instead of listing it as a payment row, which would
        offer an "Unreconcile" button with no partial behind it.
        """
        self.ensure_one()
        res = super()._get_all_reconciled_invoice_partials()
        origin_id = self._origin.id
        if not origin_id:
            return res

        # No `sudo()`: whoever can reach this (viewing the invoice's
        # "Pagos" widget) already has read access to it, and core's own
        # `account_move_comp_rule` + `account_move_rule_group_invoice`/
        # `account_move_see_all` rules grant any Billing/Accountant user
        # blanket read access to every journal entry in that same company
        # -- there is no narrower ACL this would be bypassing.
        # Also the entries whose SETTLING document is one of the moves that
        # settled this invoice (advance cross, payment...) and whose source is
        # another ENTRY (the advance payment): that is the alt difference born
        # when an advance is crossed against this invoice (ticket 88205).
        settling_moves = self.env['account.move'].browse(
            [p['aml'].move_id.id for p in res if p.get('aml')]
        )
        standalone_entries = self.env['account.move'].search([
            '|',
            ('l10n_ve_exchange_foreign_source_move_id', '=', origin_id),
            '&',
            ('l10n_ve_exchange_foreign_payment_move_id', 'in', settling_moves.ids),
            ('l10n_ve_exchange_foreign_source_move_id.move_type', '=', 'entry'),
            ('state', '=', 'posted'),
            # A reversed entry stays `posted` by design (see
            # `account_partial_reconcile.py`, "reversed, not cancelled")
            # -- it must stop showing here the moment it's reversed,
            # since the settlement it was tracking is gone.
            ('reversal_move_ids', '=', False),
        ])
        for entry in standalone_entries:
            closing_line = entry._l10n_ve_alt_diff_closing_line()
            if not closing_line:
                continue
            alt_amount = abs(closing_line.foreign_debit - closing_line.foreign_credit)
            if not alt_amount:
                continue
            res.append({
                'aml_id': closing_line.id,
                'partial_id': False,
                'amount': alt_amount,
                'currency': entry.foreign_currency_id,
                'aml': closing_line,
                'is_exchange': True,  # See docstring above: hides "Unreconcile".
            })
        return res

    @api.depends('move_type', 'line_ids.amount_residual')
    def _compute_payments_widget_reconciled_info(self):
        """Shows the standalone alternate-currency exchange entries in the alternate currency.

        Odoo 20 groups every exchange entry in ``exchange_info`` and sums it in the company
        currency, where these entries are always zero: the invoice showed "0.00 Bs.F" instead of
        the alternate-currency gain or loss. They move to their own ``l10n_ve_foreign_exchange_info``
        block, which the ``payment`` widget renders next to the company-currency one.
        """
        super()._compute_payments_widget_reconciled_info()
        for move in self:
            widget = move.invoice_payments_widget
            exchange_info = widget.get('exchange_info') if widget else None
            if not exchange_info or not exchange_info.get('line_ids'):
                continue
            foreign_lines = self.env['account.move.line'].browse(set(exchange_info['line_ids'])).filtered(
                lambda line: line.move_id.l10n_ve_exchange_foreign_source_move_id
            )
            if not foreign_lines:
                continue
            move.invoice_payments_widget = {
                **widget,
                'exchange_info': {
                    **exchange_info,
                    'line_ids': [
                        line_id for line_id in exchange_info['line_ids'] if line_id not in foreign_lines.ids
                    ],
                },
                'l10n_ve_foreign_exchange_info': move._get_foreign_exchange_widget_info(foreign_lines),
            }

    def _get_foreign_exchange_widget_info(self, foreign_lines):
        """Alternate-currency exchange block of the payments widget for the closing lines of the
        standalone entries. A positive amount is a profit, as in core's ``exchange_info``."""
        currency = foreign_lines[:1].foreign_currency_id or self.company_id.foreign_currency_id
        amount = currency.round(
            sum(foreign_lines.mapped('foreign_debit')) - sum(foreign_lines.mapped('foreign_credit'))
        )
        comparison = currency.compare_amounts(amount, 0.0)
        if comparison > 0:
            label = _("Alternate Currency Exchange Profit")
        elif comparison < 0:
            label = _("Alternate Currency Exchange Loss")
        else:
            label = _("Alternate currency exchange difference")
        return {
            'line_ids': foreign_lines.ids,
            'exchange_amount': amount,
            'exchange_amount_formatted': formatLang(self.env, abs(amount), currency_obj=currency),
            'label': label,
        }

    def copy_data(self, default=None):
        """A duplicated invoice computes its own alternate price: an invoice
        created before ticket 16962 stored it rounded. Credit and debit notes
        keep the price of the invoice they come from."""
        vals_list = super().copy_data(default)
        default = default or {}
        if default.get("reversed_entry_id") or default.get("debit_origin_id"):
            return vals_list
        for move, vals in zip(self, vals_list):
            if not move.is_invoice(include_receipts=True):
                continue
            for command in vals.get("line_ids", []):
                if command[0] == Command.CREATE:
                    command[2].pop("foreign_price", None)
        return vals_list

    def _reverse_moves(self, default_values_list=None, cancel=False):
        """EXTENDS core: core's reversal negates `balance`/`amount_currency`
        but knows nothing about `foreign_debit`/`foreign_credit` (this
        module's fields), so those either double up or zero out instead of
        cancelling. Swaps them explicitly per line, matched by `id` (never
        position: core doesn't preserve line order on credit notes) and
        restricted to this feature's own alt-diff entries -- those live in
        the exchange-diff journal, the core copies them 1:1, and nothing
        else here ever recalculates their `foreign_*` fields. Any other
        reversal (invoices, credit notes, manual entries) keeps its normal
        `foreign_*` computation untouched (see openspec for the full
        failure analysis).
        """
        # The reversal only copies balances that already add up: skip the
        # real-portion distribution while the credit note is being created.
        reverse_moves = super(
            AccountMove, self.with_context(skip_real_portion_distribution=True)
        )._reverse_moves(default_values_list=default_values_list, cancel=cancel)
        # Drop the flag from the returned records' environment.
        reverse_moves = reverse_moves.with_env(self.env)
        for original, reversal in zip(self, reverse_moves):
            if not original.l10n_ve_exchange_foreign_diff_entry:
                continue
            for orig_line, rev_line in zip(
                original.line_ids.sorted('id'), reversal.line_ids.sorted('id')
            ):
                if orig_line.foreign_debit or orig_line.foreign_credit:
                    rev_line.write({
                        'foreign_debit': orig_line.foreign_credit,
                        'foreign_credit': orig_line.foreign_debit,
                        'not_foreign_recalculate': True,
                    })
        return reverse_moves

    @api.ondelete(at_uninstall=False)
    def _unlink_except_posted_or_was_posted(self):
        for move in self:
            if move.posted_before and not self.env.context.get('force_delete'):
                raise UserError(_("You cannot delete a journal item that is posted, cancelled, or has been previously posted."))
