from odoo import models, fields, api, _
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare, float_is_zero
import logging

from ..utils.utils_public_entity import PUBLIC_ENTITY_RETENTION_TYPES

_logger = logging.getLogger(__name__)

# Decree 1808: subtrahend = tax unit * 83.3334 * tariff percentage.
SUBTRAHEND_TAX_UNITS = 83.3334


class AccountRetentionLine(models.Model):
    _name = "account.retention.line"
    _description = "Retention Line"
    _rec_name = 'name'

    check_company = True

    name = fields.Char(
        string="Description", compute="_compute_name", store=True, readonly=False
    )
    company_id = fields.Many2one(
        "res.company",
        string="Company",
        required=True,
        default=lambda self: self.env.company,
    )
    state = fields.Selection(related="retention_id.state")
    company_currency_id = fields.Many2one(related="retention_id.company_currency_id")
    foreign_currency_id = fields.Many2one(related="retention_id.foreign_currency_id")
    retention_id = fields.Many2one("account.retention", string="Retention", ondelete="cascade")
    invoice_type = fields.Selection(
        selection=[
            ("out_invoice", "Out invoice"),
            ("in_invoice", "In invoice"),
            ("out_refund", "Out refund"),
            ("in_refund", "In refund"),
            ("out_debit", "Out debit"),
            ("in_debit", "In debit"),
        ],
    )
    date_accounting = fields.Date(related="retention_id.date_accounting", store=True)
    aliquot = fields.Float(digits=(16, 2))
    amount_tax_ret = fields.Float(string="Retained tax", digits=(16, 2))
    base_ret = fields.Float("Retained base", digits=(16, 2))
    imp_ret = fields.Float(string="tax incurred", digits=(16, 2))
    retention_rate = fields.Float(store=True, digits="Tasa")
    move_id = fields.Many2one("account.move", "move", ondelete="cascade", store=True)
    is_retention_client = fields.Boolean(default=True)
    invoice_amount = fields.Monetary(
        currency_field="company_currency_id",
        string="Taxable income",
        compute="_compute_amounts",
        store=True,
        readonly=False,
    )
    invoice_total = fields.Monetary(
        currency_field="company_currency_id",
        string="Total invoiced",
        store=True
    )
    iva_amount = fields.Monetary(
        currency_field="company_currency_id",
        string="IVA", 
    
    )

    retention_amount = fields.Monetary(
        currency_field="company_currency_id",
        compute="_compute_retention_amount", store=True, readonly=False
    )
    foreign_retention_amount = fields.Monetary(
        currency_field="foreign_currency_id", compute="_compute_retention_amount", store=True, readonly=False
    )

    payment_concept_id = fields.Many2one(
        "payment.concept", "Payment concept", ondelete="cascade", index=True
    )

    allowed_payment_concept_ids = fields.Many2many( 'payment.concept',string="Filter payment concept for domain",
        compute="_compute_allowed_payment_concept_ids"
    )

    code = fields.Char(
        related="payment_concept_id.line_payment_concept_ids.code"
    )
    code_visible=fields.Boolean(
        related='company_id.code_visible')
    economic_activity_id = fields.Many2one(
        "economic.activity",
        ondelete="cascade",
        compute="_compute_economic_activity_id",
        readonly=False,
        store=True,
        index=True,
    )

    payment_id = fields.Many2one("account.payment", "Payment", index=True)

    payment_date = fields.Date(related="payment_id.date", store=True)

    payment_journal_id = fields.Many2one(
        "account.journal",
        "Payment journal",
        ondelete="cascade",
        index=True,
        related="payment_id.journal_id",
    )

    related_pay_from = fields.Float(
        string="Pays from",
        compute="_compute_related_fields",
        store=True,
    )

    related_percentage_tax_base = fields.Float(
        string="% tax base",
        compute="_compute_related_fields",
        store=True,
        readonly=False,
    )

    related_percentage_fees = fields.Float(
        string="% tariffs",
        compute="_compute_related_fields",
        store=True,
    )

    related_amount_subtract_fees = fields.Float(
        string="Amount subtract tariffs",
        compute="_compute_related_fields",
        store=True,
    )

    # Snapshot of the tax unit used, so the history survives later changes.
    # Snapshot of the tax unit used, so the history survives later changes.
    # Plain fields stamped on save: any new computed field on this model makes
    # Odoo recompute the line and rewrite its amounts halfway.
    tax_unit_id = fields.Many2one(
        "tax.unit", string="Tax Unit", ondelete="restrict", readonly=True, copy=False
    )
    tax_unit_value = fields.Float(
        string="Tax Unit Value", digits=(16, 4), readonly=True, copy=False
    )
    tax_unit_currency_id = fields.Many2one(
        related="tax_unit_id.rate_currency_id", string="Tax Unit Currency"
    )

    # foreign currency
    foreign_invoice_amount = fields.Monetary(
        currency_field="foreign_currency_id",
        string="Foreign taxable income", compute="_compute_amounts", store=True, readonly=False
    )
    foreign_invoice_total = fields.Monetary(
        currency_field="foreign_currency_id",string="Foreign total invoiced")
    foreign_iva_amount = fields.Monetary(
        currency_field="foreign_currency_id",string="Foreign IVA")
    foreign_retention_amount = fields.Monetary(
        currency_field="foreign_currency_id",)
    foreign_currency_rate = fields.Float(string="Rate")

    # Public entity retentions (stamp tax / social responsibility): the
    # invoice data the base comes from, kept for the voucher.
    taxable_base_amount = fields.Monetary(
        currency_field="company_currency_id",
        string="Invoice Taxable Base",
        help="Subtotal of the invoice lines with a tax rate greater than zero.",
    )
    advance_amount = fields.Monetary(
        currency_field="company_currency_id",
        string="Amortized Advance",
    )

    @api.model
    def _public_entity_rate_divisor(self, type_retention):
        """The stamp tax rate is per thousand; social responsibility, a percentage."""
        return 1000.0 if type_retention == "stamp" else 100.0

    def _is_public_entity_line(self):
        self.ensure_one()
        return self.retention_id.type_retention in PUBLIC_ENTITY_RETENTION_TYPES

    @api.onchange("move_id")
    def _onchange_move_id_public_entity(self):
        """Fill the line from the invoice for stamp tax and social
        responsibility retentions (base, advance, rate and amount)."""
        for line in self:
            if not line.move_id or not line._is_public_entity_line():
                continue
            vals = line.move_id._get_public_entity_retention_line_vals(
                line.retention_id.type_retention
            )
            vals.pop("move_id")
            line.update(vals)

    @api.onchange("invoice_amount", "aliquot")
    def _onchange_public_entity_amounts(self):
        """Recalculate the retained amount when the user edits the base or
        the rate of a stamp tax or social responsibility line."""
        for line in self.filtered(lambda l: l.retention_id and l._is_public_entity_line()):
            divisor = line._public_entity_rate_divisor(line.retention_id.type_retention)
            line.retention_amount = line.company_currency_id.round(
                line.invoice_amount * line.aliquot / divisor
            )
            rate = line.move_id.foreign_inverse_rate
            if rate:
                line.foreign_invoice_amount = line.invoice_amount * rate
                line.foreign_retention_amount = line.retention_amount * rate

    @api.depends('move_id', 'retention_id.type_retention')
    def _compute_allowed_payment_concept_ids(self):
        for record in self:
            if record.retention_id.type_retention == 'islr' and record.move_id:
                concepts = record.move_id.invoice_line_ids.mapped('product_id.product_tmpl_id.payment_concept')
                record.allowed_payment_concept_ids = concepts.filtered(lambda c: c)
            else:
                record.allowed_payment_concept_ids = self.env['payment.concept'].search([])

    def _apply_iva_tax_group_values(self, invoice_id, tax_group, tax, withholding_amount):
        """
        Fills this retention line with the amounts of a single tax_group of
        the invoice (one real tax rate/aliquot).
        """
        self.ensure_one()
        retention_amount = self.env["account.retention"].compute_iva_retention_amount(
            tax_group["tax_amount"], withholding_amount
        )
        self.name = _("Iva Retention")
        self.invoice_type = invoice_id.move_type
        self.aliquot = tax.amount
        self.iva_amount = tax_group["tax_amount"]
        self.invoice_total = invoice_id.tax_totals["total_amount"]
        self.related_percentage_tax_base = withholding_amount
        self.invoice_amount = tax_group["base_amount"]
        self.foreign_currency_rate = invoice_id.foreign_rate
        self.foreign_invoice_amount = tax_group["base_amount_foreign_currency"]
        self.foreign_iva_amount = tax_group["tax_amount_foreign_currency"]
        self.foreign_invoice_total = invoice_id.tax_totals["total_amount_foreign_currency"]

        if invoice_id.move_type == "out_invoice":
            if self.env.company.auto_fill_retention_amount_iva:
                self.retention_amount = retention_amount
                self.foreign_retention_amount = self.foreign_iva_amount * (withholding_amount / 100)
            else:
                self.retention_amount = 0.0
                self.foreign_retention_amount = 0.0
        else:
            self.retention_amount = retention_amount
            self.foreign_retention_amount = self.foreign_iva_amount * (withholding_amount / 100)

    def _get_iva_tax_groups_and_taxes(self, invoice_id):
        """
        Returns [(tax_group, tax)] for every real tax_group applied on the
        invoice, in the order they appear on invoice_id.tax_totals.
        """
        tax_ids = invoice_id.invoice_line_ids.filtered(
            lambda l: l.tax_ids and l.tax_ids[0].amount > 0
        ).mapped("tax_ids")
        result = []
        for tax_group in invoice_id.tax_totals["subtotals"][0]["tax_groups"]:
            taxes = tax_ids.filtered(lambda l: l.tax_group_id.id == tax_group["id"])
            if taxes:
                result.append((tax_group, taxes[0]))
        return result

    @api.onchange("move_id")
    def _onchange_move_id(self):
        """
        Calcula y actualiza los campos de la línea de retención cuando cambia la factura.

        Cuando la factura tiene varias alícuotas de IVA (varios tax_group),
        se elige por defecto la primera alícuota que todavía no esté usada
        por otra línea de la misma factura en esta retención, en vez de
        siempre la primera - así, si se borra y se vuelve a agregar la
        misma factura, o si la factura tiene una alícuota ya cubierta por
        otra línea, se sugiere la alícuota que falta en vez de repetir la
        primera.
        """
        for record in self:
            if not record.move_id:
                return {}

            if record.retention_id and record.retention_id.type_retention != 'iva' or not record.retention_id:
                return

            invoice_id = record.move_id

            # Use the retention's partner for third-party billing, otherwise the invoice's partner
            withholding_partner = (
                record.retention_id.partner_id
                if record.retention_id and record.retention_id.partner_id
                else invoice_id.partner_id
            )
            withholding_type = (
                invoice_id._get_iva_withholding_partner(
                    withholding_partner
                ).withholding_type_id
                if withholding_partner
                else False
            )
            withholding_amount = withholding_type.value if withholding_type else 0

            tax_groups_and_taxes = record._get_iva_tax_groups_and_taxes(invoice_id)

            if not tax_groups_and_taxes:
                # There is no IVA to retain: a line without aliquot is not created.
                record.move_id = False
                return {
                    "warning": {
                        "title": _("Atención"),
                        "message": _("The invoice has no tax."),
                    }
                }

            sibling_lines = record.retention_id.retention_line_ids.filtered(
                lambda l: l.move_id == invoice_id and l != record
            )
            used_aliquots = set(sibling_lines.mapped("aliquot"))

            tax_group, tax = next(
                (
                    (tg, t)
                    for tg, t in tax_groups_and_taxes
                    if t.amount not in used_aliquots
                ),
                tax_groups_and_taxes[0],
            )

            record._apply_iva_tax_group_values(invoice_id, tax_group, tax, withholding_amount)

    @api.onchange("aliquot")
    def _onchange_aliquot(self):
        """
        Recalcula los montos de la línea cuando el usuario cambia manualmente
        la alícuota, buscando el tax_group real de la factura que corresponde
        a esa alícuota.
        """
        for record in self:
            if not record.move_id or not record.retention_id or record.retention_id.type_retention != "iva":
                continue

            invoice_id = record.move_id
            withholding_partner = (
                record.retention_id.partner_id
                if record.retention_id.partner_id
                else invoice_id.partner_id
            )
            withholding_type = (
                invoice_id._get_iva_withholding_partner(
                    withholding_partner
                ).withholding_type_id
                if withholding_partner
                else False
            )
            withholding_amount = withholding_type.value if withholding_type else 0

            tax_groups_and_taxes = record._get_iva_tax_groups_and_taxes(invoice_id)
            match = next(
                (
                    (tg, t)
                    for tg, t in tax_groups_and_taxes
                    if float_compare(t.amount, record.aliquot, precision_digits=2) == 0
                ),
                None,
            )
            if not match:
                if float_is_zero(record.aliquot, precision_digits=2):
                    # There is no IVA retention at a 0% rate: go back to the
                    # aliquot proposed for the invoice instead of keeping it.
                    record._onchange_move_id()
                    return {
                        "warning": {
                            "title": _("Atención"),
                            "message": _("An IVA retention line cannot have a 0% aliquot."),
                        }
                    }
                continue

            tax_group, tax = match
            record._apply_iva_tax_group_values(invoice_id, tax_group, tax, withholding_amount)

    @api.depends("retention_id.type_retention", "move_id")
    def _compute_name(self):
        for record in self:
            if record.name:
                continue
            names = {
                "islr": _("ISLR Retention"),
                "iva": _("IVA Retention"),
                "municipal": _("Municipal Retention"),
                "stamp": _("Stamp Tax (1x1000) Retention"),
                "social_resp": _("Social Responsibility Retention"),
            }
            type_retention = record.retention_id.type_retention or self.env.context.get("type")
            record.name = names.get(type_retention, _("Retention"))

    @api.depends("retention_id", "move_id")
    def _compute_economic_activity_id(self):
        for line in self:
            if line.economic_activity_id:
                continue
            if line.retention_id and line.retention_id.type_retention == "municipal":
                line.economic_activity_id = line.retention_id.partner_id.economic_activity_id
            if line.move_id and line.id in line.move_id.retention_municipal_line_ids.ids:
                line.economic_activity_id = line.move_id.partner_id.economic_activity_id

    def unlink(self):
        for record in self:
            if record.payment_id:
                record.payment_id.unlink()
        return super().unlink()

    def _get_islr_concept_base_amounts(self, move):
        """Return (base_amount, foreign_base_amount) for this line, matching
        the same rule the "Retención ISLR" button on the invoice uses
        (account_move._get_payment_concepts_from_invoice):

        - If the invoice has only ONE line that is a service with an ISLR
          payment concept, the base is the whole invoice subtotal by default
          (any goods on the invoice are deemed necessary for that single
          service, per the norm) - regardless of which concept this line
          declares - unless the company's islr_prioritize_product_subtotal_base
          setting opts to propose the service's own subtotal instead, on
          customer and supplier invoices alike. Either way this is only the
          auto-proposed default: invoice_amount can always be edited by hand
          afterwards to use the
          other criterion.
        - If the invoice has SEVERAL such lines (own concept and amount
          each), every retention line gets its own matching invoice line's
          amount instead of the invoice total, and account.retention.
          _check_islr_concept_amounts still caps the declared total per
          concept at the real base for that concept.
        """
        self.ensure_one()
        if not self.payment_concept_id:
           
            return 0.0, 0.0

        concept_lines = move.invoice_line_ids.filtered(
            lambda l: l.product_id.product_tmpl_id.type == "service"
            and l.product_id.product_tmpl_id.payment_concept
        )
        if len(concept_lines) <= 1:
            if move.company_id.islr_prioritize_product_subtotal_base:
                return (
                    sum(abs(l.balance) for l in concept_lines),
                    sum(concept_lines.mapped("foreign_subtotal")),
                )
            return move.tax_totals["base_amount"], move.tax_totals["base_amount_foreign_currency"]

      
        invoice_lines_for_concept = concept_lines.filtered(
            lambda l: l.product_id.product_tmpl_id.payment_concept == self.payment_concept_id
        ).sorted("id")

        if len(invoice_lines_for_concept) <= 1:
            return (
                sum(abs(l.balance) for l in invoice_lines_for_concept),
                sum(invoice_lines_for_concept.mapped("foreign_subtotal")),
            )

        same_concept_siblings = (
            self.retention_id.retention_line_ids.filtered(
                lambda l: l.move_id == move and l.payment_concept_id == self.payment_concept_id
            )
            if self.retention_id
            else self
        )
        try:
            index = list(same_concept_siblings).index(self)
        except ValueError:
            index = len(same_concept_siblings)

        if index >= len(invoice_lines_for_concept):
            # More retention lines than invoice lines left for this concept.
            return 0.0, 0.0

        matched_line = invoice_lines_for_concept[index]
        return abs(matched_line.balance), matched_line.foreign_subtotal

    @api.onchange("payment_concept_id", "move_id")
    def _onchange_payment_concept_id_islr_warning(self):
        """
        Block immediately (instead of silently leaving invoice_amount at 0
        and only surfacing the problem later at Aprobar time) when the
        selected (invoice, concept) has no invoice line left to assign.
        """
        for record in self:
            if not (record.move_id and record.payment_concept_id and record.retention_id):
                continue
            if record.retention_id.type_retention != "islr":
                continue

            move = record.move_id
            concept_lines = move.invoice_line_ids.filtered(
                lambda l: l.product_id.product_tmpl_id.type == "service"
                and l.product_id.product_tmpl_id.payment_concept
            )
            if len(concept_lines) <= 1:
                # Single-concept invoice: base is always the whole invoice
                # subtotal, nothing to exhaust.
                continue

            invoice_lines_for_concept = concept_lines.filtered(
                lambda l: l.product_id.product_tmpl_id.payment_concept == record.payment_concept_id
            )
            if not invoice_lines_for_concept:
                continue

            same_concept_siblings = record.retention_id.retention_line_ids.filtered(
                lambda l: l.move_id == move and l.payment_concept_id == record.payment_concept_id
            )
            try:
                index = list(same_concept_siblings).index(record)
            except ValueError:
                index = len(same_concept_siblings)

            if index >= len(invoice_lines_for_concept):
                raise UserError(
                    _(
                        "There are no more products with payment concept"
                        " '%(concept)s' on invoice %(invoice)s to retain."
                    )
                    % {
                        "concept": record.payment_concept_id.display_name,
                        "invoice": move.display_name,
                    }
                )

    def _get_islr_type_person_id(self):
        """Return the type person used to match ISLR concept lines.

        For customer retentions (out_invoice), use the company partner type person.
        For other flows, keep the existing partner-based behavior.
        """
        self.ensure_one()

        if (
            self.retention_id
            and self.retention_id.type_retention == "islr"
            and self.retention_id.type == "out_invoice"
        ):
            return self.company_id.partner_id.type_person_id

        if self.retention_id and self.retention_id.partner_id:
            return self.retention_id.partner_id._get_retention_partner().type_person_id

        if self.move_id and self.move_id.partner_id:
            return self.move_id.partner_id._get_retention_partner().type_person_id

        return self.env["type.person"]

    def _get_tax_unit_date(self):
        """Date that fixes the tax unit: the one of the withholding, which is
        also the date of its payment.
        """
        self.ensure_one()
        return (
            self.retention_id.date_accounting
            or self.move_id.date
            or fields.Date.context_today(self)
        )

    def _get_tax_unit(self, tariff):
        """Tax unit in force on the withholding date. An issued line keeps the
        one it was issued with.
        """
        self.ensure_one()
        if self.state == "emitted" and self.tax_unit_id:
            return self.tax_unit_id
        return (
            self.env["tax.unit"]._get_for_date(self._get_tax_unit_date())
            # No unit published by that date: the one of the tariff, unless it
            # is an indexed one, which must not reach earlier withholdings.
            or tariff.tax_unit_ids.filtered(lambda unit: not unit.from_currency_rate)
            or self.env["tax.unit"]._get_first_loaded_by_hand()
        )

    def _get_islr_tariff(self):
        self.ensure_one()
        concept_line = self.payment_concept_id.line_payment_concept_ids.filtered(
            lambda c: c.type_person_id == self._get_islr_type_person_id()
        )[-1:]  # the amounts computation also keeps the last match
        return concept_line.tariff_id

    def _stamp_tax_unit(self):
        """Record the tax unit each ISLR line was calculated with. An issued
        line that already has one keeps it."""
        for line in self:
            if line.state == "emitted" and line.tax_unit_id:
                continue
            tariff = line._get_islr_tariff()
            if not tariff:
                continue
            tax_unit = line._get_tax_unit(tariff)
            if tax_unit != line.tax_unit_id or tax_unit.value != line.tax_unit_value:
                line.write({"tax_unit_id": tax_unit.id, "tax_unit_value": tax_unit.value})

    def _refresh_islr_subtrahend(self):
        """Bring draft ISLR lines to the tax unit in force on the withholding
        date, after that date or the unit of that date changed.
        """
        for line in self:
            if (
                line.retention_id.type_retention != "islr"
                or line.state == "emitted"
                or not line.move_id
            ):
                continue
            tariff = line._get_islr_tariff()
            if not tariff:
                continue
            if tariff.accumulated_rate:
                # The bracket itself depends on the tax unit.
                line._compute_related_fields()
                continue
            # Only written when they change, so amounts typed by hand are kept.
            percentage = line._get_tariff_percentage(tariff)
            if float_compare(percentage, line.related_percentage_fees, precision_digits=2):
                line.related_percentage_fees = percentage
            subtrahend = line._get_tariff_subtrahend(tariff, line._get_tax_unit(tariff))
            if float_compare(subtrahend, line.related_amount_subtract_fees, precision_digits=2):
                line.related_amount_subtract_fees = subtrahend

    def _get_tariff_percentage(self, tariff, tier=None):
        """Percentage the tariff (or one of its tiers) had on the withholding date."""
        self.ensure_one()
        return tariff._get_percentage_at(self._get_tax_unit_date(), tier)

    def _get_tariff_subtrahend(self, tariff, tax_unit):
        """Subtrahend in bolivars of a non accumulated tariff."""
        if not tariff.apply_subtracting:
            return tariff.amount_subtract
        return (
            tax_unit.value * SUBTRAHEND_TAX_UNITS
            * self._get_tariff_percentage(tariff) / 100
        )

    @api.depends("payment_concept_id", "move_id")
    def _compute_related_fields(self):
        """
        This compute is used to get the related fields from the payment concept of the partner
        to generate the ISLR retention line
        """
        lines_from_islr_retention = self.filtered(
            lambda l: l.payment_concept_id
            and (not l.retention_id or l.retention_id.type_retention == "islr")
        )
        for record in lines_from_islr_retention:
            # Use the retention's partner for third-party billing, otherwise the invoice's partner
            calc_partner = (
                record.retention_id.partner_id
                if record.retention_id and record.retention_id.partner_id
                else record.move_id.partner_id
            )
            type_person = record._get_islr_type_person_id()
            m_type = record.retention_id.type if record.retention_id else record.move_id.move_type
            # Payment concept of the line
            payment_concept = record.payment_concept_id.line_payment_concept_ids
            for line in payment_concept:
                if type_person.id == line.type_person_id.id:
                    move = record.move_id._origin or record.move_id
                    islr_retention_lines = len(move.retention_islr_line_ids)
                    if not line.tariff_id.accumulated_rate:
                        # compare the type_person_id of the partner with the type_person_id of the
                        # payment concept and set the related fields.
                        record.invoice_total = move.tax_totals["total_amount"]
                        record.foreign_invoice_total = move.tax_totals["total_amount_foreign_currency"]
                        record.related_pay_from = line.pay_from
                        record.related_percentage_tax_base = line.percentage_tax_base
                        record.related_percentage_fees = record._get_tariff_percentage(line.tariff_id)
                        tax_unit = record._get_tax_unit(line.tariff_id)
                        record.related_amount_subtract_fees = record._get_tariff_subtrahend(
                            line.tariff_id, tax_unit
                        )
                        record.foreign_currency_rate = move.foreign_rate

                        if not record.retention_id:
                            # We don't want this fields to be computed when the retention is
                            # created from a customer invoice since they are filled by the user.
                            if islr_retention_lines <= 1:
                                record.invoice_amount = move.tax_totals["base_amount"]
                                record.foreign_invoice_amount = move.tax_totals[
                                "base_amount_foreign_currency"
                                ]
                            else:
                                record.invoice_amount = record.invoice_amount or 0
                                record.foreign_invoice_amount = record.foreign_invoice_amount or 0
                        else:

                            if record.invoice_amount == 0 and record.invoice_total > 0:
                                concept_base, concept_foreign_base = record._get_islr_concept_base_amounts(move)
                                record.invoice_amount = concept_base
                                record.foreign_invoice_amount = concept_foreign_base

                    else:
                        invoice_date = record.move_id.invoice_date_display or fields.Date.context_today(self)

                        fiscalyear_last_day = int(record.company_id.fiscalyear_last_day)
                        fiscalyear_last_month = int(record.company_id.fiscalyear_last_month)

                        # Fiscal year start calculation (handles 12/31 fiscal close correctly)
                        if fiscalyear_last_month == 12 and fiscalyear_last_day == 31:
                            fiscalyear_start = fields.Date.from_string('%s-01-01' % invoice_date.year)
                        else:
                            if invoice_date.month > fiscalyear_last_month or (invoice_date.month == fiscalyear_last_month and invoice_date.day > fiscalyear_last_day):
                                fiscalyear_start = fields.Date.from_string('%s-%02d-%02d' % (invoice_date.year, fiscalyear_last_month + 1 if fiscalyear_last_month < 12 else 1, 1))
                            else:
                                fiscalyear_start = fields.Date.from_string('%s-%02d-%02d' % (invoice_date.year - 1, fiscalyear_last_month + 1 if fiscalyear_last_month < 12 else 1, 1))
                        
                        current_ut = record._get_tax_unit(line.tariff_id)

                        if not current_ut:
                            raise UserError(_("The tariff does not have a valid tax unit."))
                        
                        previous_invoices = self.env['account.move'].search([
                            ('partner_id', '=', calc_partner.id),
                            ('move_type', '=', m_type),
                            ('state', '=', 'posted'),
                            ('invoice_date', '>=', fiscalyear_start),
                            ('invoice_date', '<', invoice_date),
                            ('company_id', '=', record.company_id.id),
                        ]).filtered(lambda inv: bool(inv.retention_islr_line_ids))

                        sum_total_taxable_foreign = 0.0
                        total_taxable_base = 0.0
                        if record.company_id.currency_id == self.env.ref("base.USD"):
                            for invoice in previous_invoices:
                                tax_totals = invoice.tax_totals
                                groups_by_subtotal = tax_totals.get("groups_by_foreign_subtotal", {})
                                for subtotal in tax_totals.get("subtotals", []):
                                    for group in groups_by_subtotal.get(subtotal.get("name"), []):
                                        amount = float(group.get("tax_group_base_amount", 0.0))
                                        sum_total_taxable_foreign += amount
                            
                            current_tax_totals = record.move_id.tax_totals
                            groups_by_subtotal = current_tax_totals.get("groups_by_foreign_subtotal", {})
                            for subtotal in current_tax_totals.get("subtotals", []):
                                for group in groups_by_subtotal.get(subtotal.get("name"), []):
                                    sum_total_taxable_foreign += float(group.get("tax_group_base_amount", 0.0))

                            total_taxable_base = sum_total_taxable_foreign / current_ut.value
                        else:
                            total_taxable_base = (sum(previous_invoices.mapped('amount_untaxed'), record.move_id.amount_untaxed) or 0.0) / current_ut.value

                        total_taxable_base = total_taxable_base * (line.percentage_tax_base / 100.0)

                        selected_rate = line.tariff_id.get_accumulated_rate(total_taxable_base)

                        if selected_rate:
                            record.invoice_total = record.move_id.tax_totals["total_amount"]
                            record.foreign_invoice_total = record.move_id.tax_totals["total_amount_foreign_currency"]
                            record.related_pay_from = line.pay_from
                            record.related_percentage_tax_base = line.percentage_tax_base
                            record.related_percentage_fees = record._get_tariff_percentage(
                                line.tariff_id, selected_rate
                            )  
                            record.related_amount_subtract_fees = selected_rate.subtract_ut * current_ut.value
                            record.foreign_currency_rate = record.move_id.foreign_rate
                        else:
                            record.related_pay_from = 0.0
                            record.related_percentage_tax_base = 0.0
                            record.related_percentage_fees = 0.0
                            record.related_amount_subtract_fees = 0.0
                            record.foreign_currency_rate = 0.0

                        if not record.retention_id:
                            # We don't want this fields to be computed when the retention is
                            # created from a customer invoice since they are filled by the user.
                            if islr_retention_lines <= 1:
                                record.invoice_amount = record.move_id.tax_totals["base_amount"]
                                record.foreign_invoice_amount = record.move_id.tax_totals["base_amount_foreign_currency"]
                            else:
                                record.invoice_amount = record.invoice_amount or 0
                                record.foreign_invoice_amount = record.foreign_invoice_amount or 0
                        else:

                            if record.invoice_amount == 0 and record.invoice_total > 0:
                                concept_base, concept_foreign_base = record._get_islr_concept_base_amounts(
                                    record.move_id
                                )
                                record.invoice_amount = concept_base
                                record.foreign_invoice_amount = concept_foreign_base

    @api.depends("invoice_amount", "foreign_invoice_amount", "move_id")
    def _compute_amounts(self):
        base_currency_is_vef = self.env.company.currency_id.is_venezuelan_bolivar()
        if not base_currency_is_vef:
            for line in self:
                if line.retention_id.type_retention in PUBLIC_ENTITY_RETENTION_TYPES:
                    # Their base is not the taxable base of the invoice.
                    continue
                if line.move_id and line.invoice_amount > 0 and line.foreign_invoice_amount > 0:
                    line.invoice_amount = line.move_id.tax_totals["base_amount"]

    @api.onchange(
        "invoice_amount",
        "foreign_invoice_amount", 
        "related_percentage_tax_base",
        "related_percentage_fees",
        "related_amount_subtract_fees",
        "foreign_currency_rate",
    )
    @api.depends(
        "invoice_amount",
        "foreign_invoice_amount",
        "related_percentage_tax_base",
        "related_percentage_fees",
        "related_amount_subtract_fees",
        "foreign_currency_rate",
        "move_id",
        "payment_concept_id"
    )
    def _compute_retention_amount(self):
        """
        This compute is used to get the retention amount from the payment concept of the partner
        to generate the ISLR retention line.
        """
        base_currency_is_vef = self.env.company.currency_id.is_venezuelan_bolivar()

        islr_supplier_retention_lines = self.filtered(
            lambda l: (not l.retention_id and l.payment_concept_id)
            or (l.retention_id.type_retention == "islr")
        )
        for record in islr_supplier_retention_lines:
            foreign_rate = record.move_id.foreign_rate
            related_percentage_tax_base = record.related_percentage_tax_base 
            related_percentage_fees = record.related_percentage_fees
            related_amount_subtract_fees = record.related_amount_subtract_fees
            if not foreign_rate:
                foreign_rate = 1
            ut_value = 0.0
            is_accumulated = False
            # Use the retention's partner for third-party billing, otherwise the invoice's partner
            calc_partner = (
                record.retention_id.partner_id
                if record.retention_id and record.retention_id.partner_id
                else record.move_id.partner_id
            )
            if record.payment_concept_id and record.move_id and calc_partner:
                type_person = record._get_islr_type_person_id()
                concept_line = record.payment_concept_id.line_payment_concept_ids.filtered(
                    lambda l: l.type_person_id.id == type_person.id
                )
                if concept_line:
                    is_accumulated = concept_line[0].tariff_id.accumulated_rate
                    if is_accumulated:
                        ut_value = record._get_tax_unit(concept_line[0].tariff_id).value

            if is_accumulated and ut_value:
                if not base_currency_is_vef:
                    base_vef = record.foreign_invoice_amount
                    base_ut = record.company_currency_id.round(base_vef / ut_value)
                    aplicable_ut = base_ut * (related_percentage_tax_base / 100.0)
                    retention_ut = aplicable_ut * (related_percentage_fees / 100.0)
                    subtract_ut = record.company_currency_id.round(related_amount_subtract_fees / ut_value) if ut_value else 0.0
                    final_retention_vef = (retention_ut - subtract_ut) * ut_value

                    record.foreign_retention_amount = abs(final_retention_vef)
                    record.retention_amount = record.company_currency_id._convert(
                        record.foreign_retention_amount,
                        record.foreign_currency_id,
                        record.company_id,
                        record.move_id.date
                    )
                else:
                    base_vef = record.invoice_amount
                    base_ut = record.company_currency_id.round(base_vef / ut_value)
                    aplicable_ut =  base_ut * (related_percentage_tax_base / 100.0)
                    retention_ut =  aplicable_ut * (related_percentage_fees / 100.0)
                    subtract_ut =  record.company_currency_id.round(related_amount_subtract_fees / ut_value) if ut_value else 0.0
                    final_retention_vef = (retention_ut - subtract_ut) * ut_value

                    # A subtrahend bigger than the calculation means nothing to withhold.
                    record.retention_amount = max(final_retention_vef, 0.0)
                    record.foreign_retention_amount = record.company_currency_id._convert(
                        record.retention_amount,
                        record.foreign_currency_id,
                        record.company_id,
                        record.move_id.date
                    )
            else:
                if not base_currency_is_vef:
                    retention_amount_vef = abs(
                        (
                            record.invoice_amount
                            * (related_percentage_tax_base / 100.0)
                            * (related_percentage_fees / 100.0)
                        )
                        - related_amount_subtract_fees
                    )

                    record.retention_amount = record.company_currency_id._convert(
                        retention_amount_vef,
                        record.foreign_currency_id,
                        record.company_id,
                        record.move_id.date
                    )

                else:

                    record.retention_amount = max((
                        record.invoice_amount
                        * (related_percentage_tax_base / 100.0)
                        * (related_percentage_fees / 100.0)
                    ) - related_amount_subtract_fees, 0.0)

                foreign_retention_amount_vef = abs(
                        (
                            record.foreign_invoice_amount
                            * (related_percentage_tax_base / 100.0)
                            * (related_percentage_fees / 100.0)
                        )
                        - related_amount_subtract_fees
                    )

                record.foreign_retention_amount = record.company_currency_id._convert(
                        foreign_retention_amount_vef,
                        record.foreign_currency_id,
                        record.company_id,
                        record.move_id.date
                    )

    @api.onchange("economic_activity_id", "move_id")
    def onchange_economic_activity_id(self):
        """
        Computes the aliquot of the line when the economic activity is changed for the retentions
        of municipal type.
        """
        municipal_retention_lines_with_economic_activity_and_invoice = self.filtered(
            lambda l: (not l.retention_id or (l.retention_id.type_retention == "municipal"))
            and l.economic_activity_id
            and l.move_id
        )

        for record in municipal_retention_lines_with_economic_activity_and_invoice:
            if not record.retention_id or record.retention_id.type == "in_invoice":
                # We don't want this fields to be computed when the retention is
                # created from a customer invoice since they are filled by the user.
                record.invoice_amount = record.move_id.tax_totals["base_amount"]
                record.foreign_invoice_amount = record.move_id.tax_totals["base_amount_foreign_currency"]

            record.invoice_total = record.move_id.tax_totals["total_amount"]
            record.foreign_invoice_total = record.move_id.tax_totals["total_amount_foreign_currency"]
            record.foreign_currency_rate = record.move_id.foreign_rate

            record.aliquot = record.economic_activity_id.aliquot
            record.retention_amount = record.invoice_amount * record.aliquot / 100
            record.foreign_retention_amount = record.foreign_invoice_amount * record.aliquot / 100

    @api.onchange("invoice_amount", "foreign_invoice_amount", "aliquot")
    def onchange_municipal_invoice_amount(self):
        """
        Computes the retention amount when the invoice amount or the aliquot are changed for the
        retentions of municipal type.
        """
        for record in self.filtered(
            lambda l: (not l.retention_id and l.economic_activity_id)
            or (l.retention_id and l.retention_id.type_retention == "municipal")
        ):

            record.retention_amount = record.invoice_amount * record.aliquot / 100
            record.foreign_retention_amount = record.foreign_invoice_amount * record.aliquot / 100

    @api.onchange("retention_amount", "invoice_amount")
    def onchange_retention_amount(self):
        """
        Making sure that the foreign retention amount and foreign invoice amount are updated when
        the retention amount or the invoice amount are changed on the retention line of the
        customer retentions.

        This is made to be triggered only when the foreign currency is NOT VEF, as this is the only
        case when the retention amount and the invoice amount are shown on the retention line,
        because the amounts of the retention lines are always shown in VEF.
        """
        for line in self.filtered(
            lambda l: not l.retention_id or l.retention_id.type == "out_invoice"
        ):
            if not line.retention_id or line.retention_id.type_retention in ("islr", "municipal"):
                line.update(
                    {
                        "foreign_invoice_amount": line.invoice_amount
                        * line.move_id.foreign_inverse_rate
                    }
                )
            line.update(
                {
                    "foreign_retention_amount": line.retention_amount
                    * line.move_id.foreign_inverse_rate
                }
            )

   

    @api.constrains("move_id")
    def _check_retention_accounting_date(self):
        # account.retention's own @api.constrains("date_accounting",
        # "retention_line_ids") only fires when the lines are touched
        # through the parent record. A direct write on this line's move_id
        # (e.g. from account_retention_line.py:_onchange_move_id callers,
        # or a wizard) would bypass it, so re-run the same check here.
        self.retention_id._check_accounting_date_vs_invoices()

    @api.constrains(
        "retention_amount",
        "invoice_total",
        "foreign_retention_amount",
        "invoice_amount",
        "foreign_invoice_amount",
    )
    def _constraint_amounts_in_zero(self):
        for record in self:
            # Solo validamos si la línea está vinculada a una retención real
            if not record.retention_id:
                continue
            if any(
                (
                    record.retention_amount == 0,
                    record.invoice_total == 0,
                    record.invoice_amount == 0,
                )
            ) and record.retention_id.state != "draft":
                raise ValidationError(
                    _("You can not create a retention with 0 amount.")
                )

    def check_retention_amount(self):
        for record in self:
            is_vef_the_base_currency = record.env.company.currency_id.is_venezuelan_bolivar()
            is_client_retention = record.retention_id and record.retention_id.type == "out_invoice"
            if not (
                is_vef_the_base_currency
                and is_client_retention
                and record.move_id.payment_state not in ("in_payment", "paid")
                and abs(record.retention_amount) > abs(record.move_id.amount_residual_signed)
            ):
                continue
            # Same criterion as `AccountRetention.action_post`: rounding is no excess.
            if record.move_id._retention_excess_within_currency_precision(
                abs(record.retention_amount)
            ) is not None:
                continue
            raise ValidationError(
                _(
                    "The total amount of the retention is greater than the residual amount of"
                    " the invoice."
                )
            )

    def write(self, vals):
        res = super().write(vals)
        if "retention_amount" in vals or "invoice_amount" in vals:
            self.check_retention_amount()
        return res

    @api.model
    def create(self, vals):
        record = super().create(vals)
        if "retention_amount" in vals or "invoice_amount" in vals:
            record.check_retention_amount()
        return record

    def get_invoice_paid_amount_not_related_with_retentions(self):
        """
        Returns the amount paid on the invoice that is not related with the retentions for the ISLR
        supplier retention lines. """
        # We need to get the lines without duplicate invoices because the invoice can have more
        # than one retention line.
        lines_without_duplicate_invoices = self.env[self._name]
        for line in self.filtered(
            lambda l: l.retention_id and l.retention_id.type_retention == "islr"
        ):
            if line.move_id in lines_without_duplicate_invoices.mapped("move_id"):
                continue
            lines_without_duplicate_invoices |= line

        for line in lines_without_duplicate_invoices:
            partials = self.env["account.partial.reconcile"].search(
                [
                    (
                        "credit_move_id",
                        "=",
                        line.move_id.line_ids.filtered(
                            lambda l: l.account_id.account_type == "liability_payable"
                            and l.credit > 0
                        )[0].id,
                    )
                ]
            )
            retention_payments = self.env["account.payment"].search(
                [
                    ("move_id.line_ids", "in", partials.mapped("debit_move_id").ids),
                    ("is_retention", "=", True),
                ]
            )
            # The invoice paid amount not related with retentions is the sum of the debit amounts
            # of the partials that are not related with the retention payments.
            invoice_paid_amount_not_related_with_retentions = sum(
                partial.debit_amount_currency
                if partial.debit_currency_id.is_venezuelan_bolivar()
                else partial.debit_amount_currency * partial.debit_move_id.foreign_inverse_rate
                for partial in partials.filtered(
                    lambda p: p.debit_move_id not in retention_payments.mapped("move_id.line_ids")
                )
            )
            return invoice_paid_amount_not_related_with_retentions

    def _get_code_of_retention(self):
        for record in self:
            type_person = record._get_islr_type_person_id()
            return record.payment_concept_id.line_payment_concept_ids.filtered(
                lambda l: l.type_person_id == type_person
            ).code if record.payment_concept_id else ""