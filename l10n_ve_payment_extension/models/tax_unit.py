from odoo import api, models, fields, _
from markupsafe import Markup
from odoo.exceptions import UserError
from odoo.tools import float_compare

# COT reform (Official Gazette 7.120 Extraordinary), seventh transitory
# provision: from 31/12/2026 (withholdings dated earlier keep the previous
# model) until the end of 2028 the tax unit equals
# the official BCV rate of the highest valued currency. From 2029 it follows the
# monthly INPC adjustment, which is not derived from the currency rates.
INDEXED_UT_DATE_FROM = fields.Date.to_date("2026-12-31")
INDEXED_UT_DATE_TO = fields.Date.to_date("2028-12-31")
INDEXED_UT_CURRENCIES = ("base.USD", "base.EUR")

class TaxUnit(models.Model):
    _inherit = "tax.unit"

    available_date = fields.Date(string="Publish Date", store=True, tracking=True, required=True)
    from_currency_rate = fields.Boolean(
        string="Created from Currency Rates", readonly=True, copy=False
    )
    rate_currency_id = fields.Many2one(
        "res.currency", string="Rate Currency", readonly=True, copy=False,
        help="Currency whose official rate set the value of this tax unit.",
    )
    rate_date = fields.Date(string="Rate Date", readonly=True, copy=False)

    def _auto_init(self):
        res = super()._auto_init()
        # Runs on install and update; queued so the tables of the whole module
        # already exist when the units and their history are created.
        self.pool.post_init(self._sync_missing_from_currency_rates)
        return res

    @api.constrains('value', 'available_date')
    def _check_unique_tax_unit(self):
        for record in self:
            if not record.available_date:
                continue
            
            domain_date = [
                ('id', '!=', record.id),
                ('available_date', '=', record.available_date),
            ]
            if self.search_count(domain_date) > 0:
                raise UserError(_("There cannot be two tax units with the same date (%s).") 
                                % record.available_date)

            domain_both = [
                ('id', '!=', record.id),
                ('value', '=', record.value),
                ('available_date', '=', record.available_date),
            ]
            if self.search_count(domain_both) > 0:
                raise UserError(_("Already exists a record with the value  %s for the date %s.") 
                                % (record.value, record.available_date))

    @api.model
    def _get_for_date(self, date):
        """Return the tax unit in force on `date`: the last one published on or
        before it, so weekends and holidays keep the previous value.

        :param date: date of the withholding
        :return: tax.unit record, empty if none was published by then
        """
        return self.search(
            [("available_date", "<=", date)], order="available_date desc, id desc", limit=1
        )

    @api.model
    def _get_first_loaded_by_hand(self):
        """Unit for a date older than every dated one. Never an indexed one:
        those must not reach withholdings dated before the model."""
        return self.search(
            [("from_currency_rate", "=", False)], order="available_date asc, id asc", limit=1
        )

    def _is_used_by_withholdings(self):
        return bool(
            self.env["account.retention.line"].sudo().search_count(
                [("tax_unit_id", "in", self.ids), ("state", "=", "emitted")], limit=1
            )
        )

    @api.model
    def _get_indexed_rates(self, date):
        """Official rate in force on `date` of each currency that can set the
        indexed tax unit, in bolivars per unit.

        Only bolivar companies are read. The tax unit is national, so when
        several of them loaded the same currency the highest value of their
        latest date is taken.

        :return: list of (bolivars per unit, currency, rate date)
        """
        companies = self.env["res.company"].sudo().search([]).filtered(
            lambda company: company.currency_id.is_venezuelan_bolivar()
        )
        rates = []
        for xmlid in INDEXED_UT_CURRENCIES:
            currency = self.env.ref(xmlid)
            domain = [
                ("currency_id", "=", currency.id),
                ("company_id", "in", companies.root_id.ids),
                ("name", "<=", date),
            ]
            latest = self.env["res.currency.rate"].sudo().search(
                domain, order="name desc", limit=1
            )
            if not latest:
                continue
            same_date = self.env["res.currency.rate"].sudo().search(
                domain + [("name", "=", latest.name)]
            )
            # `rate` is units of the currency per bolivar.
            rates.append((max(1.0 / rate.rate for rate in same_date), currency, latest.name))
        return rates

    @api.model
    def _sync_from_currency_rates(self, date):
        """Create, update or drop the automatic tax units from `date` on, after
        a USD or EUR rate of that date changed.

        A tax unit loaded by hand on a date takes precedence over the rates, and
        one already used by an issued withholding is never modified.
        """
        units = self.sudo()
        later = units.search([
            ("from_currency_rate", "=", True), ("available_date", ">=", date),
        ]).mapped("available_date")
        days = {date, *later}
        if date <= INDEXED_UT_DATE_FROM:
            days.add(INDEXED_UT_DATE_FROM)
        for day in sorted(days):
            if INDEXED_UT_DATE_FROM <= day <= INDEXED_UT_DATE_TO:
                units._sync_day_from_currency_rates(day)

    def _sync_day_from_currency_rates(self, day):
        unit = self.search([("available_date", "=", day)], limit=1)
        if unit and not unit.from_currency_rate:
            return
        rates = self._get_indexed_rates(day)
        # The first day of the model opens with the rates in force, even when
        # none was published on it (holiday).
        opening = day == INDEXED_UT_DATE_FROM and rates
        if not opening and not any(rate_date == day for _value, _currency, rate_date in rates):
            # No rate is published on this day anymore.
            if unit and not unit._is_used_by_withholdings():
                unit._drop_automatic()
            return
        value, currency, rate_date = max(rates, key=lambda rate: rate[0])
        value = round(value, 4)
        if not unit:
            previous = self._get_for_date(day)
            if previous and float_compare(previous.value, value, precision_digits=4) == 0:
                return
            self.create({
                "name": "U.T. BCV (%s)" % currency.name,
                "value": value,
                "available_date": day,
                "from_currency_rate": True,
                "rate_currency_id": currency.id,
                "rate_date": rate_date,
            })
        elif (
            float_compare(unit.value, value, precision_digits=4) != 0
            or unit.rate_currency_id != currency
        ):
            if unit._is_used_by_withholdings():
                unit.message_post(body=_(
                    "The currency rates changed (new value: %s), but this tax unit is "
                    "used by issued withholdings and was not modified."
                ) % value)
                return
            super(TaxUnit, unit).write({
                "name": "U.T. BCV (%s)" % currency.name, "value": value,
                "rate_currency_id": currency.id, "rate_date": rate_date,
            })
            self.env["fees.retention"]._record_subtrahend_history(units=unit)
            self._update_active_status()

    def _drop_automatic(self):
        """Delete automatic tax units no withholding uses, moving the tariffs
        that point to them to another unit first.
        """
        unused = self.filtered(lambda unit: not unit._is_used_by_withholdings())
        if not unused:
            return
        remaining = self.search(
            [("id", "not in", unused.ids), ("available_date", "!=", False)],
            order="available_date desc, id desc", limit=1,
        ) or self.search([("id", "not in", unused.ids)], limit=1)
        if not remaining:
            return
        self.env["fees.retention"].sudo().search(
            [("tax_unit_ids", "in", unused.ids)]
        ).write({"tax_unit_ids": remaining.id})
        self.env.flush_all()
        unused.unlink()
        remaining._update_active_status()

    @api.model
    def _sync_missing_from_currency_rates(self):
        """Create the units still missing since the start of the model, for the
        rates loaded before this module was installed or updated. Run on both
        and daily.
        """
        rates = self.env["res.currency.rate"].sudo().search([
            ("currency_id", "in", [self.env.ref(xmlid).id for xmlid in INDEXED_UT_CURRENCIES]),
            ("name", ">=", INDEXED_UT_DATE_FROM),
            ("name", "<=", INDEXED_UT_DATE_TO),
        ])
        days = set(rates.mapped("name"))
        # The first day opens with the rates in force, once it has arrived.
        if INDEXED_UT_DATE_FROM <= fields.Date.context_today(self):
            days.add(INDEXED_UT_DATE_FROM)
        loaded = self.sudo().search([("available_date", ">=", INDEXED_UT_DATE_FROM)])
        for day in sorted(days.difference(loaded.mapped("available_date"))):
            if day <= INDEXED_UT_DATE_TO:
                self.sudo()._sync_day_from_currency_rates(day)
        self.search([], limit=1)._update_active_status()

    @api.model
    def _cron_refresh_active_tax_unit(self):
        """A tax unit loaded in advance becomes active on its publish date."""
        self._sync_missing_from_currency_rates()

    @api.ondelete(at_uninstall=False)
    def _unlink_except_used(self):
        if self._is_used_by_withholdings():
            raise UserError(_("You cannot delete a tax unit used by an issued withholding."))

    @api.model_create_multi
    def create(self, vals_list):
        # A tax unit loaded by hand replaces the unused automatic one of its date.
        manual_dates = [
            vals["available_date"] for vals in vals_list
            if vals.get("available_date") and not vals.get("from_currency_rate")
        ]
        if manual_dates:
            automatic = self.sudo().search([
                ("from_currency_rate", "=", True), ("available_date", "in", manual_dates),
            ])
            automatic._drop_automatic()
        records = super(TaxUnit, self).create(vals_list)
        self.env["fees.retention"]._record_subtrahend_history(units=records)
        for record in records:
            record._update_active_status()
        return records

    def write(self, vals):
        if ("value" in vals or "available_date" in vals) and self._is_used_by_withholdings():
            raise UserError(_(
                "You cannot change a tax unit used by an issued withholding. "
                "Create a new one with its own publish date."
            ))
        res = super(TaxUnit, self).write(vals)
        if "value" in vals or "available_date" in vals:
            self.env["fees.retention"]._record_subtrahend_history(units=self)

        if 'value' in vals:
            for record in self:
                if not record.status:
                    continue

                retentions = self.env['fees.retention'].search([])

                for ret in retentions:
                    ret.tax_unit_ids = record.id

                    if hasattr(ret, '_compute_amount_subtract'):
                        ret._compute_amount_subtract()

                    
                    message = Markup(_(
                        "<strong>Update Tax Unit:</strong> %s<br/>"
                        "<strong>Tariff:</strong> %s<br/>"
                        "<strong>Value of the unit:</strong> %s<br/>"
                        "<strong>New subtracted value:</strong> %s"
                    )) % (
                        record.name, 
                        ret.name or '', 
                        record.value, 
                        f"{ret.amount_subtract:,.2f}"
                    )
                    self.message_post(body=message)

                    message = Markup(_(
                        "<strong>Update Tariff:</strong> %s<br/>"
                        "<strong>Tariff:</strong> %s<br/>"
                        "<strong>Value of the unit:</strong> %s<br/>"
                        "<strong>New subtracted value:</strong> %s"
                    )) % (
                        record.name, 
                        ret.name or '', 
                        record.value, 
                        f"{ret.amount_subtract:,.2f}"
                    )

                    ret.message_post(body=message)

        if 'available_date' in vals or 'status' in vals:
            self._update_active_status()

        return res

    def _update_active_status(self):
        """ Lógica para que solo el registro con fecha mayor sea True """
        latest_record = self._get_for_date(fields.Date.context_today(self))
        if latest_record:
            all_records = self.search([])
            for rec in all_records:
                new_status = (rec.id == latest_record.id)
                if rec.status != new_status:
                    super(TaxUnit, rec).write({'status': new_status})

            self._trigger_retention_update(latest_record)


    def _trigger_retention_update(self, tax_unit_record):
        retentions = self.env['fees.retention'].search([])
        retentions.write({'tax_unit_ids': tax_unit_record.id})
        for ret in retentions:

            if hasattr(ret, '_compute_amount_subtract'):
                ret._compute_amount_subtract()
            message = Markup(_(
                "<strong>Updating by new Active Tax Unit</strong><br/>"
                "<strong>Unit:</strong> %s<br/>"
                "<strong>New Value:</strong> %s<br/>"
                "<strong>New Subtraction:</strong> %s"
            )) % (
                tax_unit_record.name,
                tax_unit_record.value,
                f"{ret.amount_subtract:,.2f}"
            )
            ret.message_post(body=message)
