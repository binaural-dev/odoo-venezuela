from datetime import datetime, date, timedelta
import json
import logging
import calendar
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError, UserError
from odoo.tools import format_date, float_is_zero, float_compare

_logger = logging.getLogger(__name__)


class AccountMove(models.Model):
    _name = "account.move"
    _inherit = ["account.move", "filter.partner.mixin"]

    correlative = fields.Char("Control Number", copy=False, help="Sequence control number")
    declaration_unique_of_customs = fields.Char('Declaration unique of customs', copy=False)
    invoice_reception_date = fields.Date(
        "Reception Date",
        help="Indicates when the invoice was received by the client/company",
        tracking=True,
    )
    last_payment_date = fields.Date(compute="_compute_payment_dates", store=True)
    first_payment_date = fields.Date(compute="_compute_payment_dates", store=True)
    is_contingency = fields.Boolean(related="journal_id.is_contingency")

    next_installment_date = fields.Date(compute="_compute_next_installment_date")

    display_date_warning = fields.Boolean(
        compute="_compute_display_date_warning")

    is_debit_journal = fields.Boolean(
        compute="_compute_is_debit_journal",
        store=True
    )

    entry_in_period = fields.Boolean(
        compute="_compute_entry_in_period",
    )

    tax_base_for_international_purchase = fields.Float(string='Tax Base for International Purchase', help='Tax base for international purchase to show in purchase book')
    
    tax_amount_for_international_purchase = fields.Float(string='Tax Amount for International Purchase', help='Tax amount for international purchase to show in purchase book')

    @api.depends("invoice_date", "state")
    def _compute_entry_in_period(self):
        """Computing that allows determining whether a debit or credit note is within the current fiscal period."""
        today = date.today()
        taxpayer_type = self.env.company.taxpayer_type
        period_limit = self._get_period_limit(today, taxpayer_type)

        for move in self:
            move.entry_in_period = False

            if move.state in ["cancel", "draft"]:
                continue

            if move.move_type == "out_refund" or move.move_type == "out_invoice":
                if (move.invoice_date.year, move.invoice_date.month) == (period_limit.year, period_limit.month) and move.invoice_date <= period_limit:
                    if taxpayer_type == "special" and move.invoice_date.day < 15 < period_limit.day:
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

    @api.constrains("invoice_line_ids")
    def _check_price_in_zero(self):
        from_pos = self.env.context.get('from_pos', False)
        for line in self.filtered(lambda m: m.is_invoice()).mapped("invoice_line_ids"):
            if line.display_type in ("line_section", "line_note"):
                continue

            precision = line.currency_id.decimal_places
            if float_is_zero(line.price_unit, precision_digits=precision):
                from_loyalty = self.env.context.get('from_loyalty', False)
                if not from_pos and not from_loyalty:
                    raise ValidationError(_("An invoice cannot have a line with a price of zero"))

            if float_compare(line.price_unit, 0, precision_digits=precision) == -1:
                from_loyalty = self.env.context.get('from_loyalty', False)
                
                # sale_discount_product_id/sale_line_ids only exist when
                # l10n_ve_invoice_loyalty/sale are installed alongside this
                # module - checked explicitly instead of getattr() so a real
                # AttributeError from any other cause is never swallowed.
                is_official_discount = (
                    "sale_discount_product_id" in self.env.company._fields
                    and self.env.company.sale_discount_product_id
                    and line.product_id == self.env.company.sale_discount_product_id
                )

                is_reward = "sale_line_ids" in line._fields and any(
                    l.reward_id or l.coupon_id for l in line.sale_line_ids
                )
                
                if not from_pos and not from_loyalty and not is_official_discount and not is_reward:
                    raise ValidationError(_("An invoice cannot have a line with a negative price unless it is a registered discount or reward"))

    @api.depends("invoice_date", "company_id")
    def _compute_date(self):
        """Keep the registration date as accounting date of vendor documents.

        ``_compute_date`` is a private core compute, but it is the only place
        where the native behavior (accounting date moved to the last day of the
        journal period) is applied, both in forms and in ``create()``.
        Changing ``journal_id`` marks ``company_id`` and then ``date`` to be
        recomputed (journal_id -> company_id -> date), so this method is
        re-executed and the core would overwrite the date. Therefore, for
        draft purchase documents of companies with the setting enabled we do
        not call ``super()``: an existing value is always kept (idempotent),
        and only when there is no value (creation) it is set to today, or to
        the invoice date if the sync setting is enabled.
        ``_get_accounting_date`` is not overridden because it is shared with
        reconciliation, exchange differences, etc.
        ``_post`` only recomputes the date if it violates a lock date, so the
        date set here survives posting.
        If the candidate date violates a lock date, the native compute is used.
        If the setting is turned off later, the move no longer falls in ``keep``:
        any subsequent recompute uses the native compute and may replace the date.
        """
        keep = self.filtered(
            lambda m: m.is_purchase_document(include_receipts=True)
            and m.state == "draft"
            and m.company_id.vendor_bill_accounting_date_on_registration
        )
        res = super(AccountMove, self - keep)._compute_date()
        for move in keep:
            if move.date:
                continue
            company = move.company_id
            if company.sync_vendor_bill_accounting_date_with_invoice_date and move.invoice_date:
                candidate = move.invoice_date
            else:
                candidate = fields.Date.context_today(move)
            if move._get_violated_lock_dates(candidate, move._affect_tax_report()):
                super(AccountMove, move)._compute_date()
                continue
            move.date = candidate
            # Same follow-up as the native compute
            self.env.add_to_compute(move.line_ids._fields["date"], move.line_ids)
            self.env.add_to_compute(self._fields["name"], move)
        return res

    @api.onchange("invoice_date")
    def _onchange_invoice_date_sync_accounting_date(self):
        """Sync the accounting date with the invoice date (form only).

        Only when both settings are enabled. Limitation: it does not act on
        ORM ``write()`` calls, only on form onchanges.
        """
        for move in self:
            company = move.company_id
            if (
                not company.vendor_bill_accounting_date_on_registration
                or not company.sync_vendor_bill_accounting_date_with_invoice_date
                or not move.is_purchase_document(include_receipts=True)
                or move.state != "draft"
                or not move.invoice_date
                or move.quick_edit_mode
                or move._get_violated_lock_dates(move.invoice_date, move._affect_tax_report())
            ):
                continue
            move.date = move.invoice_date

    def action_post(self):
        for record in self:
            sequence = record.env["ir.sequence"].sudo().search([("code", "=", "invoice.correlative"), ("company_id", "=", self.env.company.id)], limit=1)
            correlative = str(sequence.number_next_actual).zfill(sequence.padding)

            invoices = record.env['account.move'].with_company(self.env.company.id).sudo().search([("correlative","=",correlative),('move_type', 'in',["out_invoice","out_refund"]),('company_id', '=', self.env.company.id)])

            if invoices and record.move_type in ["out_invoice","out_refund"]:
                raise ValidationError(_("An invoice already exists with the Control Number: %s", correlative))
            if record.invoice_date and record.date and record.date < record.invoice_date:
                raise UserError(_("The accounting date cannot be earlier than the invoice date."))
            if record.invoice_date:
                today = fields.Date.context_today(record)
                if record.invoice_date > today:
                    raise ValidationError(_("It is not possible to confirm with a date posterior to the current one. Please verify the document date before proceeding."))
        return super().action_post()

    @api.model_create_multi
    def create(self, vals_list):
        moves = super().create(vals_list)
        for move in moves:
            if move.is_purchase_international and move.declaration_unique_of_customs and not move.correlative:
                move.correlative = move.declaration_unique_of_customs
        return moves

    @api.constrains("correlative", "is_contingency")
    def _check_correlative(self):
        AccountMove = self.env["account.move"]
        is_series_invoicing_enabled = self.company_id.group_sales_invoicing_series
        for move in self:
            if not move.is_contingency:
                continue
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
                    _("The correlative must be unique per journal when using a contingency journal")
                )
    @api.depends('journal_id')
    def _compute_is_debit_journal(self):
        for move in self:
            move.is_debit_journal = move.journal_id.is_debit if move.journal_id else False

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
                    _("You can not add more than %s products to the invoice.", max_product_invoice)
                )

    @api.depends("payment_term_details")
    def _compute_next_installment_date(self):
        lang = self.env["res.lang"].search([("code", "=", self.env.user.lang)])
        date_format = lang.date_format if lang else "%Y-%m-%d"
        for invoice in self:
            invoice.next_installment_date = False
            if not invoice.payment_term_details:
                invoice.next_installment_date = invoice.invoice_date_due
                continue
            for term in invoice.payment_term_details:
                term_date = datetime.strptime(term.get("date", ""), date_format).date()
                if term_date and term_date >= fields.Date.today():
                    invoice.next_installment_date = term_date
                    break
    
    @api.depends("invoice_date", "state")
    def _compute_display_date_warning(self):
        today = fields.Date.context_today(self)
        for move in self:
            move.display_date_warning = bool(
                move.invoice_date and move.state == "draft" and move.invoice_date < today
            )

    def _post(self, soft=True):
        res = super()._post(soft)
        for move in res:
            
            if "invoice_print_type" in move.company_id._fields:
                invoice_print_type = move.company_id.invoice_print_type
            else:
                invoice_print_type = None
            
            if move.is_valid_to_sequence() and invoice_print_type != "fiscal":
                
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
                raise UserError(_("The sale's series sequence must be in the selected journal."))
            return correlative.next_by_id(correlative.id)

        correlative = sequence.search(
            [("code", "=", "invoice.correlative"), ("company_id", "=", self.env.company.id)]
        )
        if not correlative:
            correlative = sequence.create(
                {
                    "name": "Número de control",
                    "code": "invoice.correlative",
                    "padding": 5,
                }
            )
        return correlative.next_by_id(correlative.id)


    def action_debit_note_button(self):
        # _for_xml_id reads the action as superuser: billing users have no
        # access to ir.actions.act_window (only Administration / Settings).
        return self.env["ir.actions.act_window"]._for_xml_id(
            "account_debit_note.action_view_account_move_debit"
        )
    
    def write(self, vals):
        lines_before = {
            line.id: line.tax_ids
            for move in self
            for line in move.invoice_line_ids
        }

        res = super().write(vals)

        for move in self:
            if move.is_purchase_international and move.declaration_unique_of_customs:
                if move.correlative != move.declaration_unique_of_customs:
                    move.correlative = move.declaration_unique_of_customs
            elif not move.is_purchase_international and move.correlative and move.correlative == move.declaration_unique_of_customs:
                move.correlative = False
                move.declaration_unique_of_customs = False
            if not move.is_invoice(include_receipts=True):
                continue

            changes = []
            for line in move.invoice_line_ids:
                old_taxes = lines_before.get(line.id)
                new_taxes = line.tax_ids

                if old_taxes and set(old_taxes.ids) != set(new_taxes.ids):
                    product = line.product_id.display_name
                    old_taxes_display = lines_before.get(line.id).display_name if line.id in lines_before else ""

                    changes.append(
                        f"""
                            <li>
                                <b>{product}</b><br/>
                                <span style="opacity:0.7;margin-left:20px;"><i>{old_taxes_display} \u27F6</i></span>
                                <span style="color:#007BFF;"><i>{new_taxes.display_name}</i></span>
                            </li>
                        """
                    )

            if changes:
                move.message_post(
                    body="""
                        <div>
                            <ul>%s</ul>
                        </div>
                        """ % "".join(changes),
                    message_type='notification',
                    body_is_html=True
                )

        return res
