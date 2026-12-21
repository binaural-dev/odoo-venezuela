from datetime import date, datetime, timedelta, timezone
import json
import logging
import calendar
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError, UserError
from odoo.tools import format_date, float_compare, float_round, float_is_zero

_logger = logging.getLogger(__name__)


NAME_PLACEHOLDER = "JRNL/2016/00001"


class AccountMove(models.Model):
    _name = "account.move"
    _inherit = "account.move"

    correlative = fields.Char(
        "Control Number",
        copy=False,
        help="Control number assigned by the authorised printer. Leave it empty "
        "on vendor bills issued by a fiscal machine or fiscal printer: they "
        "have no control number.",
    )
    declaration_unique_of_customs = fields.Char(
        "Declaration unique of customs", copy=False
    )

    invoice_date = fields.Date(
        default=fields.Date.context_today,
        help="Date of the invoice. Defaults to today when creating a new invoice.",
    )

    tax_base_for_international_purchase = fields.Float(
        string="Tax Base for International Purchase",
        help="Tax base for international purchase to show in purchase book",
    )

    tax_amount_for_international_purchase = fields.Float(
        string="Tax Amount for International Purchase",
        help="Tax amount for international purchase to show in purchase book",
    )

    invoice_reception_date = fields.Date(
        "Reception Date",
        help="Indicates when the invoice was received by the client/company",
        tracking=True,
    )
    last_payment_date = fields.Date(compute="_compute_payment_dates", store=True)
    first_payment_date = fields.Date(compute="_compute_payment_dates", store=True)
    is_contingency = fields.Boolean(related="journal_id.is_contingency")
    name_placeholder_hint = fields.Char(compute="_compute_name_placeholder_hint")

    discount_type = fields.Selection(related="company_id.discount_type")

    next_installment_date = fields.Date(compute="_compute_next_installment_date")

    display_date_warning = fields.Boolean(compute="_compute_display_date_warning")

    is_debit_journal = fields.Boolean(compute="_compute_is_debit_journal", store=True)

    entry_in_period = fields.Boolean(
        compute="_compute_entry_in_period",
    )

    free_form_copy_number = fields.Integer(default=0, copy=False)

    invoice_date_display_datetime = fields.Datetime(
        string="Invoice Date",
        readonly=True,
        copy=False,
    )

    @api.constrains("invoice_date_display", "date")
    def _check_invoice_date_display_purchases(self):
        for move in self:
            if (
                move.is_purchase_document(include_receipts=True)
                and move.company_id.block_invoice_display_date_upper_than_date
            ):
                if (
                    move.invoice_date_display
                    and move.date
                    and move.invoice_date_display > move.date
                ):
                    raise ValidationError(
                        _(
                            "The invoice date cannot be greater than the accounting date."
                        )
                    )
                if move.date and move.date > fields.Date.context_today(move):
                    raise ValidationError(
                        _("The accounting date cannot be greater than today.")
                    )

    import_file_number_purchase_international = fields.Char(
        string="Import File Number Purchase International"
    )

    @api.depends("name_placeholder")
    def _compute_name_placeholder_hint(self):
        """Hint of the number field: the next number Odoo previews, or an example of the format.

        Since Odoo 20 a field with ``placeholder_field`` no longer falls back to its static
        ``placeholder`` when that field is empty, so the view cannot give the example by itself.
        """
        for move in self:
            move.name_placeholder_hint = move.name_placeholder or NAME_PLACEHOLDER

    @api.depends("invoice_date", "state", "move_type")
    def _compute_entry_in_period(self):
        """Computing that allows determining whether an account move (invoice, debit/credit note or receipt) is within the current fiscal period."""
        today = fields.Date.context_today(self)
        taxpayer_type = self.env.company.taxpayer_type
        period_limit = self._get_period_limit(today, taxpayer_type)

        for move in self:
            move.entry_in_period = False

            if move.state == "cancel":
                continue

            if move.move_type in ("in_invoice", "in_refund", "in_receipt"):
                move.entry_in_period = True
                continue

            if move.move_type in ("out_invoice", "out_refund"):
                if not move.invoice_date:
                    continue

                if (move.invoice_date.year, move.invoice_date.month) == (
                    period_limit.year,
                    period_limit.month,
                ) and move.invoice_date <= period_limit:
                    if (
                        taxpayer_type == "special"
                        and move.invoice_date.day < 15 < period_limit.day
                    ):
                        move.entry_in_period = False
                    else:
                        move.entry_in_period = True

    def _get_period_limit(self, today, taxpayer_type):
        """Returns the tax period deadline according to the taxpayer type."""
        if taxpayer_type == "special":
            if today.day < 15:
                return today.replace(day=15)
        last_day = calendar.monthrange(today.year, today.month)[1]
        return date(today.year, today.month, last_day)

    def _same_fiscal_period(self, date_a, date_b, taxpayer_type):
        """Whether `date_a` and `date_b` fall in the same tax period.

        Reuses `_get_period_limit` instead of a plain (year, month)
        comparison so that, for a `special` taxpayer, the two halves
        of a month (before/after the 15th) count as different periods --
        same logic already used by `_compute_entry_in_period`.
        """
        if not date_a or not date_b:
            return False
        if (date_a.year, date_a.month) != (date_b.year, date_b.month):
            return False
        return self._get_period_limit(date_a, taxpayer_type) == self._get_period_limit(date_b, taxpayer_type)

    @api.constrains("invoice_line_ids")
    def _check_price_in_zero(self):
        from_pos = self.env.context.get("from_pos", False)
        invoice_lines = self.filtered(lambda m: m.is_invoice()).mapped(
            "invoice_line_ids"
        )
        # _get_discount_lines() is the hook Odoo uses to tag a line as a
        # recognized discount (sale_discount_product_id, pos_discount's
        # config.discount_product_id, loyalty rewards, display_type
        # 'discount', ...). Those are legitimate price <= 0 lines.
        discount_lines = invoice_lines._get_discount_lines()
        # A down payment already invoiced is deducted with an
        # is_downpayment line whose subtotal is negative (quantity -1): the
        # final invoice of a sale order (`sale`) and the PoS order that
        # settles a sale order (`pos_sale`). The field comes from `sale`,
        # which this module does not depend on. A zero subtotal stays
        # blocked.
        if "is_downpayment" in invoice_lines._fields:
            discount_lines |= invoice_lines.filtered(
                lambda line: line.is_downpayment and line.price_subtotal < 0
            )
        # 'line_subsection' joined the layout-only family in Odoo 19. It
        # has price_unit = 0 by definition, so leaving it out of the skip
        # list below made any document using a subsection impossible to
        # invoice at all (quote S11508). Same three types are skipped in
        # _check_refund_against_origin() and action_post() -- keep them in
        # sync.
        for line in invoice_lines - discount_lines:
            if line.price_subtotal <= 0 and line.display_type not in (
                "line_section",
                "line_subsection",
                "line_note",
            ):
                from_loyalty = self.env.context.get("from_loyalty", False)
                if not from_pos and not from_loyalty:
                    raise ValidationError(
                        _("An invoice cannot have a line with a price of zero")
                    )

    def _l10n_ve_skip_refund_origin_validation(self):
        """Hook: whether this credit note is exempt from
        `_check_refund_against_origin()`.

        By default only the `l10n_ve_skip_refund_origin_validation`
        context key exempts it. Modules whose credit notes carry a stored
        marker of their own (e.g. `is_donation`) should override this and
        rely on that field instead: the check now runs at posting time,
        which may be a separate call (a manual post from the UI) where
        the context key set at creation is long gone.
        """
        self.ensure_one()
        return bool(self.env.context.get("l10n_ve_skip_refund_origin_validation"))

    def _check_refund_against_origin(self):
        """Restrict a credit note (out_refund/in_refund) to the products
        and amounts already present on the invoice it reverses.

        Runs from `_post()`, not as an `@api.constrains`: the standard
        "Credit Note > Reverse" wizard copies the whole origin invoice
        into a draft the user is expected to edit (reduce quantities)
        before posting. Validating at create time rejected that draft
        outright as soon as a previous credit note existed, leaving no
        way to issue a second partial credit note from the UI.

        Ticket #13965: a credit note must not introduce a product the
        original invoice never had, nor credit more than what was
        originally invoiced for a given product -- counting ALL other
        credit notes already posted against the same origin, not just the
        one being validated. Two separate $100 credit notes against a
        single $100 line must not both pass just because each one, in
        isolation, stays within the origin's amount. Modules that generate
        credit notes automatically with a product of their own (e.g. a
        dedicated exchange-difference or donation product, never part of
        the original invoice) must opt out explicitly with the
        `l10n_ve_skip_refund_origin_validation` context key -- this is
        NOT exposed in the UI, only meant for internal server-side use by
        those modules (see `_l10n_ve_skip_refund_origin_validation()`).
        """
        product_line_types = ("line_section", "line_subsection", "line_note")
        for move in self:
            if move.move_type not in ("out_refund", "in_refund"):
                continue
            if move._l10n_ve_skip_refund_origin_validation():
                continue
            origin = move.reversed_entry_id
            if not origin:
                continue

            origin_totals = {}
            for line in origin.invoice_line_ids.filtered(
                lambda l: l.display_type not in product_line_types and l.product_id
            ):
                origin_totals[line.product_id.id] = (
                    origin_totals.get(line.product_id.id, 0.0) + line.price_subtotal
                )

            # Other credit notes against this same origin that are
            # already posted, or being posted in this same batch -- their
            # amounts count against the origin's total too. Drafts left
            # aside are ignored on purpose: a forgotten draft must not
            # block posting a valid credit note, and it will be checked
            # itself whenever it gets posted.
            sibling_refunds = self.env["account.move"].search(
                [
                    ("reversed_entry_id", "=", origin.id),
                    ("move_type", "=", move.move_type),
                    ("id", "!=", move.id),
                    "|",
                    ("state", "=", "posted"),
                    ("id", "in", self.ids),
                ]
            )
            refund_totals = {}
            for line in sibling_refunds.invoice_line_ids.filtered(
                lambda l: l.display_type not in product_line_types and l.product_id
            ):
                refund_totals[line.product_id.id] = (
                    refund_totals.get(line.product_id.id, 0.0) + line.price_subtotal
                )

            current_totals = {}
            service_exempt_total = 0.0
            for line in move.invoice_line_ids.filtered(
                lambda l: l.display_type not in product_line_types
            ):
                if not line.product_id:
                    # A line with no product (e.g. a manual description
                    # line) can't be matched against the origin at all --
                    # letting it through would credit an arbitrary amount
                    # with no product to check it against, defeating both
                    # the product and the amount restriction below.
                    raise ValidationError(
                        _(
                            "Every product line on this credit note must have "
                            "a product, so it can be matched against the "
                            "original invoice '%(origin)s'.",
                            origin=origin.display_name,
                        )
                    )
                if line.product_id.id not in origin_totals:
                    if line.product_id.type == "service":
                        # Ticket #81674: financial concepts that never
                        # appear on the original invoice (early payment,
                        # commercial discount, exchange difference) are
                        # always service products. They're exempt from
                        # the per-product origin-membership check, but
                        # still count against the origin's overall total
                        # below -- otherwise a service line with no
                        # origin amount to cap it against could credit
                        # an unlimited amount.
                        service_exempt_total += line.price_subtotal
                        continue
                    raise ValidationError(_(
                        "You cannot add the product '%(product)s' to this credit "
                        "note: it is not part of the original invoice "
                        "'%(origin)s'.",
                        product=line.product_id.display_name,
                        origin=origin.display_name,
                    ))
                current_totals[line.product_id.id] = (
                    current_totals.get(line.product_id.id, 0.0) + line.price_subtotal
                )

            precision = move.currency_id.rounding
            for product_id, current_amount in current_totals.items():
                max_amount = origin_totals.get(product_id, 0.0)
                already_credited = refund_totals.get(product_id, 0.0)
                total_credited = already_credited + current_amount
                if (
                    float_compare(
                        total_credited, max_amount, precision_rounding=precision
                    )
                    > 0
                ):
                    product = self.env["product.product"].browse(product_id)
                    raise ValidationError(_(
                        "The amount credited for product '%(product)s' "
                        "(%(amount)s, including %(already)s already credited "
                        "by other credit notes) exceeds the amount invoiced "
                        "on the original document '%(origin)s' (%(max)s).",
                        product=product.display_name,
                        amount=total_credited,
                        already=already_credited,
                        origin=origin.display_name,
                        max=max_amount,
                    ))

            if service_exempt_total:
                # Ticket #81674: a foreign service line has no per-product
                # cap (there's nothing on the origin to compare it to), so
                # it's checked here against the origin's grand total instead
                # -- credit notes still can't exceed what was invoiced
                # overall, they just don't have to match line-for-line.
                origin_total_all = sum(origin_totals.values())
                already_credited_all = sum(refund_totals.values())
                current_total_all = sum(current_totals.values()) + service_exempt_total
                total_credited_all = already_credited_all + current_total_all
                if float_compare(total_credited_all, origin_total_all, precision_rounding=precision) > 0:
                    raise ValidationError(_(
                        "The total credited amount on this credit note "
                        "(%(amount)s, including %(already)s already credited "
                        "by other credit notes) exceeds the amount invoiced "
                        "on the original document '%(origin)s' (%(max)s).",
                        amount=current_total_all,
                        already=already_credited_all,
                        origin=origin.display_name,
                        max=origin_total_all,
                    ))

    @api.constrains("date", "invoice_date_display")
    def _check_note_accounting_date(self):
        """The accounting date of a credit/debit note cannot be earlier than
        its own document date (`invoice_date_display`), which in turn cannot be
        earlier than the one of its origin (`_l10n_ve_check_note_date`,
        `_check_dates_not_in_future`). Checked on save so that editing `date`
        directly (list multi-edit, quick edit, RPC) cannot go around it."""
        for move in self:
            if not (move.reversed_entry_id or move.debit_origin_id):
                continue
            if not move.is_invoice(include_receipts=True):
                continue
            if move.date and move.invoice_date_display and move.date < move.invoice_date_display:
                label = move.fields_get(["invoice_date_display"])["invoice_date_display"]["string"]
                raise ValidationError(
                    _(
                        "The accounting date (%(date)s) of a note cannot be earlier "
                        "than its %(field)s (%(value)s).",
                        date=format_date(self.env, move.date),
                        field=label,
                        value=format_date(self.env, move.invoice_date_display),
                    )
                )

    def _l10n_ve_allows_future_date(self):
        """Whether this document may skip the date checks of
        `_check_dates_not_in_future` when the caller asks for it through the
        context `l10n_ve_skip_future_date_check`. The context alone is never
        enough (it can be sent through RPC): the document must also identify
        itself as one of the automatic notes dated after a payment, which the
        modules that generate them declare by overriding this method."""
        self.ensure_one()
        return False

    def _check_dates_not_in_future(self):
        """Block posting if the invoice date is after today (or, for notes, before
        the origin's date) or the rate date
        is after the invoice date. Accounting date is not validated."""
        skip_requested = self.env.context.get("l10n_ve_skip_future_date_check")
        today = fields.Date.context_today(self)
        labels = {
            name: desc["string"]
            for name, desc in self.fields_get(
                ["invoice_date", "invoice_date_display"]
            ).items()
        }
        for move in self:
            if not move.is_invoice(include_receipts=True):
                continue
            if skip_requested and move._l10n_ve_allows_future_date():
                continue
            display_date = move.invoice_date_display
            if display_date and display_date > today:
                raise ValidationError(
                    _(
                        "%(document)s: %(field)s (%(value)s) cannot be later than "
                        "today (%(today)s) to confirm this document.",
                        document=move.display_name,
                        field=labels["invoice_date_display"],
                        value=format_date(self.env, display_date),
                        today=format_date(self.env, today),
                    )
                )
            origin = move.reversed_entry_id or move.debit_origin_id
            if origin and origin.is_invoice(include_receipts=True):
                if display_date:
                    origin._l10n_ve_check_note_date(display_date)
                origin_rate_date = origin.invoice_date or origin.invoice_date_display
                # Automatic notes (exchange difference) carry the payment's rate date.
                if (
                    move.invoice_date
                    and origin_rate_date
                    and move.invoice_date != origin_rate_date
                    and not move._l10n_ve_allows_future_date()
                ):
                    raise ValidationError(
                        _(
                            "%(document)s: %(field)s (%(value)s) must be equal to the one of the "
                            "original document %(origin)s (%(origin_date)s).",
                            document=move.display_name,
                            field=labels["invoice_date"],
                            value=format_date(self.env, move.invoice_date),
                            origin=origin.display_name,
                            origin_date=format_date(self.env, origin_rate_date),
                        )
                    )
            limit = display_date or today
            if move.invoice_date and move.invoice_date > limit:
                raise ValidationError(
                    _(
                        "%(document)s: %(field)s (%(value)s) cannot be later than "
                        "%(limit_field)s (%(limit)s) to confirm this "
                        "document.",
                        document=move.display_name,
                        field=labels["invoice_date"],
                        value=format_date(self.env, move.invoice_date),
                        limit_field=labels["invoice_date_display"],
                        limit=format_date(self.env, limit),
                    )
                )

    def action_validate_moves_with_confirmation(self):
        """The list/kanban action "Confirm Entries" posts through `_post`
        without going through `action_post`: validate the same dates first."""
        self.filtered(lambda m: m.state == "draft" and m.line_ids)._check_dates_not_in_future()
        return super().action_validate_moves_with_confirmation()

    def action_post(self):
        self._check_dates_not_in_future()

        for record in self:
            if record.move_type in (
                "out_invoice",
                "in_invoice",
                "out_refund",
                "in_refund",
            ):
                for line in record.invoice_line_ids:
                    if line.display_type in (
                        "line_section",
                        "line_subsection",
                        "line_note",
                    ):
                        continue
                    if not line.tax_ids:
                        raise ValidationError(
                            _(
                                "Add a tax to each product line. You cannot confirm the invoice if any product line is missing a tax."
                            )
                        )
        return super().action_post()

    @api.depends("invoice_line_ids.discount_fixed", "company_id.discount_type")
    def _compute_company_currency_line_totals(self):
        """discount_fixed lines force native `discount` (%) to 0, so the
        base computation gets price_unit/discount_amount wrong for them.
        Patches just those entries with the exact equivalent %.
        """
        super()._compute_company_currency_line_totals()
        precision = self.env['decimal.precision'].precision_get('Product Price')
        for move in self:
            fixed_lines = move.line_ids.filtered(
                lambda l: l.display_type == 'product' and l._uses_discount_fixed()
            )
            if not fixed_lines:
                continue
            totals = move.company_currency_line_totals or {}
            cc = move.company_currency_id
            for line in fixed_lines:
                entry = totals.get(str(line.id))
                if not entry:
                    continue
                subtotal = entry['subtotal']
                discount_percent = line._get_exact_discount_percentage()
                denominator = line.quantity * (1 - discount_percent / 100.0)
                price_unit = (
                    float_round(subtotal / denominator, precision_digits=precision)
                    if not float_is_zero(denominator, precision_digits=precision)
                    else 0.0
                )
                entry['price_unit'] = price_unit
                entry['discount_amount'] = cc.round(price_unit * line.quantity - subtotal)
                entry['discount_type'] = 'amount'
            move.company_currency_line_totals = totals

    @api.model
    def _get_invoice_date_display_datetime(self, date_value):
        """Fecha de la factura con la hora local actual, en UTC naive.

        Día y hora salen de la misma zona horaria (la del contexto o la del
        usuario), la misma que usa ``context_today`` para el default de
        ``invoice_date_display``. Sin fecha se toma la de hoy. No se puede
        hacer ``fields.Datetime.now().replace(day=...)``: mezcla la fecha local
        con la hora UTC y, desde las 20:00 en UTC-4, el valor queda en el día
        anterior (HD #15954).
        """
        date_value = fields.Date.to_date(date_value) or fields.Date.context_today(self)
        now_local = fields.Datetime.context_timestamp(self, fields.Datetime.now())
        local_dt = datetime.combine(date_value, now_local.time(), tzinfo=self.env.tz)
        return local_dt.astimezone(timezone.utc).replace(tzinfo=None)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("invoice_date_display"):
                vals["invoice_date_display_datetime"] = (
                    self._get_invoice_date_display_datetime(vals["invoice_date_display"])
                )
            elif "invoice_date_display" in vals and not vals.get("invoice_date_display"):
                vals["invoice_date_display_datetime"] = False
        moves = super().create(vals_list)

        for move in moves:
            if move.invoice_date_display and not move.invoice_date_display_datetime:
                move.invoice_date_display_datetime = (
                    self._get_invoice_date_display_datetime(move.invoice_date_display)
                )

        for move in moves:
            if (
                move.is_purchase_international
                and move.declaration_unique_of_customs
                and not move.correlative
            ):
                move.correlative = move.declaration_unique_of_customs
        return moves

    @api.constrains("correlative", "is_contingency")
    def _check_correlative(self):
        AccountMove = self.env["account.move"]
        is_series_invoicing_enabled = self.company_id.group_sales_invoicing_series
        for move in self:
            if move.is_contingency:
                if not is_series_invoicing_enabled and not move.correlative:
                    raise ValidationError(
                        _(
                            "Contingency journal's invoices should always have a correlative if series "
                            "invoicing is not enabled"
                        )
                    )
                repeated_moves = AccountMove.search(
                    [
                        ("is_contingency", "=", True),
                        ("id", "!=", move.id),
                        ("correlative", "!=", False),
                        ("correlative", "=", move.correlative),
                        ("journal_id", "=", move.journal_id.id),
                    ],
                    limit=1,
                )
                if repeated_moves:
                    raise UserError(
                        _(
                            "The correlative must be unique per journal when using a contingency journal"
                        )
                    )

            if (
                move.correlative
                and not move.is_contingency
                and move.move_type in ("out_invoice", "out_refund")
            ):
                repeated_moves = AccountMove.search(
                    [
                        ("id", "!=", move.id),
                        ("company_id", "=", move.company_id.id),
                        ("correlative", "=", move.correlative),
                        ("state", "=", "posted"),
                        ("move_type", "in", ("out_invoice", "out_refund")),
                    ],
                    limit=1,
                )
                if repeated_moves:
                    move._raise_repeated_correlative(repeated_moves)

        self._check_vendor_duplicates()

    @api.constrains("name")
    def _check_vendor_correlative_on_name(self):
        """A vendor bill without control number (fiscal machine) is told
        apart by its invoice number, so the check also runs when the number
        changes. It is kept apart from ``_check_correlative`` so that the
        contingency rules do not run every time the number of a draft is
        assigned."""
        self.filtered(lambda move: not move.correlative)._check_vendor_duplicates()

    def _get_vendor_duplicate_key(self):
        """Return the ``(field, value)`` that identifies this vendor document
        among the posted ones of the same vendor, or ``None`` when it does not
        apply.

        - With a control number (free form, digital printer or the vendor's
          contingency forms), the control number identifies the document: it
          is assigned by an authorised printer and is never repeated for the
          same vendor.
        - Fiscal machine documents have no control number (Providencia
          SNAT/2011/00071): the field is left empty and the document is
          identified by the invoice number (``name``) the machine assigned.
          Drafts without number (``/``) are numbered by the sequence when
          posted and cannot repeat.
        """
        self.ensure_one()
        if self.is_contingency or self.move_type not in ("in_invoice", "in_refund"):
            return None
        if self.correlative:
            return ("correlative", self.correlative)
        if self.name and self.name != "/":
            return ("name", self.name)
        return None

    def _get_repeated_vendor_bill(self):
        """Return a posted vendor document that duplicates this one, if any.

        A document with control number is a duplicate of another of the same
        vendor with the same control number, whatever its invoice number. A
        document without control number is a duplicate of another of the
        same vendor, also without control number, with the same invoice
        number. Only posted documents count, so drafts and cancelled ones
        never block.

        The vendor numbers its invoices regardless of which branch receives
        them, and branches share the fiscal identity of the main company, so
        the whole company tree is searched. The search is done with ``sudo``
        because a user restricted to one branch cannot see the documents of
        the others, and the duplicate would go unnoticed.
        """
        self.ensure_one()
        key = self._get_vendor_duplicate_key()
        if not key:
            return self.browse()
        field_name, value = key
        domain = [
            ("id", "!=", self.id),
            ("company_id", "child_of", self.company_id.root_id.id),
            ("state", "=", "posted"),
            ("move_type", "in", ("in_invoice", "in_refund")),
            ("commercial_partner_id", "=", self.commercial_partner_id.id),
            (field_name, "=", value),
        ]
        if field_name == "name":
            domain += ["|", ("correlative", "=", False), ("correlative", "=", "")]
        return self.env["account.move"].sudo().search(domain, limit=1)

    def _check_vendor_duplicates(self):
        for move in self:
            repeated_move = move._get_repeated_vendor_bill()
            if repeated_move:
                move._raise_repeated_correlative(repeated_move)

    def _raise_repeated_correlative(self, repeated_move):
        if not self.correlative:
            raise ValidationError(
                _(
                    "The invoice number %(number)s of this vendor, without control "
                    "number, is already registered in the confirmed document %(invoice)s.",
                    number=self.name,
                    invoice=repeated_move.name,
                )
            )
        raise ValidationError(
            _(
                "The control number %(correlative)s is already in use "
                "by the confirmed invoice %(invoice)s.",
                correlative=self.correlative,
                invoice=repeated_move.name,
            )
        )

    def _check_vendor_correlative_before_post(self):
        """Validate vendor duplicates when the documents are confirmed.

        ``_check_correlative`` only runs when the control number or the invoice
        number is written, so bills created as drafts and confirmed later
        skipped the check. It runs before the posting so that this message,
        and not the database unique index, is the one the user gets. Documents
        confirmed together are compared against each other too.
        """
        batch = {}
        for move in self:
            key = move._get_vendor_duplicate_key()
            if not key:
                continue
            repeated_move = move._get_repeated_vendor_bill()
            if not repeated_move:
                batch_key = (move.company_id.root_id.id, move.commercial_partner_id.id, *key)
                repeated_move = batch.setdefault(batch_key, move)
                if repeated_move == move:
                    continue
            move._raise_repeated_correlative(repeated_move)

    def _is_debit_note(self):
        """True si el documento es una nota de débito.

        La ND nativa de Odoo (`account.debit.note`) se crea en el mismo diario
        que su factura de origen, que normalmente no tiene `is_debit`; lo que la
        identifica es `debit_origin_id`. El diario `is_debit` sigue valiendo
        (NDs de cliente en diarios dedicados, sin factura de origen).
        Una nota de crédito nunca es nota de débito.
        """
        self.ensure_one()
        if self.move_type in ("out_refund", "in_refund"):
            return False
        return bool(self.debit_origin_id) or bool(self.journal_id.is_debit)

    def _is_debit_note(self):
        """Whether the document is a debit note: an invoice issued against
        another document (``debit_origin_id``), whatever journal it is in.

        The flag «Es débito» of the journal does not tell the document: the
        exchange difference needs a sales journal marked as debit, and the
        debit notes issued with the «Debit Note» button stay in the journal
        of their invoice. Every debit note of the localization (button, IGTF,
        exchange difference) is created through ``debit_origin_id``. A credit
        note is never a debit note.
        """
        self.ensure_one()
        return self.move_type in ("out_invoice", "in_invoice") and bool(self.debit_origin_id)

    @api.depends("journal_id")
    def _compute_is_debit_journal(self):
        for move in self:
            move.is_debit_journal = (
                move.journal_id.is_debit if move.journal_id else False
            )

    @api.depends("amount_residual")
    def _compute_payment_dates(self):
        def clear_dates(move):
            move.last_payment_date = False
            move.first_payment_date = False

        for move in self:
            if not move.is_invoice(include_receipts=True) and move.state != "posted":
                clear_dates(move)
                continue

            is_invoice_payment_widget = bool(move.invoice_payments_widget)
            if not is_invoice_payment_widget:
                clear_dates(move)
                continue

            payments = move.invoice_payments_widget
            if not payments or not payments.get("content", False):
                clear_dates(move)
                continue

            last_date = False
            first_date = False

            dates = list()

            for payment in payments.get("content"):
                if not self.validate_payment(payment):
                    continue

                dates.append(payment.get("date", False))

            if len(dates) > 0:
                last_date = fields.Date.from_string(max(dates))
                first_date = fields.Date.from_string(min(dates))

            move.last_payment_date = last_date
            move.first_payment_date = first_date

    @api.model
    def validate_payment(self, payment):
        """This function was created to validate payments through external modules"""
        return True

    @api.onchange("invoice_line_ids")
    def _onchange_invoice_line_ids(self):
        """
        Limit the number of products that can be added to the invoice
        """
        if self.invoice_line_ids and self.move_type in ["out_invoice", "out_refund"]:
            max_product_invoice = self.company_id.max_product_invoice
            if len(self.invoice_line_ids) > max_product_invoice:
                raise ValidationError(
                    _(
                        "You can not add more than %s products to the invoice."
                        % max_product_invoice
                    )
                )

    @api.depends("line_ids.date_maturity", "line_ids.display_type", "invoice_date_due")
    def _compute_next_installment_date(self):
        # No usar payment_term_details: viene ya formateado con format_date()
        # segun el locale (ej. "29/07/2026"), no en ISO, asi que re-parsearlo
        # con datetime.strptime()/res.lang.date_format es fragil (rompe si el
        # lang del contexto no coincide con el lang guardado del usuario).
        # Leemos date_maturity directo de las lineas, con el mismo filtro que
        # usa el core para construir payment_term_details.
        for invoice in self:
            invoice.next_installment_date = False
            term_lines = invoice.line_ids.filtered(
                lambda l: l.display_type == "payment_term"
            ).sorted("date_maturity")
            if not term_lines:
                invoice.next_installment_date = invoice.invoice_date_due
                continue
            today = fields.Date.context_today(invoice)
            for line in term_lines:
                if line.date_maturity and line.date_maturity >= today:
                    invoice.next_installment_date = line.date_maturity
                    break

    @api.depends("invoice_date_display", "state")
    def _compute_display_date_warning(self):
        today = fields.Date.context_today(self)
        for move in self:
            move.display_date_warning = bool(
                move.invoice_date_display and move.state == "draft" and move.invoice_date_display < today
            )

    def _post(self, soft=True):
        # Filtramos para asegurarnos de que solo intentamos publicar lo que está en borrador
        # Esto evita el error de "debe ser un borrador" en procesos automáticos
        draft_moves = self.filtered(lambda m: m.state == "draft")

        # Si no hay nada en borrador (porque ya se publicó en un paso previo),
        # devolvemos el self original para no romper el flujo.
        if not draft_moves:
            return self

        draft_moves._check_refund_against_origin()
        draft_moves._check_vendor_correlative_before_post()
        res = super(AccountMove, draft_moves)._post(soft)

        for move in res:
            # Solo aplicamos número de control a facturas de cliente/notas crédito
            # Evitamos tocar asientos de diferencia de cambio (entry) o pagos
            if move.is_invoice(include_receipts=True):
                if "invoice_print_type" in move.company_id._fields:
                    invoice_print_type = move.company_id.invoice_print_type
                else:
                    invoice_print_type = None

                # In a rehearsal that may be rolled back the control number would be lost
                # (`nextval` is not undone): it is taken in the real run.
                if (
                    move.is_valid_to_sequence()
                    and invoice_print_type != "fiscal"
                    and not move._l10n_ve_skip_external()
                ):
                    move.correlative = move.get_sequence()

        return res

    @api.model
    def is_valid_to_sequence(self) -> bool:
        """
        Check if the invoice satisfies the conditions to associate a new sequence number to its
        correlative.

        Returns:
            True or False whether the invoice already has a sequence number or not.
        """

        is_contingency = self.journal_id.is_contingency
        journal_type = self.journal_id.type == "sale"
        is_series_invoicing_enabled = self.company_id.group_sales_invoicing_series
        is_valid = (
            not self.correlative
            and journal_type
            and (not is_contingency or is_series_invoicing_enabled)
        )

        return is_valid

    @api.model
    def get_sequence(self):
        """
        Allows the invoice to have both a generic sequence
        number or a specific one given certain conditions.

        Returns
        -------
            The next number from the sequence to be assigned.
        """

        self.ensure_one()
        is_series_invoicing_enabled = self.company_id.group_sales_invoicing_series
        sequence = self.env["ir.sequence"].sudo()
        correlative = None

        if is_series_invoicing_enabled:
            correlative = self.journal_id.series_correlative_sequence_id

            if not correlative:
                raise UserError(
                    _("The sale's series sequence must be in the selected journal.")
                )
            return correlative.next_by_id()

        correlative = sequence.search(
            [
                ("code", "=", "invoice.correlative"),
                ("company_id", "=", self.env.company.id),
            ],
            order="id",
            limit=1,
        )
        if not correlative:
            correlative = sequence.create(
                {
                    "name": "Número de control",
                    "code": "invoice.correlative",
                    "padding": 5,
                }
            )
        return correlative.next_by_id()

    def action_debit_note_button(self):
        action = ""
        for picking in self:
            action = picking.env.ref(
                "account_debit_note.action_view_account_move_debit"
            ).read()[0]
        return action

    def write(self, vals):
        changed = self.browse()
        if vals.get("invoice_date_display"):
            # Solo se renueva la hora de los documentos cuya fecha cambia.
            new_date = fields.Date.to_date(vals["invoice_date_display"])
            changed = self.filtered(lambda m: m.invoice_date_display != new_date)
            if changed:
                new_datetime = self._get_invoice_date_display_datetime(new_date)
                if changed == self:
                    vals = dict(vals, invoice_date_display_datetime=new_datetime)
                    changed = self.browse()
        elif "invoice_date_display" in vals and not vals.get("invoice_date_display"):
            vals["invoice_date_display_datetime"] = False
        res = super().write(vals)
        if changed:
            # Lote mixto: el lote pasa una sola vez por la cadena de write() y
            # después se escribe solo la hora de los que cambiaron de fecha.
            super(AccountMove, changed).write(
                {"invoice_date_display_datetime": new_datetime}
            )
        for move in self:
            if move.is_purchase_international and move.declaration_unique_of_customs:
                if move.correlative != move.declaration_unique_of_customs:
                    move.correlative = move.declaration_unique_of_customs
            elif (
                not move.is_purchase_international
                and move.correlative
                and move.correlative == move.declaration_unique_of_customs
            ):
                move.correlative = False
                move.declaration_unique_of_customs = False
        return res

    def print_invoice_free_form(self):
        self.ensure_one()
        self.free_form_copy_number += 1

        # Si ya existe un archivo adjunto principal, se descarga directamente
        if self.message_main_attachment_id:
            attachment = self.message_main_attachment_id
            return {
                "type": "ir.actions.act_url",
                "url": f"/web/content/{attachment.id}?download=true",
                "target": "download",
            }

        # Si no existe, genera el reporte mediante la acción QWeb estándar
        report = self.env.ref(
            "l10n_ve_invoice.action_invoice_free_form_l10n_ve_invoice"
        )
        return report.report_action(self)

    def _message_set_main_attachment_id(
        self, attachments, force=False, filter_xml=True
    ):
        """
        Solo permite establecer el message_main_attachment_id si la llamada
        proviene del flujo explícito de impresión o envío mediante free_form_copy_number.
        """
        if self.free_form_copy_number >= 1 and not self.message_main_attachment_id:
            return super()._message_set_main_attachment_id(
                attachments, force=force, filter_xml=filter_xml
            )

        return

    def _get_mail_thread_data_attachments(self):
        self.ensure_one()

        if self.message_main_attachment_id:
            res = self.message_main_attachment_id

            if "original_id" in self.env["ir.attachment"]._fields:
                svg_ids = res.filtered(
                    lambda attachment: attachment.mimetype == "image/svg+xml"
                )
                non_svg_ids = res - svg_ids
                original_ids = res.mapped("original_id")
                res = res.filtered(
                    lambda attachment: (
                        attachment in svg_ids and attachment not in original_ids
                    )
                    or (
                        attachment in non_svg_ids
                        and attachment.original_id not in non_svg_ids
                    )
                )

            return res

        return super()._get_mail_thread_data_attachments()

    def action_invoice_sent(self):
        """Sobrescribimos para pasar la clave de contexto 'allow_main_attachment_from_system'
        al abrir la ventana/wizard de enviar e imprimir factura.
        """
        self.free_form_copy_number += 1

        res = super(AccountMove, self).action_invoice_sent()

        return res
