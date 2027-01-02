from odoo import models, fields, api, _, Command
from odoo.exceptions import UserError, ValidationError
from odoo.tools.safe_eval import safe_eval
from odoo.tools import float_compare, float_round
from collections import defaultdict
import logging

from ..utils.utils_public_entity import (
    PUBLIC_ENTITY_RETENTION_TYPES,
    STAMP_BASE_SELECTION,
    check_social_resp_rate,
    check_stamp_rate,
)

_logger = logging.getLogger(__name__)


class AccountMoveRetention(models.Model):
    _inherit = "account.move"

    def _retention_excess_within_currency_precision(self, retention_amount_company_currency):
        """Positive rounding difference (retained - due, in company currency) or None.

        Thin wrapper over `_retention_difference_within_currency_precision` that
        only reports excesses; None for normal, really excessive or short
        retentions and for documents in company currency.
        """
        diff = self._retention_difference_within_currency_precision(
            retention_amount_company_currency
        )
        return diff if diff and diff > 0 else None

    def _retention_rate_date(self):
        """Rate date of the document (the one `invoice_currency_rate` uses)."""
        self.ensure_one()
        return self._get_invoice_currency_rate_date()

    def _retention_to_document_currency(self, amount_company_currency, rounding=True):
        """Convert a company-currency amount to the document currency.

        Single conversion of these rules: `_convert()` at the document date.
        If the rate of that date differs from the one the invoice was posted
        with, `_check_retention_rate_matches_invoice` raises before any rule
        uses this conversion.
        """
        self.ensure_one()
        return self.company_id.currency_id._convert(
            amount_company_currency, self.currency_id, self.company_id,
            self._retention_rate_date(), round=rounding,
        )

    def _check_retention_rate_matches_invoice(self):
        """Raise if the rate of the document date no longer is the invoice's.

        The rounding rules convert with the rate of the document date, while
        the invoice keeps the one it was posted with (`invoice_currency_rate`).
        If that date's rate was edited after posting, the difference cannot be
        told apart from a rounding one, so the user must fix the invoice (or
        the retention) before issuing it.
        """
        self.ensure_one()
        stored_rate = self.invoice_currency_rate
        if not stored_rate or self.currency_id == self.company_id.currency_id:
            return
        current_rate = self.company_id.currency_id._get_conversion_rate(
            self.company_id.currency_id, self.currency_id, self.company_id,
            self._retention_rate_date(),
        )
        if abs(current_rate - stored_rate) > 1e-6 * max(abs(current_rate), abs(stored_rate)):
            raise UserError(
                _(
                    "The rate registered for the currency on the invoice date "
                    "(%(current)s) differs from the rate of invoice %(invoice)s "
                    "(%(stored)s). Correct the invoice or the registered rate for "
                    "that currency so that they match."
                )
                % {
                    "invoice": self.display_name,
                    "stored": round(1 / stored_rate, 4),
                    "current": round(1 / current_rate, 4) if current_rate else 0.0,
                }
            )

    def _retention_closes_document_currency_debt(self, retention_amount_company_currency):
        """True if the retention, converted to the document currency, equals the
        invoice residual at that currency's precision. Always False in company
        currency (strict comparison).
        """
        self.ensure_one()
        if self.currency_id == self.company_id.currency_id:
            return False
        retained = self._retention_to_document_currency(abs(retention_amount_company_currency))
        return float_compare(
            retained, abs(self.amount_residual),
            precision_rounding=self.currency_id.rounding,
        ) == 0

    def _retention_difference_within_currency_precision(self, retention_amount_company_currency):
        """Signed difference (retained - due, in company currency) when it is
        only rounding between currencies, else None.

        Always converts with `_convert()` at the document date. It is rounding
        when either rule holds:

        1. abs(diff) <= `_retention_amount_tolerance()` (it vanishes in the
           document currency).
        2. The retention closes the commercial debt in the document currency
           and abs(diff) <= `_retention_max_accepted_difference()`.

        Positive: the retention exceeds the due amount. Negative: it falls
        short but the invoice is already settled in the document currency.
        Never rounding when the document is in company currency or the company
        currency is not the Venezuelan bolivar.
        """
        self.ensure_one()
        company_currency = self.company_id.currency_id
        diff = retention_amount_company_currency - abs(self.amount_residual_signed)
        if (
            not company_currency.is_venezuelan_bolivar()
            or self.currency_id == company_currency
            or company_currency.is_zero(diff)
        ):
            return None
        self._check_retention_rate_matches_invoice()
        step = company_currency.rounding

        def within(bound):
            # float_compare: the residual subtraction carries float noise.
            return float_compare(abs(diff), bound, precision_rounding=step) <= 0

        if within(self._retention_amount_tolerance()):
            return diff
        if within(self._retention_max_accepted_difference()) and (
            self._retention_closes_document_currency_debt(retention_amount_company_currency)
        ):
            return diff
        return None

    base_currency_is_vef = fields.Boolean(
        compute="_compute_currency_fields",
    )

    apply_islr_retention = fields.Boolean(
        string="Apply ISLR Retention?",
        default=False,
    )

    islr_voucher_number = fields.Char(copy=False)

    iva_voucher_number = fields.Char(copy=False)

    municipal_voucher_number = fields.Char(copy=False)

    stamp_voucher_number = fields.Char(copy=False)

    social_resp_voucher_number = fields.Char(copy=False)

    retention_islr_line_ids = fields.One2many(
        "account.retention.line",
        "move_id",
        string="ISLR Retention Lines",
        domain=[
            "&", 
            ("retention_id.state", "!=", "cancel"),
            "|",
            ("payment_concept_id", "!=", False),
            ("retention_id.type_retention", "=", "islr"),
        ],
    )

    retention_iva_line_ids = fields.One2many(
        "account.retention.line",
        "move_id",
        string="IVA Retention Lines",
        domain=[("retention_id.type_retention", "=", "iva"),
            ("retention_id.state", "!=", "cancel")],
    )

    retention_municipal_line_ids = fields.One2many(
        "account.retention.line",
        "move_id",
        string="Municipal Retention Lines",
        domain=[
            "&", 
            ("retention_id.state", "!=", "cancel"),
            "|",
            ("economic_activity_id", "!=", False),
            ("retention_id.type_retention", "=", "municipal"),
        ],
    )

    retention_stamp_line_ids = fields.One2many(
        "account.retention.line",
        "move_id",
        string="Stamp Tax Retention Lines",
        domain=[
            ("retention_id.type_retention", "=", "stamp"),
            ("retention_id.state", "!=", "cancel"),
        ],
    )

    retention_social_resp_line_ids = fields.One2many(
        "account.retention.line",
        "move_id",
        string="Social Responsibility Retention Lines",
        domain=[
            ("retention_id.type_retention", "=", "social_resp"),
            ("retention_id.state", "!=", "cancel"),
        ],
    )

    # Public entities (customer side): the entity withholds the stamp tax
    # (1x1000) and the social responsibility commitment when it pays.
    applies_stamp_retention = fields.Boolean(
        compute="_compute_applies_public_entity_retentions",
        help="Customer invoice to a public entity that withholds the stamp tax.",
    )
    applies_social_resp_retention = fields.Boolean(
        compute="_compute_applies_public_entity_retentions",
        help="Customer invoice to a public entity that withholds social responsibility.",
    )
    advance_amortized_amount = fields.Monetary(
        string="Amortized Advance",
        currency_field="company_currency_id",
        compute="_compute_advance_amortized_amount",
        store=True,
        readonly=False,
        copy=False,
        help="Part of the contract advance discounted from this invoice. Proposed as the"
        " taxable base times the contract advance percentage of the customer; it cannot"
        " exceed the taxable base.",
    )
    # Last value proposed by _compute_advance_amortized_amount(): when the
    # amount differs from it, the user edited it and it is not recalculated
    # (same approach as technical_price_unit on sale order lines).
    advance_amortized_proposed = fields.Monetary(
        currency_field="company_currency_id",
        copy=False,
    )
    stamp_rate = fields.Float(
        string="Stamp Tax Rate (per thousand)",
        digits=(16, 2),
        compute="_compute_public_entity_retention_rates",
        store=True,
        readonly=False,
        copy=False,
    )
    stamp_base = fields.Selection(
        STAMP_BASE_SELECTION,
        string="Stamp Tax Base",
        compute="_compute_public_entity_retention_rates",
        store=True,
        readonly=False,
        copy=False,
    )
    social_resp_rate = fields.Float(
        string="Social Responsibility Percentage",
        digits=(16, 2),
        compute="_compute_public_entity_retention_rates",
        store=True,
        readonly=False,
        copy=False,
    )

    generate_iva_retention = fields.Boolean(
        string="Generate IVA Retention?",
        default=False,
        copy=False
    )

    is_third_party_retention = fields.Boolean(
        string="Third Party Billing",
        default=False,
        help="Enable to create retentions on behalf of a third-party provider.",
    )

    third_party_iva_retention_count = fields.Integer(
        string="Third Party IVA Retentions",
        compute="_compute_third_party_retention_counts",
    )

    third_party_islr_retention_count = fields.Integer(
        string="Third Party ISLR Retentions",
        compute="_compute_third_party_retention_counts",
    )

    not_edit_municipal_retention_lines = fields.Boolean(
        string="Edit Municipal Retention Lines?",
        compute="_compute_state_retentions_lines",
    )

    not_edit_islr_retention_lines = fields.Boolean(
        string="Edit ISLR Retention Lines?", compute="_compute_state_retentions_lines"
    )

    is_isrl_retention_available = fields.Boolean(
        string="¿Is retention islr Available?", compute="_compute_retention_islr_avalability", store=True,copy=False
    )

    generate_islr_retention = fields.Boolean(
        string="¿Generate ISLR Retention?",
        default=False, copy=False
    )

    count_islr_retention = fields.Integer('count islr retention',compute="compute_count_retentions")
    count_iva_retention = fields.Integer('count iva retention',compute="compute_count_retentions")
    count_municipal_retention = fields.Integer('count iva retention', compute="compute_count_retentions")
    count_stamp_retention = fields.Integer(
        "Count Stamp Tax Retention", compute="compute_count_retentions"
    )
    count_social_resp_retention = fields.Integer(
        "Count Social Responsibility Retention", compute="compute_count_retentions"
    )

    has_emited_islr_retention = fields.Boolean('has emited islr_retention', compute="compute_count_retentions")
    has_emited_municipal_retention = fields.Boolean('has emited municipal retention', compute="compute_count_retentions")
    has_emited_iva_retention = fields.Boolean('has emited iva retention', compute="compute_count_retentions")
    has_emited_stamp_retention = fields.Boolean(
        "Has Emitted Stamp Tax Retention", compute="compute_count_retentions"
    )
    has_emited_social_resp_retention = fields.Boolean(
        "Has Emitted Social Responsibility Retention", compute="compute_count_retentions"
    )

    has_pending_retention_to_cancel = fields.Boolean(
        string="Has Pending Retention To Cancel",
        compute="_compute_has_pending_retention_to_cancel",
    )

    retention_resync_pending = fields.Boolean(
        string="Retention Resync Pending",
        compute="_compute_retention_resync_pending",
        help=(
            "True when this invoice has an emitted retention whose lines or"
            " linked payment no longer match what would be recalculated"
            " from the invoice's current data (e.g. the invoice was reset"
            " to draft, edited and reposted)."
        ),
    )

    def _retention_amount_tolerance(self):
        """Rule 1 bound: largest difference, in company currency, that still
        vanishes in the document currency (below half a cent of it). 0.0 for
        documents in company currency (strict comparison)."""
        self.ensure_one()
        return self._retention_bound(self.currency_id.rounding / 2.0)

    def _retention_max_accepted_difference(self):
        """Rule 2 bound: largest difference, in company currency, accepted as
        rounding when the retention closes the commercial debt (below one full
        cent of the document currency). Enforced by the server in
        `_retention_difference_within_currency_precision`; portals may use it
        as a pre-check."""
        self.ensure_one()
        return self._retention_bound(self.currency_id.rounding)

    def _retention_bound(self, document_amount):
        """`document_amount` converted to company currency at the document date, as
        the largest multiple of the company rounding step STRICTLY below it.
        0.0 in company currency.
        """
        self.ensure_one()
        company_currency = self.company_id.currency_id
        if self.currency_id == company_currency:
            return 0.0
        step = company_currency.rounding
        limit = self.currency_id._convert(
            document_amount, company_currency, self.company_id,
            self._retention_rate_date(), round=False,
        )
        bound = float_round(limit, precision_rounding=step, rounding_method="DOWN")
        if float_compare(bound, limit, precision_rounding=step / 1000.0) >= 0:
            bound -= step
        return max(bound, 0.0)

    @api.depends(
        "move_type",
        "retention_islr_line_ids.retention_id.state",
        "retention_iva_line_ids.retention_id.state",
        "retention_municipal_line_ids.retention_id.state",
    )
    def _compute_has_pending_retention_to_cancel(self):
        for move in self:
            if move.move_type not in ("in_invoice", "in_refund"):
                move.has_pending_retention_to_cancel = False
                continue
            retentions = move._get_all_retentions().filtered(lambda r: r.state != "cancel")
            move.has_pending_retention_to_cancel = bool(retentions)

    @api.depends(
        "state",
        "move_type",
        "invoice_line_ids.tax_ids",
        "invoice_line_ids.product_id",
        "invoice_line_ids.balance",
        "retention_islr_line_ids.invoice_amount",
        "retention_islr_line_ids.retention_amount",
        "retention_islr_line_ids.state",
        "retention_iva_line_ids.invoice_amount",
        "retention_iva_line_ids.retention_amount",
        "retention_iva_line_ids.state",
        "retention_municipal_line_ids.invoice_amount",
        "retention_municipal_line_ids.retention_amount",
        "retention_municipal_line_ids.state",
    )
    def _compute_retention_resync_pending(self):
        for move in self:
            move.retention_resync_pending = bool(move._get_retentions_pending_resync())

    def compute_count_retentions(self):
        
        for rec in self:
            lines = self.env['account.retention.line'].search([('move_id', 'in', rec.ids),("retention_id.state", "!=", "cancel")])
            ret_all = lines.filtered(lambda l: l.move_id.id == rec.id).mapped('retention_id')

            islr = ret_all.filtered(lambda r: r.type_retention == 'islr')
            iva = ret_all.filtered(lambda r: r.type_retention == 'iva')
            muni = ret_all.filtered(lambda r: r.type_retention == 'municipal')
            
            rec.count_islr_retention = len(islr)
            rec.has_emited_islr_retention = any(r.state == 'emitted' for r in islr)
            rec.count_iva_retention = len(iva)
            rec.has_emited_iva_retention = any(r.state == 'emitted' for r in iva)
            rec.count_municipal_retention = len(muni)
            rec.has_emited_municipal_retention = any(r.state == 'emitted' for r in muni)
            stamp = ret_all.filtered(lambda r: r.type_retention == "stamp")
            social_resp = ret_all.filtered(lambda r: r.type_retention == "social_resp")
            rec.count_stamp_retention = len(stamp)
            rec.has_emited_stamp_retention = any(r.state == "emitted" for r in stamp)
            rec.count_social_resp_retention = len(social_resp)
            rec.has_emited_social_resp_retention = any(
                r.state == "emitted" for r in social_resp
            )

    def action_download_retention_voucher(self):
        """Download the PDF voucher of the emitted retentions of one type.

        The type comes from the `retention_type` context key (iva, islr or
        municipal). When the document has several emitted retentions of that
        type, the PDF contains one voucher per retention.
        """
        self.ensure_one()
        retention_type = self.env.context.get("retention_type")
        if retention_type not in ("iva", "islr", "municipal"):
            raise UserError(_("Unknown retention type."))
        retentions = self.env["account.retention"].search([
            ("retention_line_ids.move_id", "=", self.id),
            ("type_retention", "=", retention_type),
            ("state", "=", "emitted"),
        ])
        if not retentions:
            raise UserError(_("There is no emitted retention voucher to download."))
        if retention_type == "municipal":
            pending = retentions.filtered(lambda r: not r.date_emision)
            pending.write({"date_emision": fields.Date.today()})
            pending.flush_recordset(["date_emision"])
        # report_action keeps the caller's active_model (account.move here), and
        # l10n_ve_invoice would read the retention ids as invoices.
        return self.env.ref(
            "l10n_ve_payment_extension.retention_voucher_action"
        ).with_context(
            active_model="account.retention",
            active_id=retentions[:1].id,
            active_ids=retentions.ids,
        ).report_action(retentions, config=False)

    def action_view_retention(self):
        self.ensure_one()
        ret_type = self.env.context.get('retention_type')
        module = "l10n_ve_payment_extension"
        # type -> (lines field, name, form view suffix, list view suffix). Without explicit
        # views Odoo opens the first account.retention form it finds (not
        # necessarily the one of this retention type).
        config = {
            'iva': ('retention_iva_line_ids', _('IVA Retentions'), 'iva', 'iva'),
            'islr': ('retention_islr_line_ids', _('ISLR Retentions'), 'islr', 'islr'),
            'municipal': ('retention_municipal_line_ids', _('Municipal Retentions'), 'municipal', 'municipal'),
            "stamp": (
                "retention_stamp_line_ids",
                _("Stamp Tax (1x1000) Retentions"),
                "public_entity",
                "public_entity",
            ),
            "social_resp": (
                "retention_social_resp_line_ids",
                _("Social Responsibility Retentions"),
                "social_resp",
                "public_entity",
            ),
        }
        if ret_type not in config:
            return
        lines_field, action_name, form_suffix, list_suffix = config[ret_type]
        retentions = self[lines_field].mapped('retention_id')
        if not retentions:
            return

        # Same defaults as the menus, so "New" from the list creates the right type.
        context = {
            'default_type': 'out_invoice' if self.is_sale_document(include_receipts=True) else 'in_invoice',
            'default_type_retention': ret_type,
        }
        form_id = self.env.ref(f"{module}.view_retention_{form_suffix}_form_{module}").id
        if len(retentions) == 1:
            return {
                'name': action_name,
                'type': 'ir.actions.act_window',
                'res_model': 'account.retention',
                'views': [(form_id, 'form')],
                'res_id': retentions.id,
                'context': context,
                'target': 'current',
            }
        list_id = self.env.ref(f"{module}.view_retention_{list_suffix}_list_{module}").id
        return {
            'name': action_name,
            'type': 'ir.actions.act_window',
            'res_model': 'account.retention',
            'views': [(list_id, 'list'), (form_id, 'form')],
            'domain': [('id', 'in', retentions.ids)],
            'context': context,
            'target': 'current',
        }

    @api.depends(
        "invoice_line_ids",
        "invoice_line_ids.product_id",
        "invoice_line_ids.product_id.product_tmpl_id.payment_concept",
    )
    def _compute_retention_islr_avalability(self):
        for record in self:
            record.is_isrl_retention_available = any(
                line.product_id.product_tmpl_id.type == 'service' and 
                line.product_id.product_tmpl_id.payment_concept 
                for line in record.invoice_line_ids
            )

            if not record.is_isrl_retention_available and record.generate_islr_retention:
                record.generate_islr_retention = False

    def _compute_third_party_retention_counts(self):
        Retention = self.env["account.retention"]
        for record in self:
            if record.id and record.is_third_party_retention:
                record.third_party_iva_retention_count = Retention.search_count([
                    ("retention_line_ids.move_id", "=", record.id),
                    ("type_retention", "=", "iva"),
                    ("is_third_party_retention", "=", True),
                ])
                record.third_party_islr_retention_count = Retention.search_count([
                    ("retention_line_ids.move_id", "=", record.id),
                    ("type_retention", "=", "islr"),
                    ("is_third_party_retention", "=", True),
                ])
            else:
                record.third_party_iva_retention_count = 0
                record.third_party_islr_retention_count = 0

    def action_view_third_party_iva_retentions(self):
        self.ensure_one()
        retentions = self.env["account.retention"].search([
            ("retention_line_ids.move_id", "=", self.id),
            ("type_retention", "=", "iva"),
            ("is_third_party_retention", "=", True),
        ])
        if len(retentions) == 0 and self.state != "posted":
            raise UserError(_("You cannot create retentions for a draft or cancelled invoice."))

        iva_form = self.env.ref(
            "l10n_ve_payment_extension.view_retention_iva_form_l10n_ve_payment_extension"
        )
        iva_list = self.env.ref(
            "l10n_ve_payment_extension.view_retention_iva_list_l10n_ve_payment_extension"
        )
        action = {
            "name": _("Third Party IVA Retentions"),
            "type": "ir.actions.act_window",
            "res_model": "account.retention",
            "views": [(iva_list.id, "list"), (iva_form.id, "form")],
            "context": {
                "default_type": "in_invoice",
                "default_type_retention": "iva",
                "default_available_invoice_ids": [Command.set([self.id])],
                "default_retention_line_ids": [Command.create({"move_id": self.id})],
                "default_is_third_party_retention": True,
            },
        }
        if len(retentions) == 0:
            action["views"] = [(iva_form.id, "form")]
        else:
            action["domain"] = [("id", "in", retentions.ids), ("is_third_party_retention", "=", True)]
            
        if self.state != "posted":
            action["context"].update({"create": False, "edit": False})
        return action

    def action_view_third_party_islr_retentions(self):
        self.ensure_one()
        retentions = self.env["account.retention"].search([
            ("retention_line_ids.move_id", "=", self.id),
            ("type_retention", "=", "islr"),
            ("is_third_party_retention", "=", True),
        ])
        if len(retentions) == 0 and self.state != "posted":
            raise UserError(_("You cannot create retentions for a draft or cancelled invoice."))

        islr_form = self.env.ref(
            "l10n_ve_payment_extension.view_retention_islr_form_l10n_ve_payment_extension"
        )
        action = {
            "name": _("Third Party ISLR Retentions"),
            "type": "ir.actions.act_window",
            "res_model": "account.retention",
            "views": [(False, "list"), (islr_form.id, "form")],
            "context": {
                "default_type": "in_invoice",
                "default_type_retention": "islr",
                "default_available_invoice_ids": [Command.set([self.id])],
                "default_retention_line_ids": [Command.create({"move_id": self.id})],
                "default_is_third_party_retention": True,
            },
        }
        if len(retentions) == 0:
            action["views"] = [(islr_form.id, "form")]
        else:
            action["domain"] = [("id", "in", retentions.ids), ("is_third_party_retention", "=", True)]
            
        if self.state != "posted":
            action["context"].update({"create": False, "edit": False})
        return action

    @api.depends(
        "retention_islr_line_ids.state",
        "retention_iva_line_ids.state",
        "retention_municipal_line_ids.state",
    )
    def _compute_state_retentions_lines(self):
        for record in self:
            edit_islr_retention_lines = record.retention_islr_line_ids.filtered(
                lambda l: l.state == "emitted"
            )
            edit_municipal_retention_lines = (
                record.retention_municipal_line_ids.filtered(
                    lambda l: l.state == "emitted"
                )
            )
            record.not_edit_islr_retention_lines = bool(
                edit_islr_retention_lines)
            record.not_edit_municipal_retention_lines = bool(
                edit_municipal_retention_lines
            )

    def _compute_currency_fields(self):
        for retention in self:
            retention.base_currency_is_vef = (
                self.env.company.currency_id.is_venezuelan_bolivar()
            )

    def write(self, vals):
        """
        Override the write method to recalculate municipal retentions if the invoice lines change.
        """
        res = super(AccountMoveRetention, self).write(vals)
        if "invoice_line_ids" in vals:
            for move in self:
                if (
                    move.move_type in ("in_invoice", "in_refund")
                    and move.retention_municipal_line_ids
                ):
                    for line in move.retention_municipal_line_ids:
                        line.onchange_economic_activity_id()
        return res

    def action_post(self):
        """
        Override the action_post method to create the retentions payment.
        """
        res = super().action_post()
        for move in self:
            if (not move.islr_voucher_number and move.generate_islr_retention ):
                # Customer draft retentions carry no number (see below), so
                # islr_voucher_number stays empty: don't create a second draft.
                if move.move_type not in ("out_invoice", "out_refund") or not (
                    move.retention_islr_line_ids.retention_id.filtered(
                        lambda r: r.state != "cancel"
                    )
                ):
                    move.auto_create_islr_retention()

            if (move.generate_iva_retention and not move.iva_voucher_number):
                move._validate_iva_retention()
                if move.move_type in ("out_invoice", "out_refund"):
                    # Customer invoice: the withholding agent is the customer,
                    # who issues the voucher number later. The draft is created
                    # without number (it is not taken from our supplier
                    # sequence) and iva_voucher_number is filled when the user
                    # posts it with the real number. As iva_voucher_number
                    # stays empty, avoid a second draft on a re-post.
                    if not move.retention_iva_line_ids.retention_id.filtered(
                        lambda r: r.state != "cancel"
                    ):
                        move._create_retention("iva")
                else:
                    retention = move._create_retention("iva")
                    if not move.company_id.create_retentions_of_suppliers_in_draft and move.move_type in ['in_invoice']:
                        retention.action_post()
                    move.iva_voucher_number = retention.number

            if move.move_type not in ("in_invoice", "in_refund"):
                continue

            if (
                move.retention_municipal_line_ids
                and not move.municipal_voucher_number
                and move.retention_municipal_line_ids.filtered(
                    lambda l: l.state != "emitted"
                )
            ):
                move._validate_municipal_retention()
                retention = move._create_retention("municipal")
                if not move.company_id.create_retentions_of_suppliers_in_draft and move.move_type in ['in_invoice']:
                    retention.action_post()

            move._resync_retentions()

        return res

    @api.model
    def _check_retention_vs_move(self, islr_retention_lines):
        for line in islr_retention_lines:
            move = line.move_id
            invoice_base = move.tax_totals.get("base_amount", 0.0)
            if line.invoice_amount > invoice_base:
                raise UserError(
                    _(
                        "The taxable base of one of the withholding lines is greater than the taxable base of the invoice"
                    )
                )

    def _validate_iva_retention(self):
        """
        Validate that the company has a journal for IVA supplier retention and that the invoice has
        at least one tax, in order for the IVA retention to be created.
        """

        is_supplier = self.move_type in ['in_invoice', 'in_refund']

        if is_supplier:
            if not self.env.company.iva_supplier_retention_journal_id:
                raise UserError(
                    _("The company must have a journal for IVA supplier retention.")
                )
        else:
            if not self.env.company.iva_customer_retention_journal_id:
                raise UserError(
                    _("The company must have a journal for IVA customer retention.")
                )
            
        if not any(
            self.invoice_line_ids.mapped(
                "tax_ids").filtered(lambda x: x.amount > 0)
        ):
            raise UserError(_("The invoice has no applicable taxes. IVA Retention cannot be generated."))

    def _validate_municipal_retention(self):
        """
        Validate that the company has a journal for municipal supplier retention in order for the
        municipal retention to be created.
        """
        self.ensure_one()
        if not self.env.company.municipal_supplier_retention_journal_id:
            raise UserError(
                _("The company must have a journal for municipal supplier retention.")
            )


    def _get_retention_journals(self, is_supplier):
        if is_supplier:
            return {
                "iva": self.env.company.iva_supplier_retention_journal_id,
                "municipal": self.env.company.municipal_supplier_retention_journal_id,
            }
        else:
            return {
                "iva": self.env.company.iva_customer_retention_journal_id,
                "municipal": self.env.company.municipal_customer_retention_journal_id,
            }


    def _prepare_retention_vals(self, type_retention, payment=False):
        invoice_date = self.invoice_date_display or self.invoice_date
        today = fields.Date.context_today(self)
        date_accounting = max(self.date, invoice_date) if invoice_date else self.date
        retention_vals = {
            "date_accounting": min(date_accounting, today),
            "date": self.date,
            "type_retention": type_retention,
            "type": self.move_type, 
            "partner_id": self.partner_id.id,
        }
    
        # Validamos si existe el payment para agregarlo a los IDs de relación
        if payment:
            retention_vals["payment_ids"] = [Command.link(payment.id)]
    
        if type_retention == "iva":
            # Pasamos payment solo si existe, de lo contrario pasamos None o False según espere el método
            retention_lines_data = self.env["account.retention"].compute_retention_lines_data(self, payment or False)
            retention_vals["retention_line_ids"] = [
                Command.create(line) for line in retention_lines_data
            ]
        elif type_retention == "islr":
            retention_vals["retention_line_ids"] = self.retention_islr_line_ids.filtered(
                lambda rl: rl.state != "cancel"
            ).ids
        else:
            retention_vals["retention_line_ids"] = self.retention_municipal_line_ids.filtered(
                lambda rl: rl.state != "cancel"
            ).ids
    
        return retention_vals
    
    def _get_iva_withholding_partner(self, partner=None):
        """Partner whose withholding type gives the IVA percentage.

        When the company is withheld (sale: out_invoice, out_refund, out_receipt)
        the percentage is the one of the company (company.partner_id, set from
        its "condition_withholding_id"), not the one of the customer. When the
        company withholds (purchase) it is the one of the contact, or the one of
        its company if the contact belongs to one (it has no fiscal data of its
        own). `partner` replaces the invoice partner (third-party billing)."""
        self.ensure_one()
        if self.move_type in ("out_invoice", "out_refund", "out_receipt"):
            return self.company_id.partner_id
        return (partner or self.partner_id)._get_retention_partner()

    @api.model
    def _create_retention(self, type_retention):
        
        self.ensure_one()

        if (
            type_retention == "iva"
            and not self._get_iva_withholding_partner().withholding_type_id
        ):
            raise UserError(_("The partner has no withholding type."))

        retention_vals = self._prepare_retention_vals(type_retention, False)
        retention = self.env["account.retention"].create(retention_vals)
        return retention

    def action_register_payment(self):
        """
        Override the action_register_payment method to send the is_out_invoice context to the
        payment wizard.

        This is used to know if the invoice is an outgoing invoice, in order to know if the
        option to create a retention should be displayed in the payment wizard.
        """
        res = super().action_register_payment()
        res["context"]["default_is_out_invoice"] = any(
            self.filtered(lambda i: i.move_type in (
                "out_invoice", "out_refund"))
        )
        return res

    @api.depends("move_type", "line_ids.amount_residual")
    def _compute_payments_widget_reconciled_info(self):
        res = super()._compute_payments_widget_reconciled_info()
        for record in self:
            if not record.invoice_payments_widget:
                continue

            for payment in record.invoice_payments_widget.get("content"):
                if not payment.get("account_payment_id", False):
                    payment["is_retention"] = False
                    continue
                payment_id = self.env["account.payment"].browse(
                    payment["account_payment_id"]
                )
                payment["is_retention"] = payment_id.is_retention

        return res

    @api.model
    def validate_payment(self, payment):
        """This function is used to not add withholding in the calculation of the last payment date"""
        if payment.get("is_retention", False):
            return False
        return True

    @api.model
    def _compute_rate_for_documents(self, documents):
        res = super()._compute_rate_for_documents(documents)
        for move in documents:
            if move.origin_payment_id.is_retention:
                move.foreign_rate = move.origin_payment_id.foreign_rate
                move.foreign_inverse_rate = move.origin_payment_id.foreign_rate
        return res
        
    def action_create_islr_from_invoice(self):

        if len(self) > 1:
            return self._action_create_multi_islr_retention()
        self.ensure_one()
    
        for record in self:
            retentions = record.validate_islr()

            if retentions:
                if len(retentions) == 1:
                    return {
                        'name': _('ISLR Retention'),
                        'type': 'ir.actions.act_window',
                        'res_model': 'account.retention',
                        'view_mode': 'form',
                        'res_id': retentions.id,
                        'target': 'current',
                    }
                else:
                    return {
                        'name': _('ISLR Retention'),
                        'type': 'ir.actions.act_window',
                        'res_model': 'account.retention',
                        'view_mode': 'list,form',
                        'domain': [('id', 'in', retentions.ids)],
                        'target': 'current',
                    }
            
            payment_concepts = self._get_payment_concepts_from_invoice()
                        
            if record.move_type in ['in_invoice', 'in_refund']:
                xml_action_id = 'l10n_ve_payment_extension.action_retention_islr_supplier'
            elif record.move_type in ['out_invoice', 'out_refund']:
                xml_action_id = 'l10n_ve_payment_extension.action_retention_islr_client'
            else:
                raise UserError(_("This action is only valid for customer or vendor invoices."))


            action = self.env.ref(xml_action_id).read()[0]
            ctx = safe_eval(action.get('context', '{}'))
            ctx.update({
                'default_partner_id': record.partner_id.id,
                'default_invoice_id': record.id,
                'default_date_accounting': fields.Date.context_today(self),
                'default_type': record.move_type,
                'default_type_retention': 'islr',
                'default_islr_lines': payment_concepts,
            })

            action['context'] = ctx
            action['views'] = [(self.env.ref('l10n_ve_payment_extension.view_retention_islr_form_l10n_ve_payment_extension').id, 'form')]
            action['view_mode'] = 'form'
            action['target'] = 'current'
            
            return action
    
    def _get_payment_concepts_from_invoice(self):

        for rec in self:
            payment_concepts = []

            valid_lines = rec.invoice_line_ids.filtered(
                lambda l: l.product_id.product_tmpl_id.type == 'service' and 
                        l.product_id.product_tmpl_id.payment_concept
            )
            use_price_unit = len(valid_lines) > 1

            for line in rec.invoice_line_ids:
                if line.product_id.product_tmpl_id.type == 'service' and bool(line.product_id.product_tmpl_id.payment_concept):
                    product_tmpl = line.product_id.product_tmpl_id
                    if product_tmpl.type == 'service' and product_tmpl.payment_concept:

                        concept_id = product_tmpl.payment_concept.id

                        # Task #82491 asks specifically for a supplier-side
                        # setting ("retención de ISLR Proveedores"); it must
                        # not silently change the base of client ISLR
                        # retentions, which nobody requested.
                        is_supplier_invoice = rec.move_type in ("in_invoice", "in_refund", "in_debit")
                        use_service_subtotal = use_price_unit or (
                            is_supplier_invoice
                            and self.env.company.islr_prioritize_product_subtotal_base
                        )

                        base_amount = (
                            abs(line.balance)
                            if use_service_subtotal
                            else abs(line.move_id.tax_totals["base_amount"])
                        )
                        payment_concepts.append((
                            concept_id,
                            base_amount,
                            line.id, 
                        ))
            return payment_concepts
        
    def auto_create_islr_retention(self):
        for rec in self:

            if not self.env.company.islr_supplier_retention_journal_id:
                raise UserError(
                    _("The company must have a journal for ISLR supplier retention.")
                )
            
            if not rec.partner_id._get_retention_partner().type_person_id:
                raise UserError(_("The partner must have a type of person"))
        
            payment_concepts = rec._get_payment_concepts_from_invoice()

            invoice_date = rec.invoice_date_display or rec.invoice_date
            today = fields.Date.context_today(rec)
            date_accounting = max(today, invoice_date) if invoice_date else today
            vals = {
                'partner_id': rec.partner_id.id,
                'date_accounting': min(date_accounting, today),
                'type_retention': 'islr',
            }
            ctx = {
                'default_type': rec.move_type,
                'default_invoice_id': rec.id,
                'default_islr_lines': payment_concepts,
            }
            
            is_supplier = rec.move_type in ("in_invoice", "in_refund")
            if is_supplier:
                ctx["skip_retention_sequence"] = True
            retention = self.env['account.retention'].with_context(ctx).create(vals)
            if is_supplier:
                retention = rec._discard_zero_islr_lines(retention)
                if not retention:
                    continue
                retention._set_sequence()
            if not rec.company_id.create_retentions_of_suppliers_in_draft and rec.move_type in ['in_invoice']:
                retention.action_post()
            rec.islr_voucher_number = retention.number

    def _discard_zero_islr_lines(self, retention):
        """Remove the lines the subtrahend leaves with nothing to withhold,
        which would otherwise block the confirmation of the bill. A zero with
        any other cause (e.g. a concept without rate for the type of person)
        is kept, so the confirmation still reports it.

        When no line is left, a retention that already has a voucher number is
        cancelled and a new one is deleted; an empty recordset is returned. The
        bill keeps "Generate ISLR Retention?" checked, since nobody cancelled the
        retention by hand: a later repost with something to withhold creates it.

        The records were just created by the system, so they are removed with
        sudo: the user confirming the bill may not have delete rights."""
        self.ensure_one()
        currency = self.company_currency_id
        lines = retention.retention_line_ids
        zero_lines = lines.filtered(
            lambda line: currency.is_zero(line.retention_amount)
            and not currency.is_zero(
                line.invoice_amount
                * (line.related_percentage_tax_base / 100.0)
                * (line.related_percentage_fees / 100.0)
            )
        )
        if not zero_lines:
            return retention
        moves_without_retention = zero_lines.move_id - (lines - zero_lines).move_id
        if zero_lines != lines:
            # The payment is shared with the lines that stay, and deleting a
            # line deletes its payment.
            zero_lines.write({"payment_id": False})
            zero_lines.sudo().unlink()
        elif retention.number:
            retention.with_context(keep_retention_generation=True).action_cancel()
            retention = self.env["account.retention"]
        else:
            retention.sudo().unlink()
            retention = self.env["account.retention"]
        for move in moves_without_retention:
            move.message_post(
                body=_(
                    "No ISLR retention was created: the subtrahend is greater than or equal"
                    " to the calculated retention."
                )
            )
        return retention

    def _action_create_multi_islr_retention(self):
        
        line_values = []
        
        for move in self:
            line_values.append((0, 0, {
                'move_id': move.id,
            }))

        wizard = self.env['batch.retentions.wizard'].create({
            'type_retention': 'islr',
            'line_ids': line_values
        })
        
        return {
            'name': _('Generate ISLR Retention'),
            'type': 'ir.actions.act_window',
            'res_model': 'batch.retentions.wizard', 
            'res_id': wizard.id,
            'view_mode': 'form',
            'target': 'new'
            
        }

    
    def validate_islr(self):
        all_retention_lines = self.env['account.retention.line'].search([
            ('move_id', 'in', self.ids),
            ('retention_id.type_retention', '=', 'islr'),
            ('retention_id.state', "!=", "cancel")
        ])

        availables_retention = self.env['account.retention']

        for record in self:
            if record.state != 'posted':
                raise UserError(_(
                    "Invoice %s must be in 'Posted' state to generate a retention."
                ) % record.name)
            
            
            if not any(l.product_id.payment_concept for l in record.invoice_line_ids):
                raise UserError(_(
                    "No services with a configured 'Payment Concept' were found in the lines of invoice %s."
                ) % record.name)
            
            target = False
            if record.move_type == 'out_invoice':
                target = record.company_id.partner_id
                if not target:
                    raise UserError(_("No company partner associated with this invoice."))
                if not target.type_person_id:
                    raise UserError(_(
                        "The Company '%s' does not have an ISLR 'Type of Person' configured."
                    ) % target.name)
            else:
                target = record.partner_id
                if not target:
                    raise UserError(_("No partner/vendor associated with this invoice."))
                target = target._get_retention_partner()
                if not target.type_person_id:
                    raise UserError(_(
                        "The Partner/Vendor '%s' does not have an ISLR 'Type of Person' configured."
                    ) % target.name)

            retentions = all_retention_lines.filtered(lambda l: l.move_id.id == record.id)
            
            if any(l.retention_id.state == 'emitted' for l in retentions):
                raise UserError(_(
                    "Invoice %s already has a posted ISLR retention. You cannot create another one."
                ) % record.name)
            
            availables_retention |= retentions.filtered(lambda l: l.state == 'draft').mapped('retention_id')

            
                
        return availables_retention
    
    def js_remove_outstanding_partial(self, partial_id):
        self.ensure_one()

        partial = self.env["account.partial.reconcile"].browse(partial_id)
        partial_move_id = next((m for m in (partial.credit_move_id.move_id, partial.debit_move_id.move_id) if m.origin_payment_id or m.origin_payment_advanced_payment_id), None)

        payment_id = False
        if partial_move_id:
            payment_id = partial_move_id.origin_payment_id or partial_move_id.origin_payment_advanced_payment_id
      
        if payment_id and payment_id.is_retention:
            raise UserError(_(
                "You cannot unreconcile a payment that is linked to a retention. "
                "Please cancel the retention document if you want to unreconcile this payment."
            ))
        
        return super().js_remove_outstanding_partial(partial.id)
    

    def button_draft(self):
        if self.env.context.get('bypass_retention_lock'):
            return super().button_draft()
        
        for payment in self:
            
            if payment.origin_payment_id and payment.origin_payment_id.is_retention and payment.origin_payment_id.state != 'cancel':
                raise UserError(_(
                    "You cannot cancel this payment because it is a retention linked to voucher %s. "
                    "You must void or cancel the retention document first."
                ) % payment.origin_payment_id.retention_id.display_name)

        for move in self.filtered(lambda m: m.move_type in ("in_invoice", "in_refund")):
            move._check_retention_paid_lock()

            retentions = move._get_all_retentions().filtered(lambda r: r.state != "cancel")

            move._draft_retentions_for_resync(retentions)

        return super().button_draft()
    

    def button_cancel(self):
        for move in self.filtered(lambda m: m.move_type in ("in_invoice", "in_refund")):
            # Same guard as button_draft(): both flows dismantle the
            # invoice's retentions, so a real payment applied blocks both
            # (only when the invoice has emitted/mid-resync retentions).
            move._check_retention_paid_lock()

            # Cancel the invoice's non-cancelled retentions explicitly,
            # while the invoice is still posted - account.retention.write()
            # requires the invoices of a third-party retention to be
            # posted, so this must happen before super() moves the
            # invoice to 'cancel'.
            retentions = move._get_all_retentions().filtered(lambda r: r.state != "cancel")
            if retentions:
                retentions.action_cancel()

        for move in self.filtered(lambda m: m.move_type == "out_invoice"):
            # Stamp tax / social responsibility vouchers of a public entity:
            # the core cancel only unreconciles them, leaving the voucher
            # emitted, its payment open against the receivable and the
            # voucher number on the invoice. Same guard and order as for
            # vendor bills (cancel while the invoice is still posted).
            retentions = move._get_all_retentions().filtered(
                lambda r: r.type_retention in PUBLIC_ENTITY_RETENTION_TYPES
                and r.state != "cancel"
            )
            if retentions:
                move._check_retention_paid_lock(retentions)
                retentions.action_cancel()

        return super().button_cancel()

    def _draft_retentions_for_resync(self, retentions):
        """
        Validates and drafts `retentions` (this invoice's non-cancelled
        retentions) in preparation for a resync, without clearing their
        voucher number - the invoice may be reposted/recalculated right
        after and the number must still match what was already reported/
        printed (see _resync_retentions()/action_recalculate_retentions()).

        Shared by button_draft() (paso 2, which also drafts the invoice
        itself afterwards) and action_recalculate_retentions() (paso 5,
        which keeps the invoice posted) so the same validations
        (single-invoice grouping, fiscal/tax lock dates) apply to both
        entry points.
        """
        self.ensure_one()
        for retention in retentions:
            invoices = retention.retention_line_ids.mapped("move_id")
            if len(invoices) > 1:
                raise UserError(_(
                    "Invoice %(invoice)s cannot be modified: retention"
                    " %(retention)s groups several invoices (%(invoices)s)."
                    " Cancel retention %(retention)s manually first."
                ) % {
                    "invoice": self.display_name,
                    "retention": retention.display_name,
                    "invoices": ", ".join(invoices.mapped("display_name")),
                })

            # Proactively check the retention's own accounting date
            # against the fiscal/tax lock dates - same checks
            # account.move._check_fiscal_lock_dates() runs on post - so
            # the generic core error doesn't surface later with no
            # context about which retention/invoice caused it.
            lock_violations = retention.company_id._get_lock_date_violations(
                retention.date_accounting,
                fiscalyear=True,
                sale=False,
                purchase=True,
                tax=True,
                hard=True,
            )
            if lock_violations:
                raise UserError(_(
                    "Invoice %(invoice)s cannot be modified: retention"
                    " %(retention)s's accounting date (%(date)s) falls within a"
                    " locked period (%(locks)s)."
                ) % {
                    "invoice": self.display_name,
                    "retention": retention.display_name,
                    "date": retention.date_accounting,
                    "locks": retention.company_id._format_lock_dates(lock_violations),
                })

            retention.with_context(bypass_retention_lock=True).action_draft()

    def _get_all_retentions(self):
        """Retention vouchers (any type, any state) this invoice belongs to."""
        self.ensure_one()
        return (
            self.retention_islr_line_ids
            | self.retention_iva_line_ids
            | self.retention_municipal_line_ids
            | self.retention_stamp_line_ids
            | self.retention_social_resp_line_ids
        ).mapped("retention_id")

    def _check_retention_paid_lock(self, retentions=None):
        """
        Shared guard for button_draft(), button_cancel() and
        action_recalculate_retentions(): once an invoice that has retentions
        to desmontar has a REAL payment applied - anything other than its
        own retention's payment, which is reconciled against it as a side
        effect of emitting the retention itself, not an external payment -
        those retentions can no longer be safely desmontadas/reconstruidas.
        Retentions that count are the emitted ones and the ones caught
        mid-resync (draft with payment_ids, see _get_retentions_pending_resync);
        a draft retention without payments has nothing to rebuild, and an
        invoice without retentions is never blocked by a plain payment.
        Evaluated before anything is desmontado, since the reconciliation
        state no longer reflects the original one afterwards. Using
        payment_state in ("paid", "in_payment") here would also block the
        common case where the retention's own payment is the only thing
        reconciled against the invoice - that case is safe to resync.
        `retentions` limits the check to those vouchers (default: all of the
        invoice's).
        """
        self.ensure_one()
        if retentions is None:
            retentions = self._get_all_retentions()
        retentions = retentions.filtered(
            lambda r: r.state == "emitted" or (r.state == "draft" and r.payment_ids)
        )
        if not retentions:
            return
        real_payments = self._get_reconciled_payments().filtered(
            lambda p: not p.is_retention
        )
        if real_payments:
            raise UserError(_(
                "Invoice %s cannot be modified: it has a real payment applied."
            ) % self.display_name)

    def _resync_retentions(self):
        """
        For each retention of this invoice caught mid-resync (state ==
        'draft' and payment_ids - a retention never has payment_ids in
        draft for a vendor bill unless it already went through
        action_post() once, see button_draft()/
        action_recalculate_retentions()), either cancels it (if the
        invoice no longer backs it) or rebuilds its lines/amount and
        re-emits it against the invoice's current data.
        """
        self.ensure_one()
        retentions = self._get_retentions_pending_resync().filtered(
            lambda r: r.state == "draft" and r.payment_ids
        )
        for retention in retentions:
            self._resync_retention(retention)

    def _retention_still_applies(self, retention):
        """
        Whether `retention` is still backed by a tax/concept on this
        invoice's CURRENT data - shared by _resync_retention() (which
        cancels the retention when this is False) and
        _retention_out_of_sync() (which flags it as needing attention
        either way: _resync_retention() will cancel or rebuild it).
        """
        self.ensure_one()
        if retention.type_retention == "iva":
            return any(
                self.invoice_line_ids.filtered(lambda l: l.tax_ids and l.tax_ids[0].amount > 0)
            )
        elif retention.type_retention == "islr":
            return self.is_isrl_retention_available
        else:
            return bool(
                retention.retention_line_ids.filtered(lambda l: l.move_id == self)
            )

    def _resync_retention(self, retention):
        """
        Rebuilds a single draft-by-resync retention (state == 'draft' and
        payment_ids) against this invoice's current data, or cancels it if
        the invoice no longer carries the tax/concept that justified it.
        Reused by _resync_retentions() (action_post()'s paso 3) and by
        action_recalculate_retentions() (paso 5's button), both of which
        bring the retention to this same state first.
        """
        self.ensure_one()
        retention = retention.with_context(bypass_retention_lock=True)
        payment = retention.payment_ids[:1]

        if not self._retention_still_applies(retention):
            retention.action_cancel()
            return

        if retention.type_retention in ("iva", "islr"):
            lines_of_move = retention.retention_line_ids.filtered(lambda l: l.move_id == self)
            # account.retention.line.unlink() cascades to delete the
            # linked payment, which is the SAME payment used by the other
            # lines of this invoice inside the retention - clear it first.
            lines_of_move.write({"payment_id": False})
            lines_of_move.unlink()

            if retention.type_retention == "iva":
                new_lines_data = self.env["account.retention"].compute_retention_lines_data(self, payment)
            else:
                new_lines_data = [
                    self.env["account.retention"]._prepare_islr_line_vals(
                        self, concept_id, base_amount, self.move_type, payment=payment
                    )
                    for concept_id, base_amount, _invoice_line_id in self._get_payment_concepts_from_invoice()
                ]

            retention.write({
                "retention_line_ids": [Command.create(vals) for vals in new_lines_data],
            })

            if (
                retention.type_retention == "islr"
                and self.move_type in ("in_invoice", "in_refund")
                and not self._discard_zero_islr_lines(retention)
            ):
                return
        else:
            # Municipal lines are not regenerated: they are refreshed in
            # place with the same onchanges account.move.write() runs, but
            # unconditionally, since write() only runs them when
            # invoice_line_ids comes in its vals.
            lines_of_move = retention.retention_line_ids.filtered(lambda l: l.move_id == self)
            lines_of_move.write({
                "invoice_amount": self.tax_totals["base_amount"],
                "foreign_invoice_amount": self.tax_totals["base_amount_foreign_currency"],
            })
            lines_of_move.onchange_economic_activity_id()
            lines_of_move.onchange_municipal_invoice_amount()

        max_invoice_date = retention._get_max_invoice_date()
        if max_invoice_date and retention.date_accounting < max_invoice_date:
            vals = {"date_accounting": max_invoice_date}
            if retention.date and retention.date < max_invoice_date:
                vals["date"] = max_invoice_date
            retention.write(vals)

        if payment:
            payment.with_context(bypass_retention_lock=True).compute_retention_amount_from_retention_lines()

        retention.action_post()

        if retention.state != "emitted":
            raise UserError(_(
                "Could not re-emit retention %(retention)s for invoice %(invoice)s after"
                " recalculating it against its current data - open the retention for"
                " details."
            ) % {"retention": retention.display_name, "invoice": self.display_name})

    def _retention_lines_amounts_differ(self, lines_of_move, fresh_amounts, currency):
        """
        Compares this invoice's recorded retention.line amounts (for one
        retention) against freshly recomputed data, in the company
        currency only - comparing against move.tax_totals['base_amount']
        directly would give false positives with multiple IVA aliquots or
        several ISLR concepts, and would never detect anything for
        Municipal (whose base isn't derived from tax_totals at all).

        The foreign currency amounts are deliberately NOT compared: the
        generators used to recompute the data of ISLR only return the base
        in the company currency, and the foreign amounts stored in ISLR
        lines are empty when the line is created by the automatic flow, so
        comparing them flagged every freshly emitted ISLR retention.

        `fresh_amounts` is an iterable of company currency amounts, one per
        freshly (re)computed line.
        """
        total_invoice_amount = sum(lines_of_move.mapped("invoice_amount"))
        fresh_invoice_amount = sum(fresh_amounts)
        return float_compare(
            total_invoice_amount, fresh_invoice_amount, precision_rounding=currency.rounding
        ) != 0

    def _retention_out_of_sync(self, retention):
        """
        Whether an EMITTED `retention` no longer matches this invoice's
        CURRENT data: either it's no longer backed by a tax/concept (would
        be cancelled by _resync_retention()) or its declared amounts
        (lines and/or linked payment) no longer match what would be
        recalculated (would be rebuilt). Used only by
        _get_retentions_pending_resync() - _resync_retention() re-derives
        applicability itself (via _retention_still_applies()) when it
        actually acts, instead of trusting this read-only snapshot.
        """
        self.ensure_one()
        lines_of_move = retention.retention_line_ids.filtered(lambda l: l.move_id == self)
        if not lines_of_move:
            return False

        if not self._retention_still_applies(retention):
            return True

        currency = self.company_id.currency_id

        if retention.type_retention == "iva":
            try:
                fresh_lines_data = self.env["account.retention"].compute_retention_lines_data(self)
            except (UserError, AttributeError):
                # compute_retention_lines_data() would raise (even
                # AttributeError, not just UserError) on an invoice
                # without tax - treat that as out of sync instead of
                # letting it blow up the form's compute. In practice this
                # shouldn't happen here: _retention_still_applies() above
                # already catches "no tax" via "still_applies".
                return True
            fresh_amounts = [d.get("invoice_amount", 0.0) for d in fresh_lines_data]
            if self._retention_lines_amounts_differ(lines_of_move, fresh_amounts, currency):
                return True

        elif retention.type_retention == "islr":
            fresh_amounts = [
                base_amount
                for _concept_id, base_amount, _invoice_line_id in self._get_payment_concepts_from_invoice()
            ]
            if self._retention_lines_amounts_differ(lines_of_move, fresh_amounts, currency):
                return True

        elif retention.type_retention == "municipal":
            # Same base the municipal lines take from the invoice in
            # onchange_economic_activity_id(): checked here independently
            # of write() (which only syncs them when invoice_line_ids
            # comes in its vals), so a line edited by any other path is
            # detected too.
            base_amount = self.tax_totals["base_amount"]
            fresh_amounts = [base_amount] * len(lines_of_move)
            if self._retention_lines_amounts_differ(lines_of_move, fresh_amounts, currency):
                return True

        # The linked payment amount is checked below, for all three types.

        payment = retention.payment_ids[:1]
        if payment:
            declared_total = sum(lines_of_move.mapped("retention_amount"))
            if float_compare(
                payment.amount, declared_total, precision_rounding=currency.rounding
            ) != 0:
                return True

        return False

    def _get_retentions_pending_resync(self):
        """
        Single source of truth for "this retention needs attention",
        combining the two states that used to be detected independently:
        a retention mid-resync (drafted by button_draft()/
        action_recalculate_retentions() on a previous pass, waiting to be
        rebuilt/re-emitted or cancelled - see _resync_retentions()), and
        an emitted retention that no longer matches this invoice's
        current data (drives retention_resync_pending, the warning
        banner/button, and what action_recalculate_retentions() drafts).
        """
        self.ensure_one()
        all_retentions = self._get_all_retentions()

        mid_resync = all_retentions.filtered(lambda r: r.state == "draft" and r.payment_ids)

        out_of_sync = self.env["account.retention"]
        if self.state == "posted" and self.move_type in ("in_invoice", "in_refund"):
            emitted = all_retentions.filtered(lambda r: r.state == "emitted")
            out_of_sync = emitted.filtered(self._retention_out_of_sync)

        return mid_resync | out_of_sync

    def action_recalculate_retentions(self):
        """
        "Recalcular retenciones" button: blocked if the invoice has a real
        payment applied, then desmonta (draft, without touching the
        invoice itself) exactly the retentions pending resync, and
        rebuilds/re-emits or cancels them against the invoice's current
        data - same logic _resync_retentions() runs after a repost.
        """
        self.ensure_one()
        self._check_retention_paid_lock()

        retentions = self._get_retentions_pending_resync()
        if not retentions:
            return

        self._draft_retentions_for_resync(retentions)
        self._resync_retentions()

    # ------------------------------------------------------------------
    # Public entity retentions: stamp tax (1x1000) and social
    # responsibility commitment, withheld by the customer when it pays.
    # ------------------------------------------------------------------

    def _get_public_entity_partner(self):
        """Contact whose public entity configuration applies to the invoice."""
        self.ensure_one()
        return self.partner_id.commercial_partner_id

    @api.depends(
        "move_type",
        "partner_id.commercial_partner_id.is_public_entity",
        "partner_id.commercial_partner_id.is_stamp_agent",
        "partner_id.commercial_partner_id.withholds_social_resp",
    )
    def _compute_applies_public_entity_retentions(self):
        for move in self:
            partner = move.partner_id.commercial_partner_id
            is_entity_sale = move.move_type == "out_invoice" and partner.is_public_entity
            move.applies_stamp_retention = is_entity_sale and partner.is_stamp_agent
            move.applies_social_resp_retention = (
                is_entity_sale and partner.withholds_social_resp
            )

    @api.depends("move_type", "partner_id")
    def _compute_public_entity_retention_rates(self):
        """Take the rates of the customer when it is chosen. They are a copy:
        changing the contact later does not change invoices already made."""
        for move in self:
            partner = move.partner_id.commercial_partner_id
            is_entity_sale = move.move_type == "out_invoice" and partner.is_public_entity
            applies_stamp = is_entity_sale and partner.is_stamp_agent
            applies_social_resp = is_entity_sale and partner.withholds_social_resp
            move.stamp_rate = partner.stamp_rate if applies_stamp else 0.0
            move.stamp_base = partner.stamp_base if applies_stamp else False
            move.social_resp_rate = partner.social_resp_rate if applies_social_resp else 0.0

    @api.depends(
        "move_type",
        "partner_id",
        "invoice_line_ids.balance",
        "invoice_line_ids.tax_ids",
    )
    def _compute_advance_amortized_amount(self):
        """Taxable base times the contract advance percentage of the customer.

        Only proposed while the invoice is a draft: once posted the value
        stays as it is. A value edited by hand (different from the last
        proposal) is kept when the lines change."""
        for move in self:
            if move.state == "posted":
                move.advance_amortized_amount = move.advance_amortized_amount
                continue
            partner = move.partner_id.commercial_partner_id
            if (
                move.move_type != "out_invoice"
                or not partner.is_public_entity
                or not partner.contract_advance_percentage
            ):
                move.advance_amortized_amount = 0.0
                move.advance_amortized_proposed = 0.0
                continue
            currency = move.company_currency_id
            if currency.compare_amounts(
                move.advance_amortized_amount, move.advance_amortized_proposed
            ):
                continue
            base = move._get_public_entity_taxable_base()[0]
            proposed = currency.round(base * partner.contract_advance_percentage / 100)
            move.advance_amortized_amount = proposed
            move.advance_amortized_proposed = proposed

    def _get_public_entity_taxable_base(self):
        """(company currency, foreign currency) taxable base: subtotal of the
        invoice lines with a tax rate greater than zero. Exempt lines are
        not part of it."""
        self.ensure_one()
        lines = self.invoice_line_ids.filtered(
            lambda l: l.display_type == "product"
            and any(tax.amount > 0 for tax in l.tax_ids)
        )
        return (
            abs(sum(lines.mapped("balance"))),
            abs(sum(lines.mapped("foreign_subtotal"))),
        )

    @api.constrains("stamp_rate", "social_resp_rate", "advance_amortized_amount")
    def _check_public_entity_retention_values(self):
        """Same limits as the company and the contact. A rate left at zero
        means the one of the contact is used."""
        for move in self.filtered(lambda m: m.move_type == "out_invoice"):
            where = _("Invoice %s", move.display_name)
            if move.stamp_rate:
                check_stamp_rate(move.stamp_rate, where)
            if move.social_resp_rate:
                check_social_resp_rate(move.social_resp_rate, where)
            if not move.advance_amortized_amount:
                continue
            base = move._get_public_entity_taxable_base()[0]
            currency = move.company_currency_id
            if currency.compare_amounts(move.advance_amortized_amount, 0.0) < 0 or (
                currency.compare_amounts(move.advance_amortized_amount, base) > 0
            ):
                raise ValidationError(
                    _(
                        "%(where)s: the amortized advance must be between 0 and the"
                        " taxable base of the invoice (%(base)s).",
                        where=where,
                        base=base,
                    )
                )

    def _get_public_entity_retention_line_vals(self, type_retention):
        """Values of the retention line of this invoice for a public entity
        retention, calculated per invoice and rounded to the currency:

        - stamp tax: round(base x rate / 1000), where the base is chosen
          among taxable base minus amortized advance, amortized advance,
          taxable base or invoice total;
        - social responsibility: round(taxable base x percentage / 100).

        The rate is the one of the invoice, or the one of the contact, or
        the company default, in that order."""
        self.ensure_one()
        if type_retention not in PUBLIC_ENTITY_RETENTION_TYPES:
            raise UserError(_("Unknown retention type."))
        partner = self._get_public_entity_partner()
        company = self.company_id
        currency = self.company_currency_id
        foreign_currency = company.foreign_currency_id
        base, foreign_base = self._get_public_entity_taxable_base()
        advance = self.advance_amortized_amount
        foreign_advance = foreign_base * advance / base if base else 0.0
        total = abs(self.amount_total_signed)
        foreign_total = self.tax_totals.get("total_amount_foreign_currency", 0.0)

        if type_retention == "stamp":
            rate = self.stamp_rate or partner.stamp_rate or company.stamp_default_rate
            base_option = (
                self.stamp_base or partner.stamp_base or company.stamp_default_base
            )
            amount, foreign_amount = {
                "base_minus_advance": (base - advance, foreign_base - foreign_advance),
                "advance": (advance, foreign_advance),
                "base": (base, foreign_base),
                "total": (total, foreign_total),
            }[base_option]
            name = _("Stamp Tax (1x1000) Retention")
        else:
            rate = (
                self.social_resp_rate
                or partner.social_resp_rate
                or company.social_resp_default_rate
            )
            amount, foreign_amount = base, foreign_base
            name = _("Social Responsibility Retention")

        divisor = self.env["account.retention.line"]._public_entity_rate_divisor(
            type_retention
        )
        amount = currency.round(amount)
        foreign_amount = (
            foreign_currency.round(foreign_amount) if foreign_currency else foreign_amount
        )
        foreign_retention = foreign_amount * rate / divisor
        retention_amount = currency.round(amount * rate / divisor)
        if not currency.is_venezuelan_bolivar() and foreign_currency:
            # The entity withholds in bolivars: the bolivar amount, rounded,
            # is the one of its voucher, and the company currency amount is
            # its counter-value at the invoice rate.
            foreign_retention = foreign_currency.round(foreign_retention)
            retention_amount = currency.round(foreign_retention * self.foreign_rate)
        return {
            "name": name,
            "move_id": self.id,
            "invoice_type": self.move_type,
            "aliquot": rate,
            "taxable_base_amount": base,
            "advance_amount": advance,
            "invoice_amount": amount,
            "foreign_invoice_amount": foreign_amount,
            "invoice_total": total,
            "foreign_invoice_total": foreign_total,
            "retention_amount": retention_amount,
            "foreign_retention_amount": (
                foreign_currency.round(foreign_retention)
                if foreign_currency
                else foreign_retention
            ),
            "foreign_currency_rate": self.foreign_rate,
        }

    def action_create_public_entity_retention(self):
        """Buttons "Stamp Tax 1x1000" / "Social Responsibility" of a posted
        customer invoice: open the draft retention of that type, creating
        it with the line of this invoice if there is none yet. The voucher
        number is the one the entity gives and is written by the user."""
        self.ensure_one()
        type_retention = self.env.context.get("retention_type")
        if type_retention not in PUBLIC_ENTITY_RETENTION_TYPES:
            raise UserError(_("Unknown retention type."))
        if self.state != "posted" or self.move_type != "out_invoice":
            raise UserError(
                _("Only posted customer invoices can have this retention.")
            )
        lines_field = f"retention_{type_retention}_line_ids"
        if not self[lines_field]:
            # The voucher is issued by the entity, also for an invoice to one
            # of its contacts.
            partner = self._get_public_entity_partner()
            retention = self.env["account.retention"].new({
                "type_retention": type_retention,
                "type": self.move_type,
                "partner_id": partner.id,
            })
            retention._validate_retention_journals()
            vals = self._prepare_retention_vals(type_retention)
            vals["partner_id"] = partner.id
            vals["retention_line_ids"] = [
                Command.create(self._get_public_entity_retention_line_vals(type_retention))
            ]
            self.env["account.retention"].create(vals)
        return self.with_context(retention_type=type_retention).action_view_retention()
