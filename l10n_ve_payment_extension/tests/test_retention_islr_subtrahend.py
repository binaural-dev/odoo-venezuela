from odoo import Command, fields
from odoo.exceptions import ValidationError
from odoo.tests import Form, new_test_user, tagged

from .retention_flow_helpers import RetentionFlowHelpers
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

    def _voucher_sequence(self):
        sequence = self.env["account.retention"].get_sequence_retention("islr")
        sequence.invalidate_recordset()
        return sequence

    def test_manual_retention_without_amount_takes_no_voucher_number(self):
        """Helpdesk #17302: a draft that cannot be confirmed must leave no gap
        in the voucher correlative."""
        next_number = self._voucher_sequence().number_next_actual
        bill = self._bill(500.0)
        bill.action_post()

        retention = self._retention_from_form(bill)

        self.assertFalse(retention.number)
        self.assertEqual(self._voucher_sequence().number_next_actual, next_number)

    def test_manual_retention_is_numbered_on_confirm_once_corrected(self):
        next_number = self._voucher_sequence().number_next_actual
        bill = self._bill(500.0)
        bill.action_post()
        retention = self._retention_from_form(bill)

        retention.retention_line_ids.retention_amount = 10.0
        retention.action_post()

        self.assertEqual(retention.state, "emitted")
        self.assertTrue(retention.number)
        self.assertEqual(bill.islr_voucher_number, retention.number)
        self.assertEqual(self._voucher_sequence().number_next_actual, next_number + 1)

    def test_accumulated_tariff(self):
        self.islr_tariff.write({
            "accumulated_rate": True,
            "accumulated_rate_ids": [Command.create({
                "name": "Tier 1", "start": 0.0, "stop": 0.0,
                "percentage": 34.0, "subtract_ut": 50000.0,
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

    def test_automatic_retention_without_amount_takes_no_voucher_number(self):
        """Helpdesk #17302: a discarded retention must leave no gap in the
        voucher correlative."""
        sequence = self.env["account.retention"].get_sequence_retention("islr")
        next_number = sequence.number_next_actual

        self._post_with_automatic_retention(500.0)
        sequence.invalidate_recordset()
        self.assertEqual(sequence.number_next_actual, next_number)

        bill = self._post_with_automatic_retention(1000.0)
        sequence.invalidate_recordset()
        self.assertEqual(sequence.number_next_actual, next_number + 1)
        retention = bill.retention_islr_line_ids.retention_id
        self.assertTrue(retention.number)
        self.assertEqual(bill.islr_voucher_number, retention.number)

    def test_draft_automatic_retention_is_numbered(self):
        self.company.create_retentions_of_suppliers_in_draft = True
        bill = self._bill(1000.0)
        bill.generate_islr_retention = True
        bill.action_post()

        retention = bill.retention_islr_line_ids.retention_id
        self.assertEqual(retention.state, "draft")
        self.assertTrue(retention.number)
        self.assertEqual(bill.islr_voucher_number, retention.number)

    def test_automatic_retention_with_amount(self):
        bill = self._post_with_automatic_retention(1000.0)

        self.assertAlmostEqual(bill.retention_islr_line_ids.retention_amount, 91.0)
        self.assertEqual(bill.retention_islr_line_ids.retention_id.state, "emitted")

    def test_automatic_retention_without_amount_for_accountant(self):
        """Helpdesk #17302: a user without delete rights on retentions can
        still confirm a bill with nothing to withhold."""
        self.company.create_retentions_of_suppliers_in_draft = False
        bill = self._bill(500.0)
        bill.generate_islr_retention = True
        accountant = new_test_user(
            self.env,
            login="islr_accountant",
            groups="base.group_user,account.group_account_user",
            company_id=self.company.id,
            company_ids=[Command.set(self.company.ids)],
        )

        bill.with_user(accountant).action_post()

        self.assertEqual(bill.state, "posted")
        self.assertFalse(bill.retention_islr_line_ids)

    def _repost(self, bill, *amounts):
        bill.button_draft()
        with Form(bill) as form:
            for index, amount in enumerate(amounts):
                with form.invoice_line_ids.edit(index) as line:
                    line.price_unit = amount
        bill.action_post()

    def _discard_notes(self, bill):
        return bill.message_ids.filtered(lambda m: "subtrahend" in (m.body or ""))

    def _batch_retention(self, bills, grouped=False):
        self.company.create_retentions_of_suppliers_in_draft = False
        wizard = self.env["batch.retentions.wizard"].create({
            "type_retention": "islr",
            "group_retentions": grouped,
            "line_ids": [Command.create({"move_id": bill.id}) for bill in bills],
        })
        wizard.create_muti_retencion()

    def test_repost_with_nothing_to_withhold_cancels_retention(self):
        bill = self._post_with_automatic_retention(1000.0)
        retention = bill.retention_islr_line_ids.retention_id
        payment = retention.payment_ids

        self._repost(bill, 500.0)

        self.assertEqual(bill.state, "posted")
        self.assertEqual(retention.state, "cancel")
        self.assertEqual(payment.state, "canceled")
        self.assertFalse(bill.islr_voucher_number)
        self.assertEqual(bill.amount_residual, bill.amount_total)
        self.assertTrue(self._discard_notes(bill))

        self._repost(bill, 1000.0)

        emitted = bill.retention_islr_line_ids.retention_id.filtered(
            lambda r: r.state == "emitted"
        )
        self.assertEqual(len(emitted), 1)
        self.assertEqual(bill.islr_voucher_number, emitted.number)

    def test_repost_keeps_the_concepts_with_amount(self):
        tariff = self.islr_tariff.copy({"percentage": 3.0, "amount_subtract": 0.0})
        self.concept_two.line_payment_concept_ids.unlink()
        self.islr_concept_line.copy({
            "payment_concept_id": self.concept_two.id,
            "tariff_id": tariff.id,
            "code": "ISLR-TEST-TWO",
        })
        product = self.env["product.product"].create({
            "name": "Second service",
            "type": "service",
            "payment_concept": self.concept_two.id,
            "supplier_taxes_id": [Command.set(self.product_islr_one.supplier_taxes_id.ids)],
        })
        self.company.create_retentions_of_suppliers_in_draft = False
        bill = self._bill(1000.0)
        bill.write({"invoice_line_ids": [Command.create({
            "product_id": product.id, "quantity": 1, "price_unit": 500.0,
        })]})
        bill.generate_islr_retention = True
        bill.action_post()
        retention = bill.retention_islr_line_ids.retention_id
        self.assertEqual(len(retention.retention_line_ids), 2)

        self._repost(bill, 500.0, 500.0)

        self.assertEqual(retention.state, "emitted")
        self.assertEqual(retention.retention_line_ids.payment_concept_id, self.concept_two)
        self.assertAlmostEqual(retention.retention_line_ids.retention_amount, 13.5)
        self.assertAlmostEqual(sum(retention.payment_ids.mapped("amount")), 13.5)

    def test_batch_skips_the_bill_with_nothing_to_withhold(self):
        for grouped in (False, True):
            with self.subTest(grouped=grouped):
                withheld, nothing = self._bill(1000.0), self._bill(500.0)
                (withheld | nothing).action_post()

                self._batch_retention(withheld | nothing, grouped)

                retention = withheld.retention_islr_line_ids.retention_id
                self.assertEqual(retention.state, "emitted")
                self.assertTrue(retention.number)
                self.assertEqual(withheld.islr_voucher_number, retention.number)
                self.assertFalse(nothing.retention_islr_line_ids)
                self.assertFalse(nothing.islr_voucher_number)
                self.assertTrue(self._discard_notes(nothing))
                self.assertFalse(self._discard_notes(withheld))

    def test_grouped_batch_confirms_one_retention_for_the_partner(self):
        bills = self._bill(1000.0) | self._bill(2000.0)
        bills.action_post()

        self._batch_retention(bills, grouped=True)

        retention = bills.retention_islr_line_ids.retention_id
        self.assertEqual(len(retention), 1)
        self.assertEqual(retention.state, "emitted")
        self.assertEqual(len(retention.payment_ids), 2)
        self.assertEqual(bills.mapped("islr_voucher_number"), [retention.number] * 2)

    def test_concept_without_rate_still_blocks_the_bill(self):
        """A zero that is not caused by the subtrahend is still reported."""
        self.concept_one.line_payment_concept_ids.unlink()

        with self.assertRaises(ValidationError):
            self._post_with_automatic_retention(1000.0)


@tagged("post_install", "-at_install", "retention_islr_subtrahend")
class TestRetentionIslrSubtrahendCompanies(RetentionFlowHelpers, RetentionTestCommon):
    """Helpdesk #17302: same behaviour on a native branch and on a second
    independent company."""

    def setUp(self):
        super().setUp()
        self.doc_date = self.accounting_date = fields.Date.today()
        self.islr_tariff.write({"percentage": 34.0})
        self.islr_tariff.amount_subtract = 215.0

    def _company(self, code, **vals):
        company = self.env["res.company"].create({
            "name": f"Company {code}",
            "currency_id": self.currency_vef.id,
            "foreign_currency_id": self.currency_usd.id,
            "country_id": self.company.country_id.id,
            "account_fiscal_country_id": self.company.account_fiscal_country_id.id,
            "create_retentions_of_suppliers_in_draft": False,
            **vals,
        })
        self.env.user.company_ids |= company
        if not company.parent_id:
            self.env["res.currency.rate"].create([
                {"currency_id": currency.id, "company_id": company.id,
                 "name": self.doc_date, "rate": rate}
                for currency, rate in (
                    (self.currency_vef, 1.0), (self.currency_usd, 1 / self.rate),
                )
            ])

        def account(suffix, account_type, reconcile=False):
            return self.Account.with_company(company).create({
                "code": f"{code}{suffix}",
                "name": f"{code}{suffix}",
                "account_type": account_type,
                "reconcile": reconcile,
                "company_ids": [Command.set(company.ids)],
            })

        payable = account("P", "liability_payable", True)
        expense = account("E", "expense")
        bank = account("B", "asset_cash")
        purchase_journal = self.Journal.create({
            "name": f"Purchases {code}", "type": "purchase", "code": f"P{code}",
            "company_id": company.id, "default_account_id": expense.id,
        })
        bank_journal = self.Journal.create({
            "name": f"Bank {code}", "type": "bank", "code": f"B{code}",
            "company_id": company.id, "default_account_id": bank.id,
        })
        company.islr_supplier_retention_journal_id = bank_journal
        # Shared contact and product: the common ones belong to the main company.
        self.partner_pnr_75.company_id = False
        self.product_islr_one.company_id = False
        self.partner_pnr_75.with_company(company).property_account_payable_id = payable
        self.product_islr_one.with_company(company).property_account_expense_id = expense
        if not company.parent_id:
            # A branch shares the parent's taxes; an independent company needs its own.
            Env = self.env(context=dict(self.env.context, allowed_company_ids=company.ids))
            tax_group = Env["account.tax.group"].create(
                {"name": f"Exempt {code}", "company_id": company.id}
            )
            tax = Env["account.tax"].create({
                "name": f"Exempt {code}", "amount": 0.0, "type_tax_use": "purchase",
                "company_id": company.id, "tax_group_id": tax_group.id,
                "country_id": company.account_fiscal_country_id.id,
            })
            self.product_islr_one.supplier_taxes_id |= tax
        return company, purchase_journal

    def _assert_manual_retention_takes_no_number(self, company, journal):
        bill = self._form_document(
            "in_invoice", "islr", 500.0, company=company, journal=journal,
        )
        bill.with_context(move_action_post_alert=True).action_post()

        retention = self._retention_from_form("islr", bill, company=company)

        self.assertEqual(retention.company_id, company)
        self.assertEqual(retention.retention_line_ids.retention_amount, 0.0)
        self.assertFalse(retention.number)

    def test_manual_retention_without_amount_on_branch(self):
        self._assert_manual_retention_takes_no_number(
            *self._company("S18", parent_id=self.company.id)
        )

    def test_manual_retention_without_amount_on_independent_company(self):
        self._assert_manual_retention_takes_no_number(*self._company("I18"))

    def _assert_automatic_retention(self, company, journal):
        for amount, expected in ((500.0, 0.0), (1000.0, 91.0)):
            bill = self._form_document(
                "in_invoice", "islr", amount, company=company, journal=journal,
            )
            bill.generate_islr_retention = True
            bill.with_context(move_action_post_alert=True).action_post()

            self.assertEqual(bill.company_id, company)
            self.assertEqual(bill.state, "posted")
            self.assertAlmostEqual(
                sum(bill.retention_islr_line_ids.mapped("retention_amount")), expected
            )
            self.assertEqual(bool(bill.retention_islr_line_ids), bool(expected))

        retention = bill.retention_islr_line_ids.retention_id
        bill.button_draft()
        with Form(bill) as form:
            with form.invoice_line_ids.edit(0) as line:
                line.price_unit = 500.0
        bill.with_context(move_action_post_alert=True).action_post()

        self.assertEqual(bill.state, "posted")
        self.assertEqual(retention.state, "cancel")

    def test_automatic_retention_on_branch(self):
        self._assert_automatic_retention(
            *self._company("S17", parent_id=self.company.id)
        )

    def test_automatic_retention_on_independent_company(self):
        self._assert_automatic_retention(*self._company("I17"))
