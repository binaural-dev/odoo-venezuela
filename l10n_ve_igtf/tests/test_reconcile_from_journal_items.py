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
    # A credit on the supplier advance account is on the bill's side: the invoice does not offer it.
    expected_left_out = dict.fromkeys((
        "test08_payment_from_invoice_with_igtf_journal_1",
        "test08_payment_from_invoice_with_igtf_journal_2",
        "test10_payment_from_invoice_with_igtf_journal",
    ), "Same side")


@tagged("reconcile_journal_items")
class TestJournalItemsProvidersSpecialVEF(ReconcileFromJournalItemsMixin, test_igtf_providers_special_VEF.TestIGTFNEW):
    # A credit on the supplier advance account is on the bill's side: the invoice does not offer it.
    expected_left_out = dict.fromkeys((
        "test08_payment_from_invoice_with_igtf_journal_1",
        "test08_payment_from_invoice_with_igtf_journal_2",
        "test10_payment_from_invoice_with_igtf_journal",
    ), "Same side")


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
        self.assertFalse(wizard.revalorize_needed, "Only the mixed mode asks")
        self._confirm(wizard)
        # Same as test_17: inactive applies the later rate.
        self.assertAlmostEqual(invoice.amount_residual, 10.82, 2)
        self.assertFalse(manual.reconciled)
        self.assertFalse(manual.matched_debit_ids | manual.matched_credit_ids)

    def test_mixed_asks_the_amount_and_follows_the_payment(self):
        payment = self._advance("mixed", revalorize=False)
        wizard = self._open_from_journal_items(self._invoice_bs(), self._advance_line(payment))
        self.assertTrue(wizard.revalorize_needed)
        self.assertEqual(wizard.revalorize_choice, "historic")
        payment = self._advance("mixed", revalorize=True)
        wizard = self._open_from_journal_items(self._invoice_bs(), self._advance_line(payment))
        self.assertEqual(wizard.revalorize_choice, "revalorized")

    def test_mixed_change_to_revalorized_in_the_form(self):
        payment = self._advance("mixed", revalorize=False)
        invoice = self._invoice_bs()
        wizard = self._open_from_journal_items(invoice, self._advance_line(payment))
        with Form(wizard) as form:
            form.revalorize_choice = "revalorized"
        wizard.action_preview()
        self._confirm(wizard)
        # Same as test_24 from the invoice.
        self.assertAlmostEqual(invoice.amount_residual, 10.82, 2)
        cross = payment.advanced_move_ids
        self._assert_cross_entry(cross, 10.82, D_INV)

    def test_mixed_historic_as_from_the_invoice(self):
        payment = self._advance("mixed", revalorize=False)
        invoice = self._invoice_bs()
        wizard = self._open_from_journal_items(invoice, self._advance_line(payment))
        self._confirm(wizard)
        # Same as test_25 from the invoice.
        self.assertAlmostEqual(invoice.amount_residual, 10.39, 2)
        self._assert_cross_entry(payment.advanced_move_ids, 10.82, _rv.D_ADV)


D_ADV = _rv.D_ADV
D_INV = _rv.D_INV
