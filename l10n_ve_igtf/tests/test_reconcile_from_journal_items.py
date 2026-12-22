"""IGTF, anticipos y revalorización (88205) desde Apuntes contables.

Cada clase hereda una suite de este módulo que aplica créditos con «Agregar» de la factura y la
corre aplicándolos desde Contabilidad > Apuntes contables («Conciliar»), con `Form`. Las
aserciones son las mismas: lo que se compara es que la vista haga lo mismo que la factura.
"""
from odoo.tests import tagged

from odoo.addons.l10n_ve_accountant.tests.common_reconcile_from_journal_items import (
    ReconcileFromJournalItemsMixin,
)
from . import test_igtf_partner_formal_VEF
from . import test_igtf_partner_special_VEF
from . import test_igtf_providers_formal_VEF
from . import test_igtf_providers_special_VEF
from . import test_igtf_principal_matrix
from . import test_igtf_rounding_account
from . import test_outstanding_widget_amount
from . import test_payment_register_review_88008
from . import test_remove_igtf_without_igtf_line
from . import test_revalorize_alter_advance_wizard
from . import test_unreconcile_advance_cross


@tagged("reconcile_journal_items")
class TestJournalItemsPartnerFormalVEF(ReconcileFromJournalItemsMixin, test_igtf_partner_formal_VEF.TestIGTFNEW):
    pass


@tagged("reconcile_journal_items")
class TestJournalItemsPartnerSpecialVEF(ReconcileFromJournalItemsMixin, test_igtf_partner_special_VEF.TestIGTFNEW):
    pass


@tagged("reconcile_journal_items")
class TestJournalItemsProvidersFormalVEF(ReconcileFromJournalItemsMixin, test_igtf_providers_formal_VEF.TestIGTFNEW):
    # A line of an advance cross entry: only the cross reconciles it, the bill does not offer it.
    expected_left_out = dict.fromkeys((
        "test08_payment_from_invoice_with_igtf_journal_1",
        "test08_payment_from_invoice_with_igtf_journal_2",
        "test10_payment_from_invoice_with_igtf_journal",
    ), "Advance cross entry")


@tagged("reconcile_journal_items")
class TestJournalItemsProvidersSpecialVEF(ReconcileFromJournalItemsMixin, test_igtf_providers_special_VEF.TestIGTFNEW):
    # A line of an advance cross entry: only the cross reconciles it, the bill does not offer it.
    expected_left_out = dict.fromkeys((
        "test08_payment_from_invoice_with_igtf_journal_1",
        "test08_payment_from_invoice_with_igtf_journal_2",
        "test10_payment_from_invoice_with_igtf_journal",
    ), "Advance cross entry")


@tagged("reconcile_journal_items")
class TestJournalItemsPrincipalMatrix(ReconcileFromJournalItemsMixin, test_igtf_principal_matrix.TestIgtfPrincipalMatrix):
    pass


@tagged("reconcile_journal_items")
class TestJournalItemsRoundingAccount(ReconcileFromJournalItemsMixin, test_igtf_rounding_account.TestIgtfRoundingAccount):
    pass


@tagged("reconcile_journal_items")
class TestJournalItemsOutstandingWidgetAmount(ReconcileFromJournalItemsMixin, test_outstanding_widget_amount.TestOutstandingWidgetAmount):
    pass


@tagged("reconcile_journal_items")
class TestJournalItemsPaymentRegisterReview88008(ReconcileFromJournalItemsMixin, test_payment_register_review_88008.TestPaymentRegisterReview88008):
    pass


@tagged("reconcile_journal_items")
class TestJournalItemsRemoveIgtfWithoutIgtfLine(ReconcileFromJournalItemsMixin, test_remove_igtf_without_igtf_line.TestRemoveIgtfWithoutIgtfLine):
    pass


@tagged("reconcile_journal_items")
class TestJournalItemsRevalorizeAlterAdvanceWizard(ReconcileFromJournalItemsMixin, test_revalorize_alter_advance_wizard.TestRevalorizeAlterAdvanceWizard):
    pass


@tagged("reconcile_journal_items")
class TestJournalItemsUnreconcileAdvanceCross(ReconcileFromJournalItemsMixin, test_unreconcile_advance_cross.TestUnreconcileAdvanceCross):
    pass


from odoo import Command  # noqa: E402
from odoo.tests import Form  # noqa: E402

from . import test_revalorize_alter_advance_wizard as _rv  # noqa: E402


@tagged("reconcile_journal_items")
class TestJournalItemsAdvances(_rv.TestRevalorizeAlterAdvanceWizard):
    """Anticipos en «Conciliar» desde Apuntes contables, con `Form`. Solo hereda los fixtures (Odoo no
    recoge los métodos de prueba heredados). Montos del ticket 88205: anticipo de 10.000 Bs, factura de
    21,64 USD."""

    def _receivable(self, invoice):
        return invoice.line_ids.filtered(lambda l: l.account_type in ("asset_receivable", "liability_payable"))

    def _open_from_journal_items(self, invoice, *lines):
        selection = self._receivable(invoice)
        for line in lines:
            selection |= line
        action = selection.action_reconcile()
        self.assertEqual(action["res_model"], "l10n_ve.reconcile.wizard")
        return self.env["l10n_ve.reconcile.wizard"].browse(action["res_id"])

    def _confirm(self, wizard):
        if wizard.message or wizard.date_message:
            with Form(wizard) as form:
                form.acknowledged = True
        result = wizard.action_reconcile()
        self.assertNotEqual(result.get("res_model"), "l10n_ve.reconcile.wizard")

    def _manual_advance_entry(self, amount=5000.0):
        journal = self.env["account.journal"].search(
            [("type", "=", "general"), ("company_id", "=", self.company.id)], limit=1)
        entry = self.env["account.move"].create({
            "move_type": "entry", "journal_id": journal.id, "date": D_ADV,
            "line_ids": [
                Command.create({"account_id": self.adv_customer.id, "partner_id": self.partner.id,
                                "credit": amount}),
                Command.create({"account_id": self.bank["VEF"].default_account_id.id, "debit": amount}),
            ],
        })
        entry.action_post()
        return entry.line_ids.filtered(lambda l: l.account_id == self.adv_customer)

    def test_advance_applied_and_manual_entry_left_out(self):
        payment = self._advance("inactive")
        manual = self._manual_advance_entry()
        invoice = self._invoice_bs()
        wizard = self._open_from_journal_items(invoice, self._advance_line(payment), manual)
        self.assertEqual(wizard.plan_ids.line_id, self._advance_line(payment))
        self.assertEqual(wizard.rejected_ids.line_id, manual)
        self.assertIn("does not come from a payment", wizard.rejected_ids.reason)
        self.assertTrue(wizard.revalorize_needed, "The rates and amounts of a Bs advance are shown in every mode")
        self.assertFalse(wizard.revalorize_mixed, "Only the mixed mode lets the user choose")
        self.assertEqual(wizard.plan_ids.revalorize_choice, "revalorized", "Inactive: the later rate")
        self._confirm(wizard)
        # Same as test_17: inactive applies the later rate.
        self.assertAlmostEqual(invoice.amount_residual, 10.82, 2)
        self.assertFalse(manual.reconciled)
        self.assertFalse(manual.matched_debit_ids | manual.matched_credit_ids)

    def _choose(self, wizard, choices):
        """Pick the option of each advance row in the window ({payment: choice}) and recalculate."""
        with Form(wizard) as form:
            for index in range(len(form.plan_ids)):
                with form.plan_ids.edit(index) as row:
                    line = row.line_id
                    payment = line.payment_id or line.move_id.origin_payment_advanced_payment_id
                    if payment in choices:
                        row.revalorize_choice = choices[payment]
        wizard.action_preview()

    def test_mixed_asks_the_amount_and_follows_the_payment(self):
        historic = self._advance("mixed", revalorize=False)
        revalorized = self._advance("mixed", revalorize=True)
        wizard = self._open_from_journal_items(
            self._invoice_bs(), self._advance_line(historic), self._advance_line(revalorized))
        self.assertTrue(wizard.revalorize_needed)
        self.assertTrue(wizard.revalorize_mixed)
        rows = {plan.line_id: plan for plan in wizard.plan_ids}
        self.assertEqual(rows[self._advance_line(historic)].revalorize_choice, "historic")
        self.assertEqual(rows[self._advance_line(revalorized)].revalorize_choice, "revalorized")
        self.assertEqual(wizard.advance_plan_ids, wizard.plan_ids)

    def test_each_advance_shows_what_the_apply_advance_window_shows(self):
        payment = self._advance("mixed", revalorize=False)
        invoice = self._invoice_bs()
        window = self._open_wizard(invoice, payment)
        row = self._open_from_journal_items(invoice, self._advance_line(payment)).plan_ids
        self.assertAlmostEqual(row.advance_bs, window.amount_bs, 2)
        self.assertEqual(row.historic_date, window.historic_date)
        self.assertAlmostEqual(row.historic_rate, window.historic_rate, 4)
        self.assertEqual(row.conversion_date, window.invoice_date)
        self.assertAlmostEqual(row.conversion_rate, window.invoice_rate, 4)
        self.assertAlmostEqual(row.amount_historic, window.amount_historic, 2)
        self.assertAlmostEqual(row.amount_revalorized, window.amount_revalorized, 2)
        self.assertAlmostEqual(row.amount, window.amount_historic, 2, "The available amount follows the option")

    def test_mixed_change_to_revalorized_in_the_form(self):
        payment = self._advance("mixed", revalorize=False)
        invoice = self._invoice_bs()
        wizard = self._open_from_journal_items(invoice, self._advance_line(payment))
        self._choose(wizard, {payment: "revalorized"})
        self.assertAlmostEqual(wizard.plan_ids.amount, wizard.plan_ids.amount_revalorized, 2)
        self.assertAlmostEqual(wizard.summary_ids.residual_after, 10.82, 2)
        self._confirm(wizard)
        # Same as test_24 from the invoice.
        self.assertAlmostEqual(invoice.amount_residual, 10.82, 2)
        self._assert_cross_entry(payment.advanced_move_ids, 10.82, D_INV)

    def test_mixed_historic_as_from_the_invoice(self):
        payment = self._advance("mixed", revalorize=False)
        invoice = self._invoice_bs()
        wizard = self._open_from_journal_items(invoice, self._advance_line(payment))
        self.assertAlmostEqual(wizard.summary_ids.residual_after, 10.39, 2)
        self.assertEqual(wizard.summary_ids.payment_state, "partial")
        self._confirm(wizard)
        # Same as test_25 from the invoice.
        self.assertAlmostEqual(invoice.amount_residual, 10.39, 2)
        self._assert_cross_entry(payment.advanced_move_ids, 10.82, _rv.D_ADV)

    def test_mixed_two_advances_each_with_its_option(self):
        p1 = self._advance("mixed", amount=5000.0, revalorize=True)
        p2 = self._advance("mixed", amount=5000.0, revalorize=False)
        invoice = self._invoice_bs()
        wizard = self._open_from_journal_items(invoice, self._advance_line(p1), self._advance_line(p2))
        self._choose(wizard, {p1: "revalorized", p2: "historic"})
        self.assertAlmostEqual(wizard.summary_ids.residual_after, 10.61, 2)
        self._confirm(wizard)
        # Same as test_26 from the invoice.
        self.assertAlmostEqual(invoice.amount_residual, 10.61, 2)
        self._assert_cross_entry(p1.advanced_move_ids, 5.41, D_INV, bs=5000.0)
        self._assert_cross_entry(p2.advanced_move_ids, 5.41, _rv.D_ADV, bs=5000.0)

    def test_changing_one_advance_option_without_recalculating_shows_it_again(self):
        p1 = self._advance("mixed", amount=5000.0, revalorize=True)
        p2 = self._advance("mixed", amount=5000.0, revalorize=False)
        invoice = self._invoice_bs()
        wizard = self._open_from_journal_items(invoice, self._advance_line(p1), self._advance_line(p2))
        with Form(wizard) as form:
            with form.plan_ids.edit(1) as row:
                row.revalorize_choice = "revalorized" if row.revalorize_choice == "historic" else "historic"
            form.acknowledged = True
        result = wizard.action_reconcile()
        self.assertEqual(result["res_model"], "l10n_ve.reconcile.wizard")
        self.assertTrue(wizard.changed)
        self.assertEqual(invoice.payment_state, "not_paid")

    def test_advance_with_a_usd_payment_keeps_the_advance_option(self):
        advance = self._advance("mixed", amount=5000.0, revalorize=False)
        usd = self._outstanding_line(self.bank["USD"], 5.0, self.usd, _rv.D_INV)
        invoice = self._invoice_bs()
        wizard = self._open_from_journal_items(invoice, self._advance_line(advance), usd)
        rows = {plan.line_id: plan for plan in wizard.plan_ids}
        self.assertTrue(rows[self._advance_line(advance)].revalorize_applies)
        self.assertFalse(rows[usd].revalorize_applies, "A USD payment has no Bs option")
        self.assertEqual(wizard.advance_plan_ids.line_id, self._advance_line(advance))
        self._choose(wizard, {advance: "revalorized"})
        shown = wizard.summary_ids.residual_after
        self._confirm(wizard)
        self.assertAlmostEqual(invoice.amount_residual, shown, 2)
        self._assert_cross_entry(advance.advanced_move_ids, 5.41, D_INV, bs=5000.0)
        self.assertTrue(usd.reconciled)
        # From the invoice, in the same order: the same result.
        control_advance = self._advance("mixed", amount=5000.0, revalorize=False)
        control_usd = self._outstanding_line(self.bank["USD"], 5.0, self.usd, _rv.D_INV)
        control = self._invoice_bs()
        for plan in wizard.plan_ids.sorted("sequence"):
            if plan.line_id == usd:
                control.js_assign_outstanding_line(control_usd.id)
            else:
                self._apply(control, control_advance, choice="revalorized")
        self.assertAlmostEqual(control.amount_residual, invoice.amount_residual, 2)

    def test_advance_bigger_than_the_invoice_leaves_the_rest(self):
        payment = self._advance("inactive")
        invoice = self._invoice_bs(price=5.41)
        wizard = self._open_from_journal_items(invoice, self._advance_line(payment))
        self.assertEqual(wizard.summary_ids.payment_state, "paid")
        self.assertAlmostEqual(wizard.summary_ids.residual_after, 0.0, 2)
        self.assertAlmostEqual(wizard.plan_ids.credit_left, 5000.0, 2)
        self._confirm(wizard)
        # Same as test_21 from the invoice.
        self.assertEqual(invoice.payment_state, "paid")
        self.assertAlmostEqual(abs(self._advance_line(payment).amount_residual), 5000.0, 2)

    def test_advance_cross_entry_lines_are_left_out(self):
        payment = self._advance("inactive")
        first = self._invoice_bs(price=5.41)
        cross = self._apply(first, payment)
        self.assertTrue(cross.is_advance_move)
        second = self._invoice_bs()
        cross_lines = cross.line_ids.filtered(lambda l: l.partner_id)
        wizard = self._open_from_journal_items(second, self._advance_line(payment), *cross_lines)
        self.assertEqual(wizard.plan_ids.line_id, self._advance_line(payment), "The rest of the advance is offered")
        self.assertEqual(wizard.rejected_ids.line_id, cross_lines)
        for reason in wizard.rejected_ids.mapped("reason"):
            self.assertIn("Advance cross entry", reason)
        self._confirm(wizard)
        self.assertEqual(cross.state, "posted", "The first cross is untouched")
        self.assertEqual(first.payment_state, "paid")

D_ADV = _rv.D_ADV
D_INV = _rv.D_INV
