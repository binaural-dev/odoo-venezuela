from odoo import models, fields, api, _
from odoo.tools import float_compare
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_is_zero
import logging
_logger = logging.getLogger(__name__)


class AccountRetentionLine(models.Model):
    _name = "account.retention.line"
    _description = "Retention Line"
    _rec_name = 'name'

    check_company = True

    

    name = fields.Char(
        string="Description", required=True, compute="_compute_name", store=True, readonly=False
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
    display_invoice_number = fields.Char(
        string="Invoice Number", compute="_compute_display_invoice_number", store=True
    )
    invoice_amount = fields.Float(
        string="Taxable income",
        digits="Tasa",
        compute="_compute_amounts",
        store=True,
        readonly=False,
    )
    invoice_total = fields.Float(string="Total invoiced", digits="Tasa", store=True)
    iva_amount = fields.Float(
        string="IVA",
        digits=(16, 2),
        compute="_compute_iva_amounts",
        store=True,
        readonly=False,
    )

    retention_amount = fields.Float(
        digits="Tasa", compute="_compute_retention_amount", store=True, readonly=False
    )

    payment_concept_id = fields.Many2one(
        "payment.concept", "Payment concept", ondelete="cascade", index=True
    )
    
    code = fields.Char(
        string='Code',
        compute='_compute_concep_code',
        store=True, 
        readonly=False
    )

    code_visible = fields.Boolean(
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

    # foreign currency
    foreign_invoice_amount = fields.Float(
        string="Foreign taxable income", compute="_compute_amounts", store=True, readonly=False
    )
    foreign_invoice_total = fields.Float(string="Foreign total invoiced")
    foreign_iva_amount = fields.Float(
        string="Foreign IVA", compute="_compute_iva_amounts", store=True, readonly=False
    )
    foreign_retention_amount = fields.Float(
        digits="Tasa", compute="_compute_retention_amount", store=True, readonly=False
    )
    foreign_currency_rate = fields.Float(string="Rate")

    @api.depends("payment_concept_id", "move_id", "move_id.partner_id.type_person_id")
    def _compute_concep_code(self):
        for record in self:
            record.code = False
            if not record.payment_concept_id or not record.move_id:
                continue
            partner_type = record.move_id.partner_id.type_person_id
            if not partner_type:
                continue
            matching_line = record.payment_concept_id.line_payment_concept_ids.filtered(
                lambda l: l.type_person_id == partner_type
            )
            record.code = matching_line[0].code if matching_line else False

    @api.onchange("move_id")
    def _onchange_move_id(self):
        """
        Calcula y actualiza los campos de la línea de retención cuando cambia la factura.
        """
        for record in self:
            if not record.move_id:
                return {}

            if record.retention_id and record.retention_id.type_retention != 'iva' or not record.retention_id:
                return
            
            invoice_id = record.move_id

            # Lógica para obtener el monto de retención del partner
            withholding_amount = invoice_id.partner_id.withholding_type_id.value

            # Aquí va la lógica de tu método original
            tax_ids = invoice_id.invoice_line_ids.filtered(
                lambda l: l.tax_ids and l.tax_ids[0].amount > 0
            ).mapped("tax_ids")
            
            if not any(tax_ids):
                
                return {
                    'warning': {
                        'title': _("Atención"),
                        'message': _("The invoice has no tax.")
                    }
                }

            subtotals_name = invoice_id.tax_totals["subtotals"][0]["name"]
            tax_groups = zip(
                invoice_id.tax_totals["groups_by_subtotal"][subtotals_name],
                invoice_id.tax_totals["groups_by_foreign_subtotal"][subtotals_name],
            )

            for tax_group, foreign_tax_group in tax_groups:
                taxes = tax_ids.filtered(lambda l: l.tax_group_id.id == tax_group["tax_group_id"])
                if not taxes:
                    continue
                
                tax = taxes[0]
                retention_amount = tax_group["tax_group_amount"] * (withholding_amount / 100)
                record.name = _("Iva Retention")
                record.invoice_type = invoice_id.move_type
                record.move_id = invoice_id.id
                record.aliquot = tax.amount
                record.iva_amount = abs(tax_group["tax_group_amount"])
                record.invoice_total = abs(invoice_id.tax_totals["amount_total"])
                record.related_percentage_tax_base = withholding_amount
                record.invoice_amount = abs(tax_group["tax_group_base_amount"])
                record.foreign_currency_rate = invoice_id.foreign_rate
                record.foreign_invoice_amount = abs(foreign_tax_group["tax_group_base_amount"])
                record.foreign_iva_amount = abs(foreign_tax_group["tax_group_amount"])
                record.foreign_invoice_total = abs(invoice_id.tax_totals["foreign_amount_total"])

                if invoice_id.move_type == "out_invoice":
                    record.retention_amount = 0.0
                    record.foreign_retention_amount = 0.0
                else:
                    record.retention_amount = abs(retention_amount)
                    record.foreign_retention_amount = abs(record.foreign_iva_amount * (withholding_amount / 100))
                    
                break


   

    @api.depends("retention_id.type_retention", "move_id")
    def _compute_name(self):
        for record in self:
            if record.name:
                continue
            names = {
                "islr": _("ISLR Retention"),
                "iva": _("IVA Retention"),
                "municipal": _("Municipal Retention"),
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

        move_id = self.move_id
        municipal_retention_lines = self.env['account.retention.line'].search_count([('id','in',move_id.retention_municipal_line_ids.ids)])
        islr_retention_lines = self.env['account.retention.line'].search_count([('id','in',move_id.retention_islr_line_ids.ids)])

        for record in lines_from_islr_retention:
            # Payment concept of the line
            payment_concept = record.payment_concept_id.line_payment_concept_ids
            for line in payment_concept:
                # if not record.move_id.partner_id.type_person_id:
                #     raise UserError(_("The partner does not have a type of person"))

                if record.move_id.partner_id.type_person_id.id == line.type_person_id.id:
                    # compare the type_person_id of the partner with the type_person_id of the
                    # payment concept and set the related fields.
                    record.invoice_total = abs(record.move_id.tax_totals["amount_total"])
                    record.foreign_invoice_total = abs(record.move_id.tax_totals["foreign_amount_total"])
                    record.related_pay_from = line.pay_from
                    record.related_percentage_tax_base = line.percentage_tax_base
                    record.related_percentage_fees = line.tariff_id.percentage
                    record.related_amount_subtract_fees = line.tariff_id.amount_subtract
                    record.foreign_currency_rate = record.move_id.foreign_rate

                    if not record.retention_id or record.retention_id.type == "in_invoice":
                        # We don't want this fields to be computed when the retention is
                        # created from a customer invoice since they are filled by the user.
                        if (islr_retention_lines <= 1) and (municipal_retention_lines <= 1):
                            record.invoice_amount = abs(record.move_id.tax_totals["amount_untaxed"])
                            record.foreign_invoice_amount = abs(record.move_id.tax_totals["foreign_amount_untaxed"])
                        else:
                            record.invoice_amount = record.invoice_amount or 0
                            record.foreign_invoice_amount = record.foreign_invoice_amount or 0


    @api.depends("invoice_amount", "foreign_invoice_amount", "foreign_currency_rate")
    def _compute_amounts(self):
        """Keep the taxable income in both currencies at the rate of the line.

        The view only shows the amount in VEF: the foreign one when the company currency is
        not VEF, the company one otherwise. The other amount follows the edited one (ticket
        15769: editing the Bs base of an ISLR supplier line left the USD base, and so the USD
        retention and its payment, computed on the whole invoice subtotal).

        Both fields are assigned on every record from their current value (the one just typed
        in the form), or Odoo resets the untouched one to 0 on recompute. The other amount is
        only changed when it no longer matches at the rate, so it keeps its exact value from
        the invoice.
        """
        base_currency_is_vef = self.env.company.currency_id == self.env.ref("base.VEF")
        rate_digits = self.env["decimal.precision"].precision_get("Tasa")
        for line in self:
            invoice_amount = line.invoice_amount
            foreign_invoice_amount = line.foreign_invoice_amount
            rate = line.foreign_currency_rate
            has_rate = not float_is_zero(rate, precision_digits=rate_digits)
            if has_rate and not base_currency_is_vef and foreign_invoice_amount:
                converted = foreign_invoice_amount / rate
                if line.company_id.currency_id.compare_amounts(invoice_amount, converted):
                    invoice_amount = converted
            elif has_rate and base_currency_is_vef and invoice_amount > 0:
                # foreign_currency_rate is Bs per USD (move.foreign_rate): Bs -> USD divides.
                converted = invoice_amount / rate
                foreign_currency = line.foreign_currency_id or line.company_id.currency_foreign_id
                if foreign_currency.compare_amounts(foreign_invoice_amount, converted):
                    foreign_invoice_amount = converted
            line.invoice_amount = invoice_amount
            line.foreign_invoice_amount = foreign_invoice_amount

    def _get_invoice_iva_tax_group(self):
        """Return the invoice tax group of the line, by its aliquot, in both currencies.

        Same source as _onchange_move_id / compute_retention_lines_data: one IVA line per
        tax group of the invoice.

        Returns
        -------
        tuple[dict, dict] | None
            The tax group in the company currency and in the foreign currency, or None.
        """
        self.ensure_one()
        tax_totals = self.move_id.tax_totals
        if not tax_totals or not tax_totals.get("subtotals"):
            return None
        subtotals_name = tax_totals["subtotals"][0]["name"]
        tax_groups = zip(
            tax_totals["groups_by_subtotal"].get(subtotals_name, []),
            tax_totals.get("groups_by_foreign_subtotal", {}).get(subtotals_name, []),
        )
        taxes = self.move_id.invoice_line_ids.tax_ids
        for tax_group, foreign_tax_group in tax_groups:
            group_taxes = taxes.filtered(
                lambda t, group=tax_group: t.tax_group_id.id == group["tax_group_id"]
            )
            if group_taxes and not float_compare(
                group_taxes[0].amount, self.aliquot, precision_digits=2
            ):
                return tax_group, foreign_tax_group
        return None

    @api.depends("invoice_amount", "foreign_invoice_amount")
    def _compute_iva_amounts(self):
        """Keep the IVA of a supplier IVA retention line in step with its taxable income.

        Editing the base left the IVA, and so the retained amount, computed on the whole
        tax group of the invoice: the voucher showed a base that did not match the retention
        (ticket 15769). The IVA is the one of the invoice tax group in proportion to the base
        of the line, so an untouched base keeps the exact IVA of the invoice. The retained
        amount follows through _compute_retention_amount.

        Other lines keep their current value (the one just typed in the form), or Odoo
        resets it to 0 on recompute.
        """
        for line in self:
            iva_amount = line.iva_amount
            foreign_iva_amount = line.foreign_iva_amount
            is_supplier_iva = (
                line.retention_id.type_retention == "iva"
                and line.retention_id.type == "in_invoice"
            )
            groups = line.move_id and is_supplier_iva and line._get_invoice_iva_tax_group()
            if groups:
                tax_group, foreign_tax_group = groups
                group_base = abs(tax_group["tax_group_base_amount"])
                if group_base:
                    iva_amount = line.company_id.currency_id.round(
                        abs(tax_group["tax_group_amount"])
                        * abs(line.invoice_amount)
                        / group_base
                    )
                foreign_group_base = abs(foreign_tax_group["tax_group_base_amount"])
                if foreign_group_base:
                    foreign_currency = (
                        line.foreign_currency_id or line.company_id.currency_foreign_id
                    )
                    foreign_iva_amount = foreign_currency.round(
                        abs(foreign_tax_group["tax_group_amount"])
                        * abs(line.foreign_invoice_amount)
                        / foreign_group_base
                    )
            line.iva_amount = iva_amount
            line.foreign_iva_amount = foreign_iva_amount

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
    )
    def _compute_retention_amount(self):
        """
        This compute is used to get the retention amount from the payment concept of the partner
        to generate the ISLR retention line.
        """
        base_currency_is_vef = self.env.company.currency_id == self.env.ref("base.VEF")

        islr_supplier_retention_lines = self.filtered(
            lambda l: (not l.retention_id and l.payment_concept_id)
            or (l.retention_id.type_retention == "islr" and l.retention_id.type == "in_invoice")
        )
        iva_supplier_retention_lines = (self - islr_supplier_retention_lines).filtered(
            lambda l: l.retention_id and l.retention_id.type_retention == "iva" and l.retention_id.type == "in_invoice"
        )
        other_lines = self - islr_supplier_retention_lines - iva_supplier_retention_lines

        # Same formula as _onchange_move_id / compute_retention_lines_data, computed
        # here too so IVA lines aren't left unassigned (and reset to 0) on recompute.
        for record in iva_supplier_retention_lines:
            withholding_amount = record.move_id.partner_id.withholding_type_id.value
            record.retention_amount = abs(record.iva_amount * (withholding_amount / 100))
            record.foreign_retention_amount = abs(
                record.foreign_iva_amount * (withholding_amount / 100)
            )

        # Everything else (customer, municipal, unlinked IVA line): preserve the
        # persisted value via _origin instead of letting Odoo reset it to 0.
        for record in other_lines:
            # A record not yet persisted (new/unsaved line) has no _origin to fall
            # back on -- keep its current (onchange-set) value instead of zeroing it.
            record.retention_amount = (
                record._origin.retention_amount if record._origin else record.retention_amount
            )
            record.foreign_retention_amount = (
                record._origin.foreign_retention_amount
                if record._origin
                else record.foreign_retention_amount
            )

        for record in islr_supplier_retention_lines:
            # Use the rate snapshot stored on the line (the one _compute_amounts uses),
            # so a later rate change on the invoice doesn't rewrite posted retentions.
            foreign_rate = record.foreign_currency_rate or record.move_id.foreign_rate
            if not foreign_rate:
                foreign_rate = 1
            if not base_currency_is_vef:
                record.retention_amount = abs((
                    record.invoice_amount
                    * (record.related_percentage_tax_base / 100)
                    * (record.related_percentage_fees / 100)
                ) - record.related_amount_subtract_fees / foreign_rate)
            else:
                record.retention_amount = abs((
                    record.invoice_amount
                    * (record.related_percentage_tax_base / 100)
                    * (record.related_percentage_fees / 100)
                ) - record.related_amount_subtract_fees)

            foreign_retention_base = (
                record.foreign_invoice_amount
                * (record.related_percentage_tax_base / 100)
                * (record.related_percentage_fees / 100)
            )
            # The subtrahend (amount_subtract) is stored in Bs. With VEF as company
            # currency the foreign amount is USD, so it has to be converted too
            # (foreign_rate is Bs per USD); with a foreign base currency the foreign
            # amount is already in Bs.
            foreign_subtract_fees = (
                record.related_amount_subtract_fees / foreign_rate
                if base_currency_is_vef
                else record.related_amount_subtract_fees
            )
            record.foreign_retention_amount = abs(
                foreign_retention_base - foreign_subtract_fees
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
                record.invoice_amount = abs(record.move_id.tax_totals["amount_untaxed"])
                record.foreign_invoice_amount = abs(record.move_id.tax_totals["foreign_amount_untaxed"])

            record.invoice_total = abs(record.move_id.tax_totals["amount_total"])
            record.foreign_invoice_total = abs(record.move_id.tax_totals["foreign_amount_total"])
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
        if self.env.context.get("noonchange", False):
            return
        for line in self.filtered(
            lambda l: not l.retention_id or l.retention_id.type == "out_invoice"
        ):
            self.env.context = self.with_context(noonchange=True).env.context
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

    @api.onchange("foreign_retention_amount", "foreign_invoice_amount")
    def onchange_foreign_retention_amount(self):
        """
        Making sure that the retention amount and the invoice amount are updated when the foreign
        retention amount or the foreign invoice amount are changed on the retention line of the
        customer retentions.

        This is made to be triggered only when the foreign currency is VEF, as this is the only
        case when the foreign retention amount and the foreign iva amount are shown on the views of
        the customer retentions, because the amounts of the retention lines are always shown in VEF.
        """
        if self.env.context.get("noonchange", False):
            return
        for line in self.filtered(
            lambda l: not l.retention_id or l.retention_id.type == "out_invoice"
        ):
            if not line.retention_id or line.retention_id.type_retention in ("islr", "municipal"):
                line.update(
                    {
                        "invoice_amount": line.foreign_invoice_amount
                        * (1 / line.move_id.foreign_rate)
                    }
                )
            self.env.context = self.with_context(noonchange=True).env.context
            line.update(
                {
                    "retention_amount": line.foreign_retention_amount
                    * (1 / line.move_id.foreign_rate)
                }
            )

    @api.constrains(
        "retention_amount",
        "invoice_total",
        "foreign_retention_amount",
        "invoice_amount",
        "foreign_invoice_amount",
    )
    def _constraint_amounts_in_zero(self):
        for record in self:
            if any(
                (
                    record.retention_amount == 0,
                    record.invoice_total == 0,
                    record.foreign_retention_amount == 0,
                    record.invoice_amount == 0,
                    record.foreign_invoice_amount == 0,
                )
            ):
                raise ValidationError(
                    _("You can not create a retention with 0 amount.")
                )

    def check_retention_amount(self):
        for record in self:
            is_vef_the_base_currency = record.env.company.currency_id == record.env.ref("base.VEF")
            is_client_retention = record.retention_id and record.retention_id.type == "out_invoice"
            if (
                is_vef_the_base_currency
                and is_client_retention
                and record.move_id.payment_state not in ("in_payment", "paid")
                and abs(record.retention_amount) > abs(record.move_id.amount_residual)
            ):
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
                if partial.debit_currency_id == self.env.ref("base.VEF")
                else partial.debit_amount_currency * partial.debit_move_id.foreign_inverse_rate
                for partial in partials.filtered(
                    lambda p: p.debit_move_id not in retention_payments.mapped("move_id.line_ids")
                )
            )
            return invoice_paid_amount_not_related_with_retentions
