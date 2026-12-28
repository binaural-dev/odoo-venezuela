from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import Form, tagged

from odoo.addons.account.wizard.account_payment_register import AccountPaymentRegister as CorePaymentRegister

from .test_indexed_payments import TestIndexedPayments


@tagged("post_install", "-at_install", "l10n_ve_accountant_indexed_payments")
class TestNonIndexedBsPayment(TestIndexedPayments):
    """Non-indexed payment, per art. 128 of the BCV Law and IAS 21.

    It only applies when a foreign currency document is paid in bolivars with the
    "Payment indexed" box unchecked: the Bs. of issue (the invoice rate) are proposed and
    reconciled, with no exchange difference in Bs. The payment keeps the alternate rate
    of its date, so the alternate currency difference is recorded as usual. Payments in a
    foreign currency and indexed payments are out of scope and keep their behavior.

    Invoices at rate 40 and payments at rate 50, unless the test says otherwise."""

    def setUp(self):
        super().setUp()
        self._set_rate(self.currency_usd, self.invoice_date, 40.0)
        self._set_rate(self.currency_usd, self.payment_date, 50.0)
        self._set_rate(self.currency_eur, self.invoice_date, 44.0)
        self._set_rate(self.currency_eur, self.payment_date, 55.0)

        self.account_payable = self.env["account.account"].create({
            "name": "Payable",
            "code": "210000",
            "account_type": "liability_payable",
            "company_ids": [(6, 0, [self.company.id])],
            "reconcile": True,
        })
        self.account_expense = self.env["account.account"].create({
            "name": "Expense",
            "code": "600000",
            "account_type": "expense",
            "company_ids": [(6, 0, [self.company.id])],
        })
        self.purchase_journal = self.env["account.journal"].sudo().create({
            "name": "Purchases Test",
            "code": "PRTST",
            "type": "purchase",
            "company_id": self.company.id,
            "default_account_id": self.account_expense.id,
        })
        self.partner.property_account_payable_id = self.account_payable

    # -- helpers ----------------------------------------------------------------

    def _get_foreign_bank_journal(self, currency, company=None):
        company = company or self.company
        if company == self.company:
            return super()._get_foreign_bank_journal(currency)
        journal = self.env["account.journal"].search([
            ("type", "=", "bank"), ("currency_id", "=", currency.id), ("company_id", "=", company.id),
        ], limit=1)
        return journal or self.env["account.journal"].sudo().create({
            "name": f"Bank {currency.name} {company.name}",
            "type": "bank",
            "code": f"B{currency.name[:2]}{company.id}",
            "currency_id": currency.id,
            "company_id": company.id,
            "default_account_id": self.account_bank.id,
            "inbound_payment_method_line_ids": [(6, 0, self.pm_line_in.ids)],
            "outbound_payment_method_line_ids": [(6, 0, self.pm_line_out.ids)],
        })

    def _create_document(self, currency, amount=100.0, move_type="out_invoice", journal=None, payment_term=None):
        is_sale = move_type in ("out_invoice", "out_refund")
        journal = journal or (self.sale_journal if is_sale else self.purchase_journal)
        invoice = self.env["account.move"].with_company(journal.company_id).create({
            **({"invoice_payment_term_id": payment_term.id} if payment_term else {}),
            "move_type": move_type,
            "partner_id": self.partner.id,
            "journal_id": journal.id,
            "currency_id": currency.id,
            "invoice_date": self.invoice_date,
            "invoice_date_display": self.invoice_date,
            "date": self.invoice_date,
            "invoice_line_ids": [Command.create({
                "product_id": self.product.id,
                "quantity": 1.0,
                "price_unit": amount,
                "account_id": (self.account_income if is_sale else self.account_expense).id,
                "tax_ids": [Command.set([(self.test_tax if is_sale else self.test_purchase_tax).id])],
            })],
        })
        invoice.with_context(move_action_post_alert=True).action_post()
        return invoice

    def _early_discount_term(self):
        """2% off if paid within 30 days, due in 60."""
        return self.env["account.payment.term"].create({
            "name": "2% 30 days",
            "company_id": self.company.id,
            "early_discount": True,
            "discount_percentage": 2.0,
            "discount_days": 30,
            "line_ids": [Command.create({"value": "percent", "value_amount": 100.0, "nb_days": 60})],
        })

    def _open_payment_form(self, invoices, currency, indexed_default=None, payment_date=None, group_payment=None):
        """Opens "Register payment" with Form, as the user does."""
        company = invoices.company_id
        is_bs = currency == company.currency_id
        if indexed_default is not None and not is_bs:
            # Paying in foreign currency the box is read-only: it comes from the company.
            company.indexed_default = indexed_default
        pay_form = Form.from_action(self.env, invoices.action_register_payment())
        if group_payment is not None:
            # With several invoices the amount and currency only show once grouping is chosen.
            pay_form.group_payment = group_payment
        pay_form.journal_id = self._get_foreign_bank_journal(currency, company)
        pay_form.currency_id = currency
        pay_form.payment_date = payment_date or self.payment_date
        if indexed_default is not None and is_bs:
            pay_form.indexed_default = indexed_default
        return pay_form

    def _pay(self, pay_form):
        wizard = pay_form.save()
        wizard.action_create_payments()
        return wizard

    def _open_lines(self, invoice):
        return invoice.line_ids.filtered(
            lambda l: l.account_id.account_type in ("asset_receivable", "liability_payable")
        )

    def _bs_exchange_difference(self, invoice):
        """Bs. moved by the exchange difference entries reconciled with the invoice."""
        lines = self._open_lines(invoice)
        partials = lines.matched_credit_ids | lines.matched_debit_ids
        exchange_moves = partials.exchange_move_id
        return sum(abs(balance) for balance in exchange_moves.line_ids.mapped("balance"))

    def _invoice_bs_residual(self, invoice):
        return abs(sum(self._open_lines(invoice).mapped("amount_residual")))

    def _alternate_difference_entries(self, invoice):
        """Alternate-currency-only exchange entries of the invoice's partner and company."""
        return self.env["account.move"].search([
            ("l10n_ve_exchange_foreign_diff_entry", "=", True),
            ("company_id", "=", invoice.company_id.id),
            ("line_ids.partner_id", "=", invoice.partner_id.id),
        ])

    def _new_alternate_difference(self, invoice, entries_before):
        """Alternate amount of the alternate-only exchange entries created since `entries_before`."""
        new_entries = self._alternate_difference_entries(invoice) - entries_before
        return sum(new_entries.line_ids.mapped("foreign_debit"))

    def _expected_alternate_difference(self, invoice, settled_bs, payment):
        """Alternate value of the settled Bs. at the invoice rate minus at the payment rate."""
        return abs(settled_bs / invoice.foreign_rate - settled_bs / payment.foreign_rate)

    def _last_payment(self, invoice):
        return self.env["account.payment"].search(
            [("partner_id", "=", invoice.partner_id.id)], order="id desc", limit=1,
        )

    def _assert_settled_without_bs_difference(self, invoice, alt_entries_before=None, settled_bs=None):
        invoice.invalidate_recordset()
        self.assertIn(invoice.payment_state, ("paid", "in_payment"))
        self.assertTrue(self.currency_vef.is_zero(self._invoice_bs_residual(invoice)))
        self.assertTrue(
            self.currency_vef.is_zero(self._bs_exchange_difference(invoice)),
            "Non-indexed Bs. payment: there must be no exchange difference in Bs.",
        )
        if alt_entries_before is not None:
            payment = self._last_payment(invoice)
            self.assertNotAlmostEqual(payment.foreign_rate, invoice.foreign_rate, places=4)
            self.assertAlmostEqual(
                self._new_alternate_difference(invoice, alt_entries_before),
                self._expected_alternate_difference(invoice, settled_bs, payment),
                places=2,
                msg="Non-indexed Bs. payment: the alternate currency difference is still recorded.",
            )

    # -- where it applies --------------------------------------------------------

    def test_bs_payment_of_usd_invoice_proposes_invoice_bs_and_has_no_difference(self):
        """Case 01: USD 100 invoice at 40 paid in Bs. with the rate at 50. The Bs. 4,000 of
        issue are proposed, not the Bs. 5,000 of the day, and the invoice is paid with no
        exchange difference in Bs. The payment keeps the day's alternate rate (USD 80), so
        the USD 20 alternate difference is recorded."""
        invoice = self._create_document(self.currency_usd, 100.0)
        invoice_bs = self._invoice_bs_residual(invoice)
        alt_before = self._alternate_difference_entries(invoice)

        pay_form = self._open_payment_form(invoice, self.currency_vef, indexed_default=False)
        self.assertTrue(pay_form.save()._l10n_ve_fixed_invoice_rate())
        self.assertAlmostEqual(pay_form.amount, invoice_bs, places=2)
        self.assertNotAlmostEqual(
            pay_form.amount,
            self.currency_usd._convert(100.0, self.currency_vef, self.company, self.payment_date),
            places=2,
        )
        self.assertNotAlmostEqual(pay_form.foreign_rate, invoice.foreign_rate, places=4)
        self._pay(pay_form)
        self._assert_settled_without_bs_difference(invoice, alt_before, invoice_bs)
        self.assertAlmostEqual(self._new_alternate_difference(invoice, alt_before), 20.0, places=2)

    def test_bs_amount_does_not_change_with_payment_date(self):
        """Case 04: changing the payment date to another day with another rate keeps the
        proposed Bs. amount at the issue one; the alternate rate follows the new date."""
        other_date = fields.Date.subtract(self.payment_date, days=3)
        self._set_rate(self.currency_usd, other_date, 45.0)
        invoice = self._create_document(self.currency_usd, 100.0)
        invoice_bs = self._invoice_bs_residual(invoice)

        pay_form = self._open_payment_form(invoice, self.currency_vef, indexed_default=False)
        self.assertAlmostEqual(pay_form.amount, invoice_bs, places=2)
        pay_form.payment_date = other_date
        self.assertAlmostEqual(pay_form.amount, invoice_bs, places=2)
        self.assertAlmostEqual(pay_form.foreign_rate, 45.0, places=4)
        self._pay(pay_form)
        self._assert_settled_without_bs_difference(invoice)

    def test_partial_bs_payment_settles_foreign_at_invoice_rate(self):
        """Case 03: a payment of half the Bs. of issue settles exactly half the foreign
        currency; the remaining balance is USD 50 and Bs. 2,000, with no difference in Bs.
        The alternate difference of the half paid (USD 50 - USD 40) is recorded."""
        invoice = self._create_document(self.currency_usd, 100.0)
        invoice_bs = self._invoice_bs_residual(invoice)
        alt_before = self._alternate_difference_entries(invoice)

        pay_form = self._open_payment_form(invoice, self.currency_vef, indexed_default=False)
        pay_form.amount = invoice_bs / 2
        # The difference shown is measured against the Bs. of issue, not the day's Bs.
        self.assertAlmostEqual(pay_form.payment_difference, invoice_bs / 2, places=2)
        pay_form.payment_difference_handling = "open"
        self._pay(pay_form)

        invoice.invalidate_recordset()
        self.assertEqual(invoice.payment_state, "partial")
        self.assertAlmostEqual(invoice.amount_residual, 50.0, places=2)
        self.assertAlmostEqual(self._invoice_bs_residual(invoice), invoice_bs / 2, places=2)
        self.assertTrue(self.currency_vef.is_zero(self._bs_exchange_difference(invoice)))
        self.assertAlmostEqual(self._new_alternate_difference(invoice, alt_before), 10.0, places=2)

    def test_bs_payment_of_eur_invoice(self):
        """Case 02: the rule does not depend on the invoice's foreign currency."""
        invoice = self._create_document(self.currency_eur, 100.0)
        invoice_bs = self._invoice_bs_residual(invoice)
        alt_before = self._alternate_difference_entries(invoice)

        pay_form = self._open_payment_form(invoice, self.currency_vef, indexed_default=False)
        self.assertTrue(pay_form.save()._l10n_ve_fixed_invoice_rate())
        self.assertAlmostEqual(pay_form.amount, invoice_bs, places=2)
        self._pay(pay_form)
        self._assert_settled_without_bs_difference(invoice, alt_before, invoice_bs)

    def test_bs_payment_of_usd_vendor_bill(self):
        """Purchases: a USD vendor bill paid in Bs. non-indexed is paid with the Bs. of
        issue, with no difference in Bs.; the alternate difference is recorded."""
        bill = self._create_document(self.currency_usd, 100.0, move_type="in_invoice")
        bill_bs = self._invoice_bs_residual(bill)
        alt_before = self._alternate_difference_entries(bill)

        pay_form = self._open_payment_form(bill, self.currency_vef, indexed_default=False)
        self.assertTrue(pay_form.save()._l10n_ve_fixed_invoice_rate())
        self.assertAlmostEqual(pay_form.amount, bill_bs, places=2)
        self._pay(pay_form)
        self._assert_settled_without_bs_difference(bill, alt_before, bill_bs)

    def test_company_not_indexed_mode_applies_without_touching_the_wizard(self):
        """Company in "Not indexed" mode from Settings: the wizard comes unchecked and
        applies the invoice rate without the user touching the box."""
        settings = Form(self.env["res.config.settings"].with_company(self.company))
        settings.index_payment_in_wizard = True
        settings.indexaxion_payment_mode = "not_indexed"
        settings.save().execute()
        self.assertFalse(self.company.indexed_default)

        invoice = self._create_document(self.currency_usd, 100.0)
        invoice_bs = self._invoice_bs_residual(invoice)
        pay_form = self._open_payment_form(invoice, self.currency_vef)
        self.assertFalse(pay_form.indexed_default)
        self.assertAlmostEqual(pay_form.amount, invoice_bs, places=2)
        self._pay(pay_form)
        self._assert_settled_without_bs_difference(invoice)

    def test_branch_company_applies_its_own_setting(self):
        """Native branch: the branch's invoice and payment use the branch's indexation
        settings, with no difference in Bs.; the alternate difference is recorded in the
        branch."""
        branch = self.env["res.company"].create({
            "name": "Indexed Payments Test Branch",
            "parent_id": self.company.id,
            "foreign_currency_id": self.currency_usd.id,
            "indexaxion_payment_mode": "to_agreed",
        })
        self.env.user.write({"company_ids": [Command.link(branch.id)]})
        self.env = self.env(context=dict(self.env.context, allowed_company_ids=[branch.id, self.company.id]))
        self.assertEqual(branch.currency_id, self.currency_vef)
        branch.write({
            "income_currency_exchange_account_id": self.company.income_currency_exchange_account_id.id,
            "expense_currency_exchange_account_id": self.company.expense_currency_exchange_account_id.id,
            "currency_exchange_journal_id": self.company.currency_exchange_journal_id.id,
        })
        self.partner.with_company(branch).write({
            "property_account_receivable_id": self.account_receivable.id,
            "property_account_payable_id": self.account_payable.id,
        })

        branch_sale_journal = self.env["account.journal"].sudo().create({
            "name": "Sales Branch",
            "code": "SLBR",
            "type": "sale",
            "company_id": branch.id,
            "default_account_id": self.account_income.id,
        })
        invoice = self._create_document(self.currency_usd, 100.0, journal=branch_sale_journal)
        self.assertEqual(invoice.company_id, branch)
        invoice_bs = self._invoice_bs_residual(invoice)
        alt_before = self._alternate_difference_entries(invoice)

        pay_form = self._open_payment_form(invoice, self.currency_vef, indexed_default=False)
        self.assertEqual(pay_form.save().company_id, branch)
        self.assertAlmostEqual(pay_form.amount, invoice_bs, places=2)
        self._pay(pay_form)
        self._assert_settled_without_bs_difference(invoice, alt_before, invoice_bs)

    def _payment_residual(self, invoice):
        """Open Bs. amount of the invoice's last payment (negative for a customer credit)."""
        payment = self._last_payment(invoice)
        lines = payment.move_id.line_ids.filtered(
            lambda l: l.account_id.account_type in ("asset_receivable", "liability_payable")
        )
        return sum(lines.mapped("amount_residual"))

    def test_overpayment_keeps_the_excess_open(self):
        """Paying more than the Bs. of issue and keeping the difference open: the invoice is
        paid at the issue rate with no difference in Bs., and only the excess stays as a
        credit of the customer."""
        invoice = self._create_document(self.currency_usd, 100.0)
        invoice_bs = self._invoice_bs_residual(invoice)

        pay_form = self._open_payment_form(invoice, self.currency_vef, indexed_default=False)
        pay_form.amount = invoice_bs + 500.0
        self.assertAlmostEqual(pay_form.payment_difference, -500.0, places=2)
        pay_form.payment_difference_handling = "open"
        self._pay(pay_form)

        self._assert_settled_without_bs_difference(invoice)
        self.assertAlmostEqual(self._payment_residual(invoice), -500.0, places=2)

    def test_underpayment_written_off_to_another_account(self):
        """Paying less and marking the invoice as fully paid against a regular account: the
        write-off line takes the missing Bs. and the invoice is paid with no difference in Bs."""
        invoice = self._create_document(self.currency_usd, 100.0)
        invoice_bs = self._invoice_bs_residual(invoice)
        writeoff_account = self.env["account.account"].create({
            "name": "Payment Write-off",
            "code": "650000",
            "account_type": "expense",
            "company_ids": [Command.set(self.company.ids)],
        })

        pay_form = self._open_payment_form(invoice, self.currency_vef, indexed_default=False)
        pay_form.amount = invoice_bs - 300.0
        self.assertAlmostEqual(pay_form.payment_difference, 300.0, places=2)
        pay_form.payment_difference_handling = "reconcile"
        pay_form.writeoff_account_id = writeoff_account
        self._pay(pay_form)

        self._assert_settled_without_bs_difference(invoice)
        writeoff_lines = self._last_payment(invoice).move_id.line_ids.filtered(
            lambda l: l.account_id == writeoff_account
        )
        self.assertAlmostEqual(sum(writeoff_lines.mapped("balance")), 300.0, places=2)

    def test_underpayment_written_off_to_the_exchange_account(self):
        """Paying less and marking the invoice as fully paid against the exchange difference
        account: Odoo's own forced rate is kept, so the invoice is paid and the missing Bs.
        go to the exchange difference, as with an indexed payment."""
        invoice = self._create_document(self.currency_usd, 100.0)
        invoice_bs = self._invoice_bs_residual(invoice)

        pay_form = self._open_payment_form(invoice, self.currency_vef, indexed_default=False)
        pay_form.amount = invoice_bs - 300.0
        pay_form.payment_difference_handling = "reconcile"
        pay_form.writeoff_account_id = self.company.expense_currency_exchange_account_id
        self._pay(pay_form)

        invoice.invalidate_recordset()
        self.assertIn(invoice.payment_state, ("paid", "in_payment"))
        self.assertTrue(self.currency_vef.is_zero(self._invoice_bs_residual(invoice)))
        self.assertAlmostEqual(self._bs_exchange_difference(invoice), 600.0, places=2)

    def test_several_invoices_in_one_grouped_payment(self):
        """Two USD invoices of the same rate paid together in Bs.: one payment for the Bs. of
        issue of both, both invoices paid with no difference in Bs. With several invoices the
        wizard hides the box, so the company default applies."""
        self.company.indexed_default = False
        invoices = self._create_document(self.currency_usd, 100.0) | self._create_document(self.currency_usd, 50.0)
        invoices_bs = sum(self._invoice_bs_residual(invoice) for invoice in invoices)

        pay_form = self._open_payment_form(invoices, self.currency_vef, group_payment=True)
        self.assertTrue(pay_form.save()._l10n_ve_fixed_invoice_rate())
        self.assertAlmostEqual(pay_form.amount, invoices_bs, places=2)
        self._pay(pay_form)

        for invoice in invoices:
            self._assert_settled_without_bs_difference(invoice)
        self.assertAlmostEqual(self._last_payment(invoices[0]).amount, invoices_bs, places=2)

    def test_invoices_of_different_rates_cannot_be_paid_together(self):
        """Invoices of different rates are refused from the invoice form button and from the
        "Pay" button of the list, for customers and vendors. Otherwise a grouped non-indexed
        payment would settle them at an average rate, with a difference in Bs. on each one."""
        self.company.indexed_default = False
        issue_date = self.invoice_date
        other_date = fields.Date.subtract(issue_date, days=2)
        self._set_rate(self.currency_usd, other_date, 60.0)
        for move_type in ("out_invoice", "in_invoice"):
            self.invoice_date = issue_date
            invoices = self._create_document(self.currency_usd, 100.0, move_type)
            self.invoice_date = other_date
            invoices |= self._create_document(self.currency_usd, 100.0, move_type)
            for button in ("action_register_payment", "action_force_register_payment"):
                with self.subTest(move_type=move_type, button=button):
                    with self.assertRaisesRegex(UserError, "one foreign rate at a time"):
                        getattr(invoices, button)()
            self.assertEqual(set(invoices.mapped("payment_state")), {"not_paid"})

    def test_list_button_pays_invoices_of_the_same_rate_together(self):
        """The "Pay" button of the list pays together invoices of the same rate, with no
        difference in Bs."""
        self.company.indexed_default = False
        invoices = self._create_document(self.currency_usd, 100.0) | self._create_document(self.currency_usd, 50.0)
        invoices_bs = sum(self._invoice_bs_residual(invoice) for invoice in invoices)

        pay_form = Form.from_action(self.env, invoices.action_force_register_payment())
        pay_form.group_payment = True
        pay_form.journal_id = self._get_foreign_bank_journal(self.currency_vef)
        pay_form.currency_id = self.currency_vef
        pay_form.payment_date = self.payment_date
        self.assertAlmostEqual(pay_form.amount, invoices_bs, places=2)
        self._pay(pay_form)
        for invoice in invoices:
            self._assert_settled_without_bs_difference(invoice)

    def _pay_from_list(self, invoices):
        """Selects the invoices in the list, "Pay", grouped, in Bs. at the payment date."""
        pay_form = Form.from_action(self.env, invoices.action_force_register_payment())
        if len(invoices) > 1:
            pay_form.group_payment = True
        pay_form.journal_id = self._get_foreign_bank_journal(self.currency_vef)
        pay_form.currency_id = self.currency_vef
        pay_form.payment_date = self.payment_date
        return pay_form

    def test_grouped_invoices_with_different_amounts_due(self):
        """Several invoices of the same partner and rate, each with a different amount due (one
        of them already partially paid), in one non-indexed Bs. payment: every invoice is
        closed with no difference in Bs. and nothing of the payment is left open. Amounts and
        rates with decimals, so the rounding of each invoice is covered."""
        self.company.indexed_default = False
        for currency, move_type in (
            (self.currency_usd, "out_invoice"), (self.currency_usd, "in_invoice"), (self.currency_eur, "out_invoice"),
        ):
            with self.subTest(currency=currency.name, move_type=move_type):
                self._set_rate(self.currency_usd, self.invoice_date, 855.6625)
                self._set_rate(self.currency_usd, self.payment_date, 857.0058)
                self._set_rate(self.currency_eur, self.invoice_date, 991.3377)
                self._set_rate(self.currency_eur, self.payment_date, 1003.4519)
                invoices = self.env["account.move"]
                for amount in (1000.0, 33.33, 0.07, 1234.56, 7.77):
                    invoices |= self._create_document(currency, amount, move_type)
                partial = invoices[0]
                pay_form = self._pay_from_list(partial)
                pay_form.amount = 300000.0
                self._pay(pay_form)
                partial.invalidate_recordset()
                self.assertEqual(partial.payment_state, "partial")
                self.assertTrue(self.currency_vef.is_zero(self._bs_exchange_difference(partial)))

                invoices_bs = sum(self._invoice_bs_residual(invoice) for invoice in invoices)
                pay_form = self._pay_from_list(invoices)
                self.assertAlmostEqual(pay_form.amount, invoices_bs, places=2)
                self._pay(pay_form)

                payment = self._last_payment(partial)
                self.assertAlmostEqual(payment.amount, invoices_bs, places=2)
                self.assertTrue(self.currency_vef.is_zero(
                    sum(self._open_lines(payment.move_id).mapped("amount_residual"))))
                for invoice in invoices:
                    self._assert_settled_without_bs_difference(invoice)
                    self.assertTrue(currency.is_zero(invoice.amount_residual))

    # -- where it does not apply -----------------------------------------------

    def test_box_only_editable_paying_foreign_documents_in_bs(self):
        """In "To be agreed" mode the user only chooses when paying a foreign currency
        document in Bs. In any other payment the box is read-only and checked, even with the
        company unchecked: the payment is indexed."""
        self.assertEqual(self.company.indexaxion_payment_mode, "to_agreed")
        self.company.indexed_default = False
        usd_invoice = self._create_document(self.currency_usd, 100.0)
        bs_invoice = self._create_document(self.currency_vef, 1000.0)

        pay_form = self._open_payment_form(usd_invoice, self.currency_vef)
        self.assertFalse(pay_form.indexed_default, "Paying in Bs. the company's choice applies.")
        pay_form.indexed_default = True
        pay_form.indexed_default = False
        self.assertTrue(pay_form.save()._l10n_ve_fixed_invoice_rate())

        for invoice, currency in ((usd_invoice, self.currency_usd), (bs_invoice, self.currency_vef),
                                  (bs_invoice, self.currency_usd)):
            with self.subTest(invoice=invoice.currency_id.name, payment=currency.name):
                pay_form = self._open_payment_form(invoice, currency)
                self.assertTrue(pay_form.indexed_default)
                with self.assertRaises(AssertionError):
                    pay_form.indexed_default = False

    def test_box_follows_the_currency_change(self):
        """Changing the payment currency in the wizard: in USD the box is checked; in Bs.,
        with no choice of the user yet, it takes the company's choice."""
        self.company.indexed_default = False
        invoice = self._create_document(self.currency_usd, 100.0)
        pay_form = self._open_payment_form(invoice, self.currency_usd)
        self.assertTrue(pay_form.indexed_default)
        pay_form.journal_id = self._get_foreign_bank_journal(self.currency_vef)
        pay_form.currency_id = self.currency_vef
        self.assertFalse(pay_form.indexed_default)
        self.assertAlmostEqual(pay_form.amount, self._invoice_bs_residual(invoice), places=2)

    def test_box_keeps_the_user_choice_after_a_currency_change(self):
        """In "To be agreed" with the company indexed, the user unchecks the box paying in Bs.,
        switches to USD (the box is checked: a foreign payment is indexed) and back
        to Bs.: the box is unchecked again, as the user chose, and the payment is non-indexed."""
        self.company.indexed_default = True
        invoice = self._create_document(self.currency_usd, 100.0)
        invoice_bs = self._invoice_bs_residual(invoice)

        pay_form = self._open_payment_form(invoice, self.currency_vef)
        self.assertTrue(pay_form.indexed_default)
        pay_form.indexed_default = False
        # Choosing a USD journal changes the payment currency, which is what the box follows.
        # Only the currency changes here: the fixture's journals share one payment method line.
        pay_form.currency_id = self.currency_usd
        self.assertTrue(pay_form.indexed_default)
        pay_form.currency_id = self.currency_vef
        self.assertFalse(pay_form.indexed_default, "Back in Bs. the box keeps the user's choice.")
        self.assertAlmostEqual(pay_form.amount, invoice_bs, places=2)
        self._pay(pay_form)
        self._assert_settled_without_bs_difference(invoice)

    def test_foreign_payment_ignores_the_not_indexed_company(self):
        """Company in "Not indexed" mode: a USD invoice paid in USD is indexed. It is
        booked at the payment date and leaves the exchange difference in Bs."""
        self.company.indexaxion_payment_mode = "not_indexed"
        self.company.indexed_default = False
        invoice = self._create_document(self.currency_usd, 100.0)

        pay_form = self._open_payment_form(invoice, self.currency_usd)
        wizard = pay_form.save()
        self.assertTrue(wizard.indexed_default, "The box shows the USD payment as indexed.")
        self.assertFalse(wizard._l10n_ve_fixed_invoice_rate())
        self.assertEqual(wizard._get_conversion_date(), self.payment_date)
        wizard.action_create_payments()

        invoice.invalidate_recordset()
        self.assertIn(invoice.payment_state, ("paid", "in_payment"))
        payment = self._last_payment(invoice)
        self.assertAlmostEqual(payment.foreign_rate, 50.0, places=4)
        self.assertFalse(self.currency_vef.is_zero(self._bs_exchange_difference(invoice)))

    def test_only_foreign_currency_invoices_force_their_rate(self):
        """The forced rate is the one of the foreign currency invoice. An invoice in the company
        currency always has rate 1: it is not a non-indexed payment and no rate is forced."""
        self.company.indexed_default = False
        for currency, expected_rate in ((self.currency_usd, 1 / 40.0), (self.currency_vef, None)):
            with self.subTest(currency=currency.name):
                invoice = self._create_document(currency, 100.0)
                self.assertAlmostEqual(invoice.invoice_currency_rate, expected_rate or 1.0, places=10)
                rates = []
                reconcile_payments = CorePaymentRegister._reconcile_payments

                def _reconcile_payments(wizard, to_process, edit_mode=False):
                    rates.extend(vals.get("rate") for vals in to_process)
                    return reconcile_payments(wizard, to_process, edit_mode=edit_mode)

                with patch.object(CorePaymentRegister, "_reconcile_payments", _reconcile_payments):
                    self._pay(self._pay_from_list(invoice))
                self.assertEqual(len(rates), 1)
                if expected_rate:
                    self.assertAlmostEqual(rates[0], expected_rate, places=10)
                else:
                    self.assertIsNone(rates[0])
                self._assert_settled_without_bs_difference(invoice)

    def test_early_payment_discount_does_not_apply_to_bs_payment(self):
        """Odoo only grants the early payment discount when paying in the invoice currency:
        paid in USD the discount applies (USD 98), paid in Bs. not indexed it does not, and
        the whole Bs. of issue settle the invoice with no difference in Bs."""
        invoice = self._create_document(self.currency_usd, 100.0, payment_term=self._early_discount_term())
        invoice_bs = self._invoice_bs_residual(invoice)

        usd_wizard = self._open_payment_form(invoice, self.currency_usd).save()
        self.assertTrue(usd_wizard.early_payment_discount_mode)
        self.assertAlmostEqual(usd_wizard.amount, 98.0, places=2)

        pay_form = self._open_payment_form(invoice, self.currency_vef, indexed_default=False)
        self.assertAlmostEqual(pay_form.amount, invoice_bs, places=2)
        wizard = self._pay(pay_form)
        self.assertFalse(wizard.early_payment_discount_mode)
        self._assert_settled_without_bs_difference(invoice)

    def test_early_payment_discount_in_grouped_bs_payment(self):
        """Same with several invoices in one payment."""
        self.company.indexed_default = False
        term = self._early_discount_term()
        invoices = (
            self._create_document(self.currency_usd, 100.0, payment_term=term)
            | self._create_document(self.currency_usd, 50.0, payment_term=term)
        )
        invoices_bs = sum(self._invoice_bs_residual(invoice) for invoice in invoices)

        pay_form = self._open_payment_form(invoices, self.currency_vef, group_payment=True)
        self.assertAlmostEqual(pay_form.amount, invoices_bs, places=2)
        self._pay(pay_form)

        for invoice in invoices:
            self._assert_settled_without_bs_difference(invoice)

    def test_non_indexed_bs_payment_of_customer_credit_note(self):
        self._assert_refund_settled_at_issue_rate("out_refund")

    def test_non_indexed_bs_payment_of_vendor_refund(self):
        self._assert_refund_settled_at_issue_rate("in_refund")

    def _assert_refund_settled_at_issue_rate(self, move_type):
        """USD 100 credit note at 40 paid in Bs. with the rate at 50: the Bs. 4,000 of issue,
        with no difference in Bs. and the USD 20 alternate difference recorded."""
        refund = self._create_document(self.currency_usd, 100.0, move_type=move_type)
        refund_bs = self._invoice_bs_residual(refund)
        alt_before = self._alternate_difference_entries(refund)

        pay_form = self._open_payment_form(refund, self.currency_vef, indexed_default=False)
        self.assertAlmostEqual(pay_form.amount, refund_bs, places=2)
        self._pay(pay_form)

        self._assert_settled_without_bs_difference(refund, alt_before, refund_bs)
        self.assertAlmostEqual(self._new_alternate_difference(refund, alt_before), 20.0, places=2)

    def test_non_indexed_bs_payment_of_bs_invoice_is_unchanged(self):
        """Bs. invoice paid in Bs.: no foreign currency involved, nothing changes."""
        invoice = self._create_document(self.currency_vef, 1000.0)

        pay_form = self._open_payment_form(invoice, self.currency_vef)
        self.assertFalse(pay_form.save()._l10n_ve_fixed_invoice_rate())
        self.assertAlmostEqual(pay_form.amount, invoice.amount_residual, places=2)
        self._pay(pay_form)
        self._assert_settled_without_bs_difference(invoice)
