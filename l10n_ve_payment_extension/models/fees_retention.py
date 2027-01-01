import logging
from odoo import api, models, fields, _
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare

from .tax_unit import INDEXED_UT_DATE_FROM

_logger = logging.getLogger(__name__)


class FeesRetention(models.Model):
    _name = "fees.retention"
    _description = "Fees"
    _inherit = ["mail.thread", "mail.activity.mixin"]

    name = fields.Char(string="Description", required=True, store=True)
    percentage = fields.Float(string="Fees percentage", store=True)
    subtract_money = fields.Float(string="Quantity to subtract to fees", store=True)
    amount_subtract = fields.Float(
        string="Subtract mount", compute="_compute_amount_subtract", store=True
    )
    apply_subtracting = fields.Boolean(string="Subtract apply?", default=False, store=True)
    accumulated_rate = fields.Boolean(string="Rate accumulated?", default=False, store=True)
    status = fields.Boolean(default=True, string="Is active?", tracking=True)
    tax_unit_ids = fields.Many2one(
        "tax.unit", string="Tax Unit", required=True, domain=[("status", "=", True)],tracking=True
    )
    accumulated_rate_ids = fields.One2many(
        comodel_name="accumulated.fees", inverse_name="fees_id", string="Accumulated fees"
    )

    history_ids = fields.One2many(
        "fees.retention.history", "tariff_id", string="Subtrahend History", readonly=True
    )

    def _get_percentage_at(self, date, tier=None):
        """Percentage in force on `date` according to the history. Dates older
        than the history take its first row."""
        self.ensure_one()
        history = self.env["fees.retention.history"].sudo()
        domain = [("tariff_id", "=", self.id), ("tier", "=", tier.name if tier else False)]
        row = history.search(domain + [("date", "<=", date)], limit=1) or history.search(
            domain, order="date asc, id asc", limit=1
        )
        return row.percentage if row else (tier or self).percentage

    def _get_subtrahend_amount(self, unit_value, percentage, tier=None):
        """The only formula of the subtrahend. Decree 1808: tax unit * 83.3334 *
        tariff percentage; an accumulated tier states its own in tax units.
        """
        if tier:
            return tier.subtract_ut * unit_value
        return unit_value * 83.3334 * percentage / 100

    def _get_history_row(self, date, tier=None):
        """History row that applies to a withholding dated `date`."""
        self.ensure_one()
        TaxUnit = self.env["tax.unit"]
        model_date = TaxUnit._get_history_date(date)
        history = self.env["fees.retention.history"].sudo()
        domain = [("tariff_id", "=", self.id)]
        # An accumulated tariff only has tier rows, all with the same unit: any
        # of them tells the unit when no tier is asked for.
        if tier or not self.accumulated_rate:
            domain.append(("tier", "=", tier.name if tier else False))
        row = history.search(domain + [("date", "<=", model_date)], limit=1)
        if row:
            return row
        # Older than the whole history: its first row, never an indexed unit
        # for a withholding previous to the model.
        if model_date < INDEXED_UT_DATE_FROM:
            domain += [("tax_unit_date", "<", INDEXED_UT_DATE_FROM)]
        return history.search(domain, order="date asc, id asc", limit=1)

    def _get_subtrahend_values(self, unit, date=None):
        """Subtrahend of the tariff with `unit`: one entry, or one per tier."""
        self.ensure_one()
        # A unit loaded for a past date takes the percentage of that date.
        def percentage(tier=None):
            if date:
                return self._get_percentage_at(date, tier)
            return (tier or self).percentage

        if self.accumulated_rate:
            return [
                (tier.name, percentage(tier), self._get_subtrahend_amount(unit.value, 0, tier))
                for tier in self.accumulated_rate_ids.sorted("start")
            ]
        current = percentage()
        amount = self._get_subtrahend_amount(unit.value, current)
        return [(False, current, amount)]

    def _record_subtrahend_history(self, units=None, dates=None, only_missing=False):
        """Add the history rows that changed.

        :param units: tax units just loaded or changed, of any date: each row
            applies from the date of its unit. Without them the tariffs changed,
            and the row applies from today with the unit in force.
        """
        history = self.env["fees.retention.history"].sudo()
        today = fields.Date.context_today(self)
        tariffs = self or self.search([])
        from_units = units is not None or dates is not None
        if dates is not None:
            entries = [
                (tariff, self.env["tax.unit"]._get_for_date(date), date)
                for date in sorted(dates)
                for tariff in tariffs
            ]
            entries = [entry for entry in entries if entry[1]]
        elif units is None:
            units = self.env["tax.unit"]._get_for_date(today)
            entries = [(tariff, units or tariff.tax_unit_ids, today) for tariff in tariffs]
            # Units loaded ahead of their date take the new percentage too.
            ahead = self.env["tax.unit"].search([("available_date", ">", today)])
            entries += [
                (tariff, unit, unit.available_date) for unit in ahead for tariff in tariffs
            ]
        else:
            entries = [
                (tariff, unit, unit.available_date)
                for unit in units.filtered("available_date").sorted("available_date")
                for tariff in tariffs
            ]
        for tariff, unit, date in entries:
            values = tariff._get_subtrahend_values(unit, date if from_units else None)
            for tier, percentage, amount in values:
                last = history.search([
                    ("tariff_id", "=", tariff.id), ("tier", "=", tier), ("date", "<=", date),
                ], limit=1)
                if last and only_missing and float_compare(
                    last.tax_unit_value, unit.value, precision_digits=4
                ) == 0:
                    continue
                if last and (
                    float_compare(last.amount_subtract, amount, precision_digits=2) == 0
                    and float_compare(last.tax_unit_value, unit.value, precision_digits=4) == 0
                    and float_compare(last.percentage, percentage, precision_digits=2) == 0
                ):
                    continue
                history.create({
                    "tariff_id": tariff.id,
                    "date": date,
                    "tax_unit_value": unit.value,
                    "tax_unit_date": unit.available_date,
                    "currency_id": unit.rate_currency_id.id,
                    "tier": tier,
                    "percentage": percentage,
                    "amount_subtract": amount,
                })

    def _backfill_subtrahend_history(self):
        """Add the rows missing for the units already published, without
        rewriting the ones recorded when they applied.
        """
        tariffs = self or self.search([])
        units = self.env["tax.unit"].search([("available_date", "!=", False)])
        tariffs._record_subtrahend_history(units=units, only_missing=True)
        tariffs._record_subtrahend_history()

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._backfill_subtrahend_history()
        return records

    def write(self, vals):
        res = super().write(vals)
        if self and {
            "tax_unit_ids", "percentage", "apply_subtracting",
            "accumulated_rate", "accumulated_rate_ids",
        } & set(vals):
            if "accumulated_rate_ids" in vals or "accumulated_rate" in vals:
                # New tiers need their rows for the published units too.
                self._backfill_subtrahend_history()
            else:
                self._record_subtrahend_history()
        return res

    @api.constrains("accumulated_rate_ids", "percentage")
    def _check_data_accumulated(self):
        if self.accumulated_rate and not len(self.accumulated_rate_ids):
            raise ValidationError(_("You must enter the accumulated fees.\n"))
        if self.percentage < 0:
            raise ValidationError(_("The rate percentage cannot be negative.\n"))

    @api.constrains("accumulated_rate", "accumulated_rate_ids")
    def _check_accumulated_tiers_continuity(self):
        """Every tier but the last needs an upper limit, and limits must grow.

        The tier is picked by its upper limit (`stop`), so a missing or
        out-of-order limit would leave a base amount without a tier.
        """
        for record in self.filtered("accumulated_rate"):
            tiers = record.accumulated_rate_ids.sorted("start")
            previous_stop = 0.0
            for tier in tiers[:-1]:
                if tier.stop <= previous_stop:
                    raise ValidationError(
                        _(
                            "Tier '%(name)s' must have an upper limit greater than the "
                            "previous tier's, otherwise some amounts would have no rate.",
                            name=tier.name,
                        )
                    )
                previous_stop = tier.stop
            if tiers and tiers[-1].stop:
                raise ValidationError(
                    _("The last tier must have no upper limit (leave 'stop' empty).")
                )

    def get_accumulated_rate(self, base_ut):
        """Return the accumulated tier (accumulated.fees) that applies to `base_ut`.

        Tiers are contiguous: a tier covers everything above the previous
        tier's `stop` up to its own `stop` (inclusive), and the tier without
        `stop` is open-ended. `start` is only informative, so a configuration
        such as 0-2000 / 2001-3000 does not leave 2000 < base < 2001 uncovered
        (Decreto 1.808, art. 9 parágrafo primero: "hasta", "entre ... hasta",
        "por el monto que exceda de").

        :param float base_ut: taxable base expressed in tax units
        :return: the matching tier, or an empty recordset if base_ut < 0
        """
        self.ensure_one()
        if base_ut < 0:
            return self.env["accumulated.fees"]
        for tier in self.accumulated_rate_ids.sorted("start"):
            if not tier.stop or base_ut <= tier.stop:
                return tier
        return self.env["accumulated.fees"]

    @api.depends("apply_subtracting", "percentage", "tax_unit_ids", "tax_unit_ids.value")
    def _compute_amount_subtract(self):
        for record in self:
            if record.apply_subtracting:
                record.amount_subtract = record._get_subtrahend_amount(
                    record.tax_unit_ids.value, record.percentage
                )
            else:
                record.amount_subtract = 0

    @api.onchange("percentage")
    def onchange_percentage(self):
        if self.percentage > 100:
            return {
                "warning": {
                    "title": _("Error in the fees percentage field"),
                    "message": _("The percentage of fees cannot be greater than 100%.\n"),
                },
                "value": {"percentage": 0},
            }
