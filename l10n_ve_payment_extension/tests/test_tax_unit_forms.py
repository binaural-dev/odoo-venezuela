"""The whole tax unit flow driven through the forms the user works with."""

from freezegun import freeze_time

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import Form, tagged

from odoo.addons.l10n_ve_payment_extension.models import tax_unit as tax_unit_model

from .tax_unit_form_common import FORM_VIEW, TaxUnitForms
from .test_withholding_common_VEF import RetentionTestCommon

DATE_FROM = tax_unit_model.INDEXED_UT_DATE_FROM


@tagged("post_install", "-at_install", "l10n_ve_payment_extension", "tax_unit_forms")
@freeze_time("2027-02-15 12:00:00")
class TestTaxUnitForms(TaxUnitForms, RetentionTestCommon):

    def setUp(self):
        super().setUp()
        # Fixture unit away from the dates used here.
        self._edit(self.tax_unit, available_date=fields.Date.to_date("2024-01-01"))
        self.patch(tax_unit_model, "INDEXED_UT_DATE_FROM", DATE_FROM)
        self.usd = self.env.ref("base.USD")
        self.eur = self.env.ref("base.EUR")
        self.eur.active = True
        self.TaxUnit = self.env["tax.unit"]
        self._edit(self.islr_tariff, apply_subtracting=True)

    def _assert_unit(self, retention, unit_value):
        line = retention.retention_line_ids
        subtrahend = unit_value * 83.3334 * 0.03
        self.assertAlmostEqual(line.related_amount_subtract_fees, subtrahend, places=2)
        self.assertAlmostEqual(line.retention_amount, 27000.0 - subtrahend, places=2)

    # ----- rates
    def test_01_rates_on_the_currency_form_drive_the_unit(self):
        self._rate(self.usd, "2027-02-15", 900.0)
        self._rate(self.eur, "2027-02-15", 1000.0)
        unit = self._unit("2027-02-15")
        self.assertAlmostEqual(unit.value, 1000.0, places=4)
        self.assertEqual(unit.rate_currency_id, self.eur)

        self._rate(self.eur, "2027-02-15", 1200.0)
        self.assertAlmostEqual(unit.value, 1200.0, places=4)
        self.assertAlmostEqual(
            self.islr_tariff.amount_subtract, 1200.0 * 83.3334 * 0.03, places=2
        )
        self._rate(self.eur, "2027-02-15", 100.0)
        self.assertAlmostEqual(unit.value, 900.0, places=4)
        self.assertEqual(unit.rate_currency_id, self.usd)
        # The history follows the unit: no row of that date keeps an older value.
        history = self.env["fees.retention.history"].search([
            ("tariff_id", "=", self.islr_tariff.id), ("date", ">=", "2027-02-15"),
        ])
        self.assertEqual(set(history.mapped("tax_unit_value")), {900.0})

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

        self._rate(self.eur, "2027-02-15", 1000.0)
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
        self._rate(self.eur, "2027-02-15", 2000.0)
        for day in ("2025-07-01", "2026-03-10", "2026-12-30"):
            retention = self._retention(self._bill(day), day)
            self._assert_unit(retention, 60.0)
            retention.action_post()
            line = retention.retention_line_ids
            self.assertEqual(line._get_history_row().tax_unit_value, last.value, day)
            self._assert_unit(retention, 60.0)

    # ----- from the start date
    def test_04_the_date_typed_on_the_retention_form_sets_the_unit(self):
        self._rate(self.eur, "2027-01-04", 1000.0)
        self._rate(self.eur, "2027-02-01", 1500.0)
        # Same value as the unit in force: no unit of its own.
        self._rate(self.eur, "2027-02-14", 1500.0)
        self._rate(self.eur, "2027-02-15", 2000.0)
        # The payment needs a USD rate on its date; too low to set the unit.
        for day in ("2027-01-04", "2027-02-01", "2027-02-14", "2027-02-15", "2026-12-30"):
            self._rate(self.usd, day, 500.0)
        self._new_unit(60.0, "2026-12-01")
        retention = self._retention(self._bill("2026-03-10"), "2027-01-04")
        self._assert_unit(retention, 1000.0)
        for day, value in (("2027-02-14", 1500.0), ("2027-02-15", 2000.0),
                           ("2026-12-30", 60.0), ("2027-02-01", 1500.0)):
            with Form(retention, view=FORM_VIEW) as form:
                form.date_accounting = fields.Date.to_date(day)
            self._assert_unit(retention, value)
        retention.action_post()
        line = retention.retention_line_ids
        self.assertEqual(
            line._get_history_row().tax_unit_value,
            self._unit("2027-02-01").value,
        )
        self.assertAlmostEqual(
            retention.payment_ids.amount, 27000.0 - 1500.0 * 83.3334 * 0.03, places=2
        )
        self.assertEqual(retention.payment_ids.date, fields.Date.to_date("2027-02-01"))

    # ----- from the bill
    def test_05_the_retention_of_the_bill_follows_the_edited_rate(self):
        self._rate(self.eur, "2027-02-01", 1000.0)
        self.company.create_retentions_of_suppliers_in_draft = True
        draft = self._bill("2027-02-01", generate=True).retention_islr_line_ids.retention_id
        self.assertEqual(draft.state, "draft")
        self._assert_unit(draft, 1000.0)
        self._rate(self.eur, "2027-02-01", 1300.0)
        draft.action_post()
        self._assert_unit(draft, 1300.0)
        self.assertEqual(draft.retention_line_ids._get_history_row().tax_unit_value, 1300.0)

        # Once issued, the rate no longer moves it.
        self._rate(self.eur, "2027-02-01", 1800.0)
        draft.retention_line_ids.invalidate_recordset()
        self._assert_unit(draft, 1300.0)
        self.assertAlmostEqual(self._unit("2027-02-01").value, 1300.0, places=4)
