from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import Form, tagged

from .test_withholding_common_VEF import RetentionTestCommon

ISLR_FORM_VIEW = "l10n_ve_payment_extension.view_retention_islr_form_l10n_ve_payment_extension"


@tagged("post_install", "-at_install", "tax_unit_history")
class TestTaxUnitHistory(RetentionTestCommon):
    """The subtrahend follows the tax unit in force on the withholding date."""

    def setUp(self):
        super().setUp()
        self.today = fields.Date.context_today(self.env["tax.unit"])
        self.islr_tariff.write({"percentage": 3.0, "apply_subtracting": True})
        self.TaxUnit = self.env["tax.unit"]
        # Leave today free so each test can publish a newer tax unit.
        self.tax_unit.available_date = fields.Date.add(self.today, days=-1)

    def _tax_unit(self, value, days):
        return self.TaxUnit.create({
            "name": f"UT {value}",
            "value": value,
            "available_date": fields.Date.add(self.today, days=days),
        })

    def _retention(self, amount=10000.0):
        bill = self._create_invoice_islr(
            amount, self.partner_pnr_75, "in_invoice", self.purchase_journal,
        )
        self._prepare_invoice_for_retention(bill)
        bill.action_post()
        with Form(
            self.env["account.retention"].with_context(
                default_type="in_invoice", default_type_retention="islr",
            ),
            view=ISLR_FORM_VIEW,
        ) as form:
            form.partner_id = self.partner_pnr_75
            with form.retention_line_ids.new() as line:
                line.move_id = bill
                line.payment_concept_id = self.concept_one
        return form.save()

    def test_line_keeps_the_tax_unit_of_the_date(self):
        unit = self.TaxUnit._get_for_date(self.today)
        retention = self._retention()
        retention.action_post()
        line = retention.retention_line_ids

        self.assertEqual(line.tax_unit_id, unit)
        self.assertEqual(line.tax_unit_value, unit.value)
        self.assertAlmostEqual(
            line.related_amount_subtract_fees, unit.value * 83.3334 * 0.03, places=2
        )

    def test_future_tax_unit_is_not_active_but_is_the_last_before_the_model(self):
        """The indexed model is off here, so every date is previous to it and
        takes the last unit loaded, even one published later."""
        # Small enough to leave something to withhold.
        future = self._tax_unit(5.0, 5)

        self.assertFalse(future.status)
        retention = self._retention()
        retention.action_post()
        self.assertEqual(retention.retention_line_ids.tax_unit_id, future)

    def test_issued_withholding_keeps_its_history(self):
        retention = self._retention()
        retention.action_post()
        line = retention.retention_line_ids
        unit, subtrahend = line.tax_unit_id, line.related_amount_subtract_fees

        newer = self._tax_unit(200.0, 0)
        self.assertEqual(line.tax_unit_id, unit)
        self.assertEqual(line.related_amount_subtract_fees, subtrahend)
        self.assertNotEqual(line.tax_unit_id, newer)
        with self.assertRaises(UserError):
            unit.value = unit.value + 1
        with self.assertRaises(UserError):
            unit.unlink()

    def test_undated_tax_unit_does_not_win_over_a_dated_one(self):
        """The seeded unit has no publish date; a dated one must replace it."""
        unit = self._tax_unit(43.0, 0)

        self.assertTrue(unit.status)
        self.assertEqual(self.islr_tariff.tax_unit_ids, unit)
