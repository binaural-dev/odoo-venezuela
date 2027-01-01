from datetime import date

from freezegun import freeze_time

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import Form, tagged

from odoo.addons.l10n_ve_payment_extension.models import tax_unit as tax_unit_model

from .test_withholding_common_VEF import RetentionTestCommon

DATE_FROM = tax_unit_model.INDEXED_UT_DATE_FROM


@tagged("post_install", "-at_install", "l10n_ve_payment_extension", "tax_unit_rates")
@freeze_time("2027-02-15 12:00:00")
class TestTaxUnitFromRates(RetentionTestCommon):
    """The indexed tax unit follows the highest of the USD and EUR official rates."""

    def setUp(self):
        super().setUp()
        # Move the fixture unit away from the dates used here, before the model
        # locks the units of its period.
        self.tax_unit.available_date = "2025-06-01"
        self.patch(tax_unit_model, "INDEXED_UT_DATE_FROM", DATE_FROM)
        self.usd = self.env.ref("base.USD")
        self.eur = self.env.ref("base.EUR")
        self.eur.active = True
        self.TaxUnit = self.env["tax.unit"]

    def _rate(self, currency, day, bolivars):
        return self.env["res.currency.rate"].create({
            "currency_id": currency.id,
            "company_id": self.company.id,
            "name": day,
            "rate": 1.0 / bolivars,
        })

    def _unit(self, day):
        return self.TaxUnit.search([("available_date", "=", day)])

    def test_01_highest_currency_sets_the_unit(self):
        self._rate(self.usd, "2027-02-01", 1000.0)
        self.assertEqual(self._unit("2027-02-01").value, 1000.0)
        self._rate(self.eur, "2027-02-01", 1100.0)
        self.assertEqual(len(self._unit("2027-02-01")), 1)
        self.assertEqual(self._unit("2027-02-01").value, 1100.0)
        self.assertEqual(self._unit("2027-02-01").rate_currency_id, self.eur)
        self.assertEqual(self._unit("2027-02-01").rate_date, fields.Date.to_date("2027-02-01"))

        self._rate(self.usd, "2027-02-02", 1200.0)
        self.assertEqual(self._unit("2027-02-02").value, 1200.0)

    def test_02_unit_in_force_updates_the_subtrahends(self):
        self._rate(self.eur, "2027-02-15", 2000.0)
        unit = self._unit("2027-02-15")
        self.assertTrue(unit.status)
        tariff = self.env.ref(
            "l10n_ve_payment_extension.fees_retention_data_substrat_l10n_ve_payment_extension"
        )
        self.assertEqual(tariff.tax_unit_ids, unit)
        self.assertAlmostEqual(tariff.amount_subtract, 2000.0 * 83.3334 * 0.03, places=2)

    def test_03_a_corrected_or_deleted_rate_is_followed(self):
        self._rate(self.usd, "2027-02-03", 1000.0)
        euro = self._rate(self.eur, "2027-02-03", 1100.0)
        euro.rate = 1.0 / 1150.0
        self.assertEqual(self._unit("2027-02-03").value, 1150.0)
        euro.unlink()
        self.assertEqual(self._unit("2027-02-03").value, 1000.0)

    def test_04_same_value_does_not_create_a_unit(self):
        self._rate(self.eur, "2027-02-04", 1100.0)
        self._rate(self.usd, "2027-02-05", 900.0)
        self.assertFalse(self._unit("2027-02-05"))

    def _legacy_unit(self, day):
        """Unit loaded by hand before the module locked the period."""
        self.patch(tax_unit_model, "INDEXED_UT_DATE_FROM", date.max)
        unit = self.TaxUnit.create({"name": "Manual", "value": 555.0, "available_date": day})
        self.patch(tax_unit_model, "INDEXED_UT_DATE_FROM", DATE_FROM)
        unit.invalidate_recordset()
        return unit

    def test_05_the_units_of_the_period_only_come_from_the_rates(self):
        vals = {"name": "Manual", "value": 555.0, "available_date": "2027-02-08"}
        with self.assertRaises(UserError):
            self.TaxUnit.create(vals)
        self._rate(self.eur, "2027-02-08", 1100.0)
        unit = self._unit("2027-02-08")
        self.assertTrue(unit.is_indexed_period)
        for change in ({"value": 1.0}, {"name": "x"}, {"available_date": "2026-02-08"}):
            with self.assertRaises(UserError):
                unit.write(change)
        with self.assertRaises(UserError):
            unit.unlink()
        with self.assertRaises(UserError):
            self.tax_unit.with_context(indexed_ut_sync=True).write(
                {"available_date": "2027-03-01"}
            )
        with Form(unit) as form:
            with self.assertRaises(AssertionError):
                form.value = 1.0
        with self.assertRaises(UserError):
            self.TaxUnit.create(dict(vals, available_date="2029-01-02"))

    def test_05b_the_rate_takes_over_a_unit_loaded_by_hand_before(self):
        legacy = self._legacy_unit("2027-02-09")
        self._rate(self.eur, "2027-02-09", 1100.0)
        self.assertEqual(self._unit("2027-02-09"), legacy)
        self.assertTrue(legacy.from_currency_rate)
        self.assertAlmostEqual(legacy.value, 1100.0, places=4)

    def test_06_dates_outside_the_indexation_period_are_ignored(self):
        self._rate(self.eur, "2026-12-30", 1100.0)
        self._rate(self.eur, "2029-01-02", 1200.0)
        self.assertFalse(self._unit("2026-12-30"))
        self.assertAlmostEqual(self._unit("2029-01-02").value, 1200.0, places=4)

    def test_07_a_unit_used_by_a_withholding_is_not_modified(self):
        euro = self._rate(self.eur, "2027-02-15", 1100.0)
        unit = self._unit("2027-02-15")
        invoice = self._create_invoice_islr(
            1000000.0, self.partner_pnr_75, "in_invoice", self.purchase_journal
        )
        invoice.generate_islr_retention = True
        invoice.action_post()
        self.assertEqual(invoice.retention_islr_line_ids.tax_unit_id, unit)
        euro.rate = 1.0 / 1300.0
        self.assertEqual(unit.value, 1100.0)
        self.assertIn("1300", unit.message_ids[0].body)

    def test_07b_a_rate_edited_by_hand_updates_unit_and_subtrahend(self):
        euro = self._rate(self.eur, "2027-02-15", 1100.0)
        unit = self._unit("2027-02-15")
        self.islr_tariff.apply_subtracting = True
        history = self.env["fees.retention.history"]
        with Form(euro) as form:
            form.inverse_company_rate = 1300.0
        self.assertAlmostEqual(unit.value, 1300.0, places=4)
        self.assertAlmostEqual(
            self.islr_tariff.amount_subtract, 1300.0 * 83.3334 * 0.03, places=2
        )
        self.assertTrue(history.search([
            ("tariff_id", "=", self.islr_tariff.id),
            ("tax_unit_value", "=", unit.value),
        ]))

    def _draft_retention_of_an_old_bill(self):
        self._rate(self.usd, "2027-02-01", 900.0)
        self._rate(self.eur, "2027-02-01", 1000.0)
        self._rate(self.eur, "2027-02-15", 2000.0)
        self.company.create_retentions_of_suppliers_in_draft = True
        self.islr_tariff.apply_subtracting = True
        invoice = self._create_invoice_islr(
            1000000.0, self.partner_pnr_75, "in_invoice", self.purchase_journal
        )
        invoice.write({
            "invoice_date_display": "2027-02-01",
            "invoice_date": "2027-02-01",
            "date": "2027-02-01",
        })
        invoice.generate_islr_retention = True
        invoice.action_post()
        return invoice.retention_islr_line_ids.retention_id

    def _assert_amounts(self, retention, unit_value):
        line = retention.retention_line_ids
        subtrahend = unit_value * 83.3334 * 0.03
        self.assertAlmostEqual(line.related_amount_subtract_fees, subtrahend, places=2)
        self.assertAlmostEqual(line.retention_amount, 27000.0 - subtrahend, places=2)

    def test_08_changing_the_date_recalculates_the_subtrahend(self):
        retention = self._draft_retention_of_an_old_bill()
        self._assert_amounts(retention, 2000.0)

        retention.date_accounting = "2027-02-01"
        self._assert_amounts(retention, 1000.0)
        retention.date_accounting = "2027-02-15"
        self._assert_amounts(retention, 2000.0)
        retention.date_accounting = "2027-02-01"

        retention.action_post()
        self._assert_amounts(retention, 1000.0)
        self.assertEqual(retention.retention_line_ids.tax_unit_value, 1000.0)
        self.assertAlmostEqual(
            retention.payment_ids.amount, 27000.0 - 1000.0 * 83.3334 * 0.03, places=2
        )
        self.assertEqual(retention.payment_ids.date, fields.Date.to_date("2027-02-01"))

    def test_09_the_form_shows_the_amounts_of_the_new_date(self):
        retention = self._draft_retention_of_an_old_bill()
        with Form(retention) as form:
            form.date_accounting = fields.Date.to_date("2027-02-01")
        self._assert_amounts(retention, 1000.0)

    def test_09b_a_corrected_rate_of_the_date_applies_on_approval(self):
        retention = self._draft_retention_of_an_old_bill()
        self.env["res.currency.rate"].search([
            ("currency_id", "=", self.eur.id), ("name", "=", "2027-02-15"),
        ]).rate = 1.0 / 2400.0

        retention.action_post()
        self._assert_amounts(retention, 2400.0)
        self.assertEqual(retention.retention_line_ids.tax_unit_value, 2400.0)

    def test_10_the_subtrahends_of_a_tariff_are_kept(self):
        tariff = self.env.ref(
            "l10n_ve_payment_extension.fees_retention_data_substrat_l10n_ve_payment_extension"
        )
        History = self.env["fees.retention.history"]
        domain = [("tariff_id", "=", tariff.id)]
        before = History.search_count(domain)

        self._rate(self.eur, "2027-02-10", 1000.0)
        self._rate(self.eur, "2027-02-15", 2000.0)
        rows = History.search(domain, order="id")[before:]

        self.assertEqual(rows.mapped("tax_unit_value"), [1000.0, 2000.0])
        self.assertEqual(rows.currency_id, self.eur)
        self.assertAlmostEqual(rows[0].amount_subtract, 1000.0 * 83.3334 * 0.03, places=2)
        self.assertAlmostEqual(rows[1].amount_subtract, 2000.0 * 83.3334 * 0.03, places=2)
        tariff.write({"tax_unit_ids": tariff.tax_unit_ids.id})
        self.assertEqual(History.search_count(domain), before + 2)

    def test_11_a_rate_loaded_late_is_kept_in_the_history_of_its_date(self):
        tariff = self.env.ref(
            "l10n_ve_payment_extension.fees_retention_data_substrat_l10n_ve_payment_extension"
        )
        self._rate(self.eur, "2027-02-15", 2000.0)
        self._rate(self.usd, "2027-02-10", 900.0)
        self._rate(self.eur, "2027-02-10", 1500.0)

        row = self.env["fees.retention.history"].search(
            [("tariff_id", "=", tariff.id), ("date", "=", "2027-02-10")]
        )[:1]  # the newest row of a date is the one that applies
        self.assertEqual(row.tax_unit_value, 1500.0)
        self.assertAlmostEqual(row.amount_subtract, 1500.0 * 83.3334 * 0.03, places=2)
        # The one of today keeps ruling the tariff.
        self.assertEqual(tariff.tax_unit_ids.value, 2000.0)

    def test_12_a_unit_previous_to_the_model_can_be_corrected_while_unused(self):
        self.tax_unit.value = 44.0
        self.assertEqual(self.tax_unit.value, 44.0)

    def _manual_retention_on(self, day):
        invoice = self._create_invoice_islr(
            1000000.0, self.partner_pnr_75, "in_invoice", self.purchase_journal
        )
        invoice.write({"invoice_date_display": day, "invoice_date": day, "date": day})
        invoice.action_post()
        with Form(
            self.env["account.retention"].with_context(
                default_type="in_invoice", default_type_retention="islr",
            ),
            view="l10n_ve_payment_extension.view_retention_islr_form_l10n_ve_payment_extension",
        ) as form:
            form.partner_id = self.partner_pnr_75
            form.date_accounting = fields.Date.to_date(day)
            with form.retention_line_ids.new() as line:
                line.move_id = invoice
                line.payment_concept_id = self.concept_one
        return form.save()

    def test_13_a_retention_of_2026_keeps_the_previous_model(self):
        self.islr_tariff.apply_subtracting = True
        self._rate(self.usd, "2026-12-20", 800.0)
        self._rate(self.eur, "2027-02-15", 2000.0)

        retention = self._manual_retention_on("2026-12-20")
        retention.action_post()

        line = retention.retention_line_ids
        self.assertEqual(line.tax_unit_id, self.tax_unit)
        self.assertAlmostEqual(
            line.related_amount_subtract_fees,
            self.tax_unit.value * 83.3334 * 0.03, places=2,
        )

    def test_14_the_first_day_opens_with_the_rates_in_force(self):
        self._rate(self.eur, "2026-12-29", 1010.0)
        self.assertFalse(self._unit("2026-12-29"))
        self.assertEqual(self._unit("2026-12-31").value, 1010.0)

    def test_15_a_retention_dated_back_uses_the_percentage_of_its_date(self):
        self.islr_tariff.apply_subtracting = True
        self._rate(self.usd, "2027-02-01", 900.0)
        self._rate(self.eur, "2027-02-01", 1000.0)
        self.islr_tariff.percentage = 5.0

        old = self._manual_retention_on("2027-02-01").retention_line_ids
        self.assertEqual(old.related_percentage_fees, 3.0)
        self.assertAlmostEqual(old.related_amount_subtract_fees, 1000.0 * 83.3334 * 0.03, places=2)
        self.assertAlmostEqual(old.retention_amount, 27000.0 - 1000.0 * 83.3334 * 0.03, places=2)

        today = self._manual_retention_on("2027-02-15").retention_line_ids
        self.assertEqual(today.related_percentage_fees, 5.0)

    def test_16_only_bolivar_companies_set_the_unit(self):
        Company = self.env["res.company"]
        independent = Company.create({
            "name": "Independent", "currency_id": self.company.currency_id.id,
        })
        foreign = Company.create({
            "name": "Foreign", "currency_id": self.env.ref("base.USD").id,
        })

        self.env["res.currency.rate"].create({
            "currency_id": self.eur.id, "company_id": foreign.id,
            "name": "2027-02-11", "rate": 1.0 / 5000.0,
        })
        self.assertFalse(self._unit("2027-02-11"))

        self.env["res.currency.rate"].create({
            "currency_id": self.eur.id, "company_id": independent.id,
            "name": "2027-02-11", "rate": 1.0 / 1300.0,
        })
        self.assertEqual(self._unit("2027-02-11").value, 1300.0)
