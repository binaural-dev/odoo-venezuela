"""Diferencial cambiario en nota o asiento (89944) desde Apuntes contables.

Cada clase hereda una suite de este módulo que aplica créditos con «Agregar» de la factura y la
corre aplicándolos desde Contabilidad > Apuntes contables («Conciliar»), con `Form`. Las
aserciones son las mismas: lo que se compara es que la vista haga lo mismo que la factura.
"""
from odoo.tests import tagged

from odoo.addons.l10n_ve_accountant.tests.common_reconcile_from_journal_items import (
    ReconcileFromJournalItemsMixin,
)
from . import test_exchange_difference_with_igtf
from . import test_exchange_note_foreign_residual
from . import test_exchange_note_mixed_flow
from . import test_exchange_note_reversal


@tagged("reconcile_journal_items")
class TestJournalItemsExchangeDifferenceWithIGTF(ReconcileFromJournalItemsMixin, test_exchange_difference_with_igtf.TestExchangeDifferenceWithIGTF):
    pass


@tagged("reconcile_journal_items")
class TestJournalItemsExchangeNoteForeignResidual(ReconcileFromJournalItemsMixin, test_exchange_note_foreign_residual.TestExchangeNoteForeignResidual):
    pass


@tagged("reconcile_journal_items")
class TestJournalItemsExchangeNoteMixedFlow(ReconcileFromJournalItemsMixin, test_exchange_note_mixed_flow.TestExchangeNoteMixedFlow):
    pass


@tagged("reconcile_journal_items")
class TestJournalItemsExchangeNoteReversal(ReconcileFromJournalItemsMixin, test_exchange_note_reversal.TestExchangeNoteReversal):
    pass


from odoo.tests import Form  # noqa: E402

from . import test_exchange_mode_89944  # noqa: E402


@tagged("reconcile_journal_items")
class TestJournalItemsExchangeMode(test_exchange_mode_89944.TestExchangeMode89944):
    """«Registrar diferencial como» en «Conciliar» desde Apuntes contables, con `Form`. Solo hereda los
    fixtures: Odoo no recoge los métodos de prueba heredados."""

    def _open_from_journal_items(self, document, line):
        action = (self._rp_line(document) | line).action_reconcile()
        self.assertEqual(action["res_model"], "l10n_ve.reconcile.wizard")
        return self.env["l10n_ve.reconcile.wizard"].browse(action["res_id"])

    def _confirm(self, wizard):
        with Form(wizard) as form:
            form.acknowledged = True
        result = wizard.action_reconcile()
        self.assertNotEqual(result.get("res_model"), "l10n_ve.reconcile.wizard")
        self.env.invalidate_all()

    def test_customer_payment_recorded_as_entry(self):
        invoice = self._post(self._create_invoice("2026-01-01"))
        line = self._outstanding_payment("inbound", "customer", "2026-08-01")
        wizard = self._open_from_journal_items(invoice, line)
        self.assertAlmostEqual(abs(wizard.native), 400.0, places=2)
        with Form(wizard) as form:
            form.exchange_mode = "entry"
        wizard.action_preview()
        self._confirm(wizard)
        self._assert_entry(invoice)
        self._assert_closed(invoice)

    def test_vendor_payment_recorded_as_note_with_control_number(self):
        self.company.l10n_ve_exchange_use_nd_nc_vendor = False
        bill = self._post(self._create_bill("2026-01-01"))
        line = self._outstanding_payment("outbound", "supplier", "2026-08-01")
        wizard = self._open_from_journal_items(bill, line)
        with Form(wizard) as form:
            form.exchange_mode = "note"
        wizard.action_preview()
        with Form(wizard) as form:
            form.exchange_note_correlative = "00-NC-7104"
        self._confirm(wizard)
        note = self._assert_note(bill, "in_refund", 400.0, self.acc_exchange_gain)
        self.assertEqual(note.correlative, "00-NC-7104")
        self._assert_closed(bill)

    def test_changing_the_option_after_the_preview_shows_it_again(self):
        invoice = self._post(self._create_invoice("2026-01-01"))
        line = self._outstanding_payment("inbound", "customer", "2026-08-01")
        wizard = self._open_from_journal_items(invoice, line)
        with Form(wizard) as form:
            form.exchange_mode = "note"
        wizard.action_preview()
        with Form(wizard) as form:
            form.exchange_mode = "entry"  # changed without pressing Recalculate
            form.acknowledged = True
        result = wizard.action_reconcile()
        self.assertEqual(result["res_model"], "l10n_ve.reconcile.wizard", "Nothing is saved: it is shown again.")
        self.assertTrue(wizard.changed)
        self.assertFalse(wizard.acknowledged)
        self.assertFalse(self._rp_line(invoice).reconciled)
        self.assertFalse(self._notes(invoice))
        self._confirm(wizard)
        self._assert_entry(invoice)
        self._assert_closed(invoice)
