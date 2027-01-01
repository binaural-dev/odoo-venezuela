"""The whole tax unit flow driven through the forms the user works with."""

import random

from freezegun import freeze_time

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import Form, tagged

from odoo.addons.l10n_ve_payment_extension.models import tax_unit as tax_unit_model

from .test_withholding_common_VEF import RetentionTestCommon

DATE_FROM = tax_unit_model.INDEXED_UT_DATE_FROM
FORM_VIEW = "l10n_ve_payment_extension.view_retention_islr_form_l10n_ve_payment_extension"


@tagged("post_install", "-at_install", "l10n_ve_payment_extension", "tax_unit_forms")
@freeze_time("2027-02-15 12:00:00")
class TestTaxUnitForms(RetentionTestCommon):

    def setUp(self):
        super().setUp()
        # Fixture unit away from the dates used here.
        self.tax_unit.available_date = "2024-01-01"
        self.patch(tax_unit_model, "INDEXED_UT_DATE_FROM", DATE_FROM)
        self.usd = self.env.ref("base.USD")
        self.eur = self.env.ref("base.EUR")
        self.eur.active = True
        self.TaxUnit = self.env["tax.unit"]
        with Form(self.islr_tariff) as tariff:
            tariff.apply_subtracting = True

    # ----- helpers, all through forms
    def _set_rate(self, currency, day, bolivars):
        """Add or edit the rate of `day` on the currency form."""
        day = fields.Date.to_date(day)
        with Form(currency.with_company(self.company)) as form:
            rates = currency.rate_ids.filtered(lambda r: r.company_id == self.company)
            index = next(
                (i for i, r in enumerate(currency.rate_ids) if r in rates and r.name == day),
                None,
            )
            if index is None:
                with form.rate_ids.new() as line:
                    line.name = day
                    line.inverse_company_rate = bolivars
            else:
                with form.rate_ids.edit(index) as line:
                    line.inverse_company_rate = bolivars

    def _new_unit(self, value, day):
        with Form(self.TaxUnit) as form:
            form.name = "UT %s" % value
            form.value = value
            form.available_date = fields.Date.to_date(day)
        return form.record

    def _unit(self, day):
        return self.TaxUnit.search([("available_date", "=", day)])

    def _bill(self, day, generate=False):
        day = fields.Date.to_date(day)
        if not self.usd.rate_ids.filtered(
            lambda r: r.name == day and r.company_id == self.company
        ):
            self._set_rate(self.usd, day, 500.0)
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
            with Form(bill) as form:
                form.generate_islr_retention = True
        bill.action_post()
        return bill

    def _retention(self, bill, day):
        """Retention typed by hand on its own form."""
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

    def _assert_unit(self, retention, unit_value):
        line = retention.retention_line_ids
        subtrahend = unit_value * 83.3334 * 0.03
        self.assertAlmostEqual(line.related_amount_subtract_fees, subtrahend, places=2)
        self.assertAlmostEqual(line.retention_amount, 27000.0 - subtrahend, places=2)

    # ----- rates
    def test_01_rates_on_the_currency_form_drive_the_unit(self):
        self._set_rate(self.usd, "2027-02-15", 900.0)
        self._set_rate(self.eur, "2027-02-15", 1000.0)
        unit = self._unit("2027-02-15")
        self.assertAlmostEqual(unit.value, 1000.0, places=4)
        self.assertEqual(unit.rate_currency_id, self.eur)

        self._set_rate(self.eur, "2027-02-15", 1200.0)
        self.assertAlmostEqual(unit.value, 1200.0, places=4)
        self.assertAlmostEqual(
            self.islr_tariff.amount_subtract, 1200.0 * 83.3334 * 0.03, places=2
        )
        self._set_rate(self.eur, "2027-02-15", 100.0)
        self.assertAlmostEqual(unit.value, 900.0, places=4)
        self.assertEqual(unit.rate_currency_id, self.usd)
        history = self.env["fees.retention.history"].search([
            ("tariff_id", "=", self.islr_tariff.id),
        ])
        self.assertTrue({1000.0, 1200.0, 900.0} <= set(history.mapped("tax_unit_value")))

    # ----- tax unit form
    def test_02_the_unit_form_is_locked_from_the_start_date(self):
        for day in ("2026-12-31", "2027-03-01", "2030-01-01"):
            with self.assertRaises(UserError, msg=day):
                self._new_unit(5.0, day)
        manual = self._new_unit(43.0, "2025-06-01")
        with Form(manual) as form:
            form.value = 44.0
        self.assertEqual(manual.value, 44.0)
        with self.assertRaises(UserError):
            with Form(manual) as form:
                form.available_date = fields.Date.to_date("2027-03-01")

        self._set_rate(self.eur, "2027-02-15", 1000.0)
        automatic = self._unit("2027-02-15")
        form = Form(automatic)
        for field, value in (("name", "x"), ("value", 1.0),
                             ("available_date", fields.Date.to_date("2025-01-01"))):
            with self.assertRaises(AssertionError, msg=field):
                setattr(form, field, value)
        with self.assertRaises(UserError):
            automatic.unlink()

    # ----- before the start date
    def test_03_earlier_retentions_take_the_last_unit_before_the_start(self):
        self._new_unit(43.0, "2025-06-01")
        last = self._new_unit(60.0, "2026-12-01")
        self._set_rate(self.eur, "2027-02-15", 2000.0)
        for day in ("2025-07-01", "2026-03-10", "2026-12-30"):
            retention = self._retention(self._bill(day), day)
            self._assert_unit(retention, 60.0)
            retention.action_post()
            self.assertEqual(retention.retention_line_ids.tax_unit_id, last, day)
            self._assert_unit(retention, 60.0)

    # ----- from the start date
    def test_04_the_date_typed_on_the_retention_form_sets_the_unit(self):
        self._set_rate(self.eur, "2027-01-04", 1000.0)
        self._set_rate(self.eur, "2027-02-01", 1500.0)
        self._set_rate(self.eur, "2027-02-15", 2000.0)
        # The payment needs a USD rate on its date; too low to set the unit.
        for day in ("2027-01-04", "2027-02-01", "2027-02-14", "2027-02-15", "2026-12-30"):
            self._set_rate(self.usd, day, 500.0)
        self._new_unit(60.0, "2026-12-01")
        retention = self._retention(self._bill("2026-03-10"), "2027-01-04")
        self._assert_unit(retention, 1000.0)
        for day, value in (("2027-02-14", 1500.0), ("2027-02-15", 2000.0),
                           ("2026-12-30", 60.0), ("2027-02-01", 1500.0)):
            with Form(retention, view=FORM_VIEW) as form:
                form.date_accounting = fields.Date.to_date(day)
            self._assert_unit(retention, value)
        retention.action_post()
        self.assertEqual(retention.retention_line_ids.tax_unit_id, self._unit("2027-02-01"))
        self.assertAlmostEqual(
            retention.payment_ids.amount, 27000.0 - 1500.0 * 83.3334 * 0.03, places=2
        )
        self.assertEqual(retention.payment_ids.date, fields.Date.to_date("2027-02-01"))

    # ----- from the bill
    def test_05_the_retention_of_the_bill_follows_the_edited_rate(self):
        self._set_rate(self.eur, "2027-02-01", 1000.0)
        self.company.create_retentions_of_suppliers_in_draft = True
        draft = self._bill("2027-02-01", generate=True).retention_islr_line_ids.retention_id
        self.assertEqual(draft.state, "draft")
        self._assert_unit(draft, 1000.0)
        self._set_rate(self.eur, "2027-02-01", 1300.0)
        draft.action_post()
        self._assert_unit(draft, 1300.0)
        self.assertEqual(draft.retention_line_ids.tax_unit_value, 1300.0)

        # Once issued, the rate no longer moves it.
        self._set_rate(self.eur, "2027-02-01", 1800.0)
        draft.retention_line_ids.invalidate_recordset()
        self._assert_unit(draft, 1300.0)
        self.assertAlmostEqual(self._unit("2027-02-01").value, 1300.0, places=4)
