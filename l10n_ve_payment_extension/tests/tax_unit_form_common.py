"""Form helpers shared by the tax unit tests: they act as a user would."""

import random

from odoo import fields
from odoo.tests import Form

FORM_VIEW = "l10n_ve_payment_extension.view_retention_islr_form_l10n_ve_payment_extension"


class TaxUnitForms:
    """Mixin for `RetentionTestCommon` subclasses that set `usd` and `eur`."""

    def _set_rate(self, currency, day, bolivars, company=None):
        """Add or edit the rate of `day` on the currency form."""
        day = fields.Date.to_date(day)
        company = company or self.company
        with Form(currency.with_company(company)) as form:
            index = self._rate_index(currency, day, company)
            if index is None:
                with form.rate_ids.new() as line:
                    line.name = day
                    line.inverse_company_rate = bolivars
            else:
                with form.rate_ids.edit(index) as line:
                    line.inverse_company_rate = bolivars
        return self._find_rate(currency, day, company)

    def _rate(self, currency, day, bolivars):
        """Rate of one currency, giving the other one a lower rate if it has
        none: a unit needs both."""
        rate = self._set_rate(currency, day, bolivars)
        other = self.eur if currency == self.usd else self.usd
        if not self._find_rate(other, day, self.company):
            self._set_rate(other, day, bolivars / 2)
        return rate

    def _delete_rate(self, currency, day):
        with Form(currency.with_company(self.company)) as form:
            form.rate_ids.remove(
                self._rate_index(currency, fields.Date.to_date(day), self.company)
            )

    def _find_rate(self, currency, day, company):
        return self.env["res.currency.rate"].search([
            ("currency_id", "=", currency.id), ("company_id", "=", company.id),
            ("name", "=", day),
        ])

    def _rate_index(self, currency, day, company):
        return next((
            index for index, rate in enumerate(currency.rate_ids)
            if rate.name == day and rate.company_id == company
        ), None)

    def _unit(self, day):
        return self.env["tax.unit"].search([("available_date", "=", day)])

    def _new_unit(self, value, day):
        with Form(self.env["tax.unit"]) as form:
            form.name = "UT %s" % value
            form.value = value
            form.available_date = fields.Date.to_date(day)
        return form.record

    def _edit(self, record, **values):
        """Change fields on the form of `record` and save it."""
        with Form(record) as form:
            for name, value in values.items():
                setattr(form, name, value)

    def _set_date(self, retention, day):
        with Form(retention, view=FORM_VIEW) as form:
            form.date_accounting = fields.Date.to_date(day)

    def _bill(self, day, generate=False):
        day = fields.Date.to_date(day)
        # The payment needs a USD rate on its date; too low to set the unit.
        if not self._find_rate(self.usd, day, self.company):
            self._rate(self.usd, day, 500.0)
        model = self.env["account.move"].with_context(
            default_move_type="in_invoice", default_journal_id=self.purchase_journal,
        )
        with Form(model) as form:
            form.partner_id = self.partner_pnr_75
            form.invoice_date = day
            form.invoice_date_display = day
            form.date = day
            form.currency_id = self.currency_vef
            form.correlative = str(random.randint(10**13, 10**14 - 1))
        bill = form.record
        with Form(bill) as form:
            with form.invoice_line_ids.new() as line:
                line.product_id = self.product_islr_one
                line.quantity = 1
                line.price_unit = 1000000.0
        bill = form.record
        if generate:
            self._edit(bill, generate_islr_retention=True)
        bill.action_post()
        return bill

    def _retention(self, bill, day):
        """Draft supplier retention of `bill` dated `day`."""
        model = self.env["account.retention"].with_context(
            default_type="in_invoice", default_type_retention="islr",
        )
        with Form(model, view=FORM_VIEW) as form:
            form.partner_id = self.partner_pnr_75
            form.date_accounting = fields.Date.to_date(day)
            with form.retention_line_ids.new() as line:
                line.move_id = bill
                line.payment_concept_id = self.concept_one
        return form.record
