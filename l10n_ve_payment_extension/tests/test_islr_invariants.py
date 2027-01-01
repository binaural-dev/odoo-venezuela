"""Invariants of the indexed tax unit (invariants/retenciones_islr.yml)."""

from freezegun import freeze_time

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.l10n_ve_payment_extension.models import tax_unit as tax_unit_model

from .test_withholding_common_VEF import RetentionTestCommon

DATE_FROM = tax_unit_model.INDEXED_UT_DATE_FROM
SUBTRAHEND_FACTOR = 83.3334


@tagged("post_install", "-at_install", "l10n_ve_payment_extension", "islr_invariants")
@freeze_time("2027-02-15 12:00:00")
class TestIslrInvariants(RetentionTestCommon):

    def setUp(self):
        super().setUp()
        # Moved before the model locks the units of its period.
        self.tax_unit.available_date = "2026-01-01"
        self.patch(tax_unit_model, "INDEXED_UT_DATE_FROM", DATE_FROM)
        self.usd = self.env.ref("base.USD")
        self.eur = self.env.ref("base.EUR")
        self.eur.active = True
        self.TaxUnit = self.env["tax.unit"]
        self.islr_tariff.apply_subtracting = True

    # ----- helpers
    def _rate(self, currency, day, bolivars):
        rate = self.env["res.currency.rate"].search([
            ("currency_id", "=", currency.id), ("company_id", "=", self.company.id),
            ("name", "=", day),
        ])
        if rate:
            rate.rate = 1.0 / bolivars
            return rate
        return self.env["res.currency.rate"].create({
            "currency_id": currency.id, "company_id": self.company.id,
            "name": day, "rate": 1.0 / bolivars,
        })

    def _unit(self, day):
        return self.TaxUnit.search([("available_date", "=", day)])

    def _bill(self, day, amount=1000000.0):
        # The bill needs a USD rate on its date; kept low so EUR sets the unit.
        if not self.env["res.currency.rate"].search_count([
            ("currency_id", "=", self.usd.id), ("company_id", "=", self.company.id),
            ("name", "=", day),
        ]):
            self._rate(self.usd, day, 500.0)
        invoice = self._create_invoice_islr(
            amount, self.partner_pnr_75, "in_invoice", self.purchase_journal
        )
        invoice.write({"invoice_date_display": day, "invoice_date": day, "date": day})
        invoice.generate_islr_retention = True
        invoice.action_post()
        return invoice

    def _retention_on(self, day):
        """Draft supplier retention moved to the accounting date `day`."""
        self.company.create_retentions_of_suppliers_in_draft = True
        invoice = self._bill(day)
        retention = invoice.retention_islr_line_ids.retention_id
        retention.date_accounting = day
        return invoice, retention

    def _snapshot(self, line):
        return (
            line.tax_unit_id.id, line.tax_unit_value, line.related_percentage_fees,
            line.related_amount_subtract_fees, line.retention_amount,
        )

    # ----- invariants
    def test_inv_001_the_unit_is_the_highest_rate_of_each_day(self):
        series = [
            ("2027-01-04", 700.0, 800.0),
            ("2027-01-05", 950.0, 900.0),
            ("2027-01-06", 960.0, 960.0),
            ("2027-01-07", 940.0, 990.5555),
        ]
        for day, usd, eur in series:
            self._rate(self.usd, day, usd)
            self._rate(self.eur, day, eur)
        for day, usd, eur in series:
            self.assertAlmostEqual(self._unit(day).value, max(usd, eur), places=4, msg=day)
        # A correction downwards moves the unit to the other currency.
        self._rate(self.eur, "2027-01-07", 100.0)
        self.assertAlmostEqual(self._unit("2027-01-07").value, 940.0, places=4)
        self.assertEqual(self._unit("2027-01-07").rate_currency_id, self.usd)

    def test_inv_002_no_indexed_unit_outside_the_period(self):
        for day in ("2026-12-29", "2026-12-30"):
            self._rate(self.eur, day, 1500.0)
        outside = self.TaxUnit.search([("from_currency_rate", "=", True)]).filtered(
            lambda u: u.available_date < DATE_FROM
        )
        self.assertFalse(outside)
        for day, value in (("2026-12-31", 1600.0), ("2029-06-30", 1700.0)):
            self._rate(self.eur, day, value)
            self.assertTrue(self._unit(day), day)

    def test_inv_003_the_units_of_the_period_only_come_from_the_rates(self):
        self._rate(self.eur, "2027-02-01", 1100.0)
        automatic = self._unit("2027-02-01")
        with self.assertRaises(UserError):
            automatic.value = 555.0
        with self.assertRaises(UserError):
            self.TaxUnit.create(
                {"name": "Other", "value": 556.0, "available_date": "2027-02-02"}
            )
        self._rate(self.eur, "2027-02-01", 1300.0)
        self.assertEqual(self._unit("2027-02-01"), automatic)
        self.assertAlmostEqual(automatic.value, 1300.0, places=4)

    def _assert_subtrahend_of(self, line, day):
        unit = self.TaxUnit._get_for_date(day)
        percentage = line.related_percentage_fees / 100
        self.assertAlmostEqual(
            line.related_amount_subtract_fees,
            unit.value * SUBTRAHEND_FACTOR * percentage, places=2, msg=day,
        )
        self.assertAlmostEqual(
            line.retention_amount,
            line.invoice_amount * line.related_percentage_tax_base / 100 * percentage
            - line.related_amount_subtract_fees,
            places=2, msg=day,
        )

    def test_inv_004_the_accounting_date_sets_the_unit(self):
        self._rate(self.eur, "2027-01-04", 1000.0)
        self._rate(self.eur, "2027-02-01", 1500.0)
        self._rate(self.eur, "2027-02-15", 2000.0)
        _invoice, retention = self._retention_on("2027-01-04")
        line = retention.retention_line_ids
        retention.date_accounting = "2027-02-14"  # not published: the previous rules
        self._assert_subtrahend_of(line, "2027-02-14")
        retention.action_post()
        self.assertEqual(line.tax_unit_id, self._unit("2027-02-01"))
        self.assertAlmostEqual(line.tax_unit_value, 1500.0, places=4)

    def test_inv_005_the_amount_identity_holds_on_every_date(self):
        self._rate(self.eur, "2027-01-04", 731.2549)
        self._rate(self.eur, "2027-02-01", 1499.9999)
        self._rate(self.eur, "2027-02-15", 2000.0001)
        _invoice, retention = self._retention_on("2027-01-04")
        line = retention.retention_line_ids
        for day in ("2027-01-04", "2027-02-01", "2027-02-15", "2027-01-31", "2027-01-04"):
            retention.date_accounting = day
            self._assert_subtrahend_of(line, day)

    def test_inv_006_an_issued_retention_never_changes(self):
        self._rate(self.eur, "2027-02-01", 1500.0)
        _invoice, retention = self._retention_on("2027-02-01")
        retention.action_post()
        line = retention.retention_line_ids
        before = self._snapshot(line)

        self._rate(self.eur, "2027-02-01", 1800.0)
        self._rate(self.eur, "2027-02-10", 2500.0)
        self._rate(self.eur, "2027-02-15", 3000.0)
        line.invalidate_recordset()

        self.assertEqual(self._snapshot(line), before)

    def test_inv_007_a_used_unit_cannot_be_changed_or_deleted(self):
        self._rate(self.eur, "2027-02-01", 1500.0)
        _invoice, retention = self._retention_on("2027-02-01")
        retention.action_post()
        unit = retention.retention_line_ids.tax_unit_id
        with self.assertRaises(UserError):
            unit.value = 1.0
        with self.assertRaises(UserError):
            unit.available_date = "2027-01-02"
        with self.assertRaises(UserError):
            unit.unlink()

    def test_inv_008_the_payment_entry_matches_and_reconciles(self):
        self._rate(self.eur, "2027-02-01", 1500.0)
        invoice, retention = self._retention_on("2027-02-01")
        retention.action_post()
        withheld = sum(retention.retention_line_ids.mapped("retention_amount"))
        payments = retention.payment_ids
        self.assertEqual(retention.state, "emitted")
        self.assertAlmostEqual(sum(payments.mapped("amount")), withheld, places=2)
        self.assertAlmostEqual(sum(payments.move_id.line_ids.mapped("balance")), 0.0, places=2)
        self.assertAlmostEqual(
            invoice.amount_residual, invoice.amount_total - withheld, places=2
        )
        payable = payments.move_id.line_ids.filtered(
            lambda l: l.account_id.account_type == "liability_payable"
        )
        self.assertTrue(payable)
        self.assertTrue(payable.reconciled)

    def test_inv_009_the_history_has_no_duplicates_and_adds_up(self):
        self._rate(self.eur, "2027-02-01", 1500.0)
        self._rate(self.eur, "2027-02-15", 2000.0)
        self._rate(self.eur, "2027-02-15", 2000.0)
        tariffs = self.env["fees.retention"].search([])
        tariffs._record_subtrahend_history()
        tariffs._record_subtrahend_history()
        history = self.env["fees.retention.history"].search([])
        keys = history.mapped(lambda h: (
            h.tariff_id.id, h.tier, h.date, h.tax_unit_value, h.percentage, h.amount_subtract,
        ))
        self.assertTrue(history)
        self.assertEqual(len(history), len(set(keys)))
        for row in history:
            if row.amount_subtract and not row.tier:
                self.assertAlmostEqual(
                    row.amount_subtract,
                    row.tax_unit_value * SUBTRAHEND_FACTOR * row.percentage / 100,
                    places=2,
                )

    def test_inv_011_before_the_start_date_no_indexed_unit_is_used(self):
        self._rate(self.eur, "2027-02-01", 1500.0)
        _invoice, retention = self._retention_on("2025-01-10")
        line = retention.retention_line_ids
        for day in ("2025-01-10", "2026-06-15", "2026-12-30"):
            retention.date_accounting = day
            unit = line._get_tax_unit(line._get_islr_tariff())
            self.assertTrue(unit, day)
            self.assertFalse(unit.from_currency_rate, day)
        # Every earlier date takes the last unit published before the model,
        # even one published after the date of the withholding.
        last = self.TaxUnit.create(
            {"name": "Last 2026", "value": 60.0, "available_date": "2026-12-01"}
        )
        for day in ("2025-01-10", "2026-06-15", "2026-12-30"):
            retention.date_accounting = "2027-02-01"
            retention.date_accounting = day
            self.assertEqual(line._get_tax_unit(line._get_islr_tariff()), last, day)
        self.assertAlmostEqual(
            line.related_amount_subtract_fees,
            last.value * SUBTRAHEND_FACTOR * line.related_percentage_fees / 100,
            places=2,
        )

    def test_inv_012_rates_loaded_before_the_module_get_their_units(self):
        self._rate(self.eur, "2027-01-04", 1000.0)
        self._rate(self.eur, "2027-02-01", 1500.0)
        # As found by an installation done after those rates were loaded.
        self.TaxUnit.search([("from_currency_rate", "=", True)])._drop_automatic()

        self.TaxUnit._cron_refresh_active_tax_unit()

        self.assertAlmostEqual(self._unit("2027-01-04").value, 1000.0, places=4)
        self.assertAlmostEqual(self._unit("2027-02-01").value, 1500.0, places=4)
