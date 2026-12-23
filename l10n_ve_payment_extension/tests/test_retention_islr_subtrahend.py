from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tests import Form, tagged

from .test_withholding_common_VEF import RetentionTestCommon

ISLR_FORM_VIEW = "l10n_ve_payment_extension.view_retention_islr_form_l10n_ve_payment_extension"


@tagged("post_install", "-at_install", "retention_islr_subtrahend")
class TestRetentionIslrSubtrahend(RetentionTestCommon):
    """Helpdesk #17239: when the subtrahend is greater than the calculation,
    nothing is withheld (the absolute value used to be withheld instead)."""

    def setUp(self):
        super().setUp()
        # base * 90 % * 34 % - 215
        self.islr_tariff.write({"percentage": 34.0})
        self.islr_tariff.amount_subtract = 215.0

    def _bill(self, amount):
        bill = self._create_invoice_islr(
            amount, self.partner_pnr_75, "in_invoice", self.purchase_journal,
        )
        self._prepare_invoice_for_retention(bill)
        return bill

    def _retention_from_form(self, bill):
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

    def _assert_nothing_withheld(self, amount):
        bill = self._bill(amount)
        bill.action_post()
        retention = self._retention_from_form(bill)

        self.assertEqual(retention.retention_line_ids.retention_amount, 0.0)
        with self.assertRaises(ValidationError):
            retention.action_post()
        self.assertEqual(retention.state, "draft")

    def test_subtrahend_bigger_than_invoice_total(self):
        self._assert_nothing_withheld(100.0)

    def test_subtrahend_bigger_than_calculation_only(self):
        self._assert_nothing_withheld(500.0)

    def test_calculation_bigger_than_subtrahend(self):
        bill = self._bill(1000.0)
        bill.action_post()
        retention = self._retention_from_form(bill)

        self.assertAlmostEqual(retention.retention_line_ids.retention_amount, 91.0)
        retention.action_post()
        self.assertEqual(retention.state, "emitted")

    def test_accumulated_tariff(self):
        self.islr_tariff.write({
            "accumulated_rate": True,
            "accumulated_rate_ids": [Command.create({
                "name": "Tier 1", "start": 0.0, "stop": 0.0,
                "percentage": 34.0, "subtract_ut": 50.0,
            })],
        })
        self._assert_nothing_withheld(500.0)

    def _post_with_automatic_retention(self, amount):
        self.company.create_retentions_of_suppliers_in_draft = False
        bill = self._bill(amount)
        bill.generate_islr_retention = True
        bill.action_post()
        return bill

    def test_automatic_retention_without_amount(self):
        bill = self._post_with_automatic_retention(500.0)

        self.assertEqual(bill.state, "posted")
        self.assertFalse(bill.retention_islr_line_ids)
        self.assertFalse(bill.islr_voucher_number)
        self.assertTrue(
            bill.message_ids.filtered(lambda m: "subtrahend" in (m.body or ""))
        )

    def test_automatic_retention_with_amount(self):
        bill = self._post_with_automatic_retention(1000.0)

        self.assertAlmostEqual(bill.retention_islr_line_ids.retention_amount, 91.0)
        self.assertEqual(bill.retention_islr_line_ids.retention_id.state, "emitted")
