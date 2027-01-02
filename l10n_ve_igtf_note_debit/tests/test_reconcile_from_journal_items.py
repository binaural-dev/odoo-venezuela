"""Nota de débito de IGTF desde Apuntes contables.

Cada clase hereda una suite de este módulo que aplica créditos con «Agregar» de la factura y la
corre aplicándolos desde Contabilidad > Apuntes contables («Conciliar»), con `Form`. Las
aserciones son las mismas: lo que se compara es que la vista haga lo mismo que la factura.
"""
from odoo.tests import tagged

from odoo.addons.l10n_ve_accountant.tests.common_reconcile_from_journal_items import (
    ReconcileFromJournalItemsMixin,
)
from . import test_igtf_note_debit_advance_payment
from . import test_igtf_note_debit_unit


@tagged("reconcile_journal_items")
class TestJournalItemsNoteDebitAdvancePayment(ReconcileFromJournalItemsMixin, test_igtf_note_debit_advance_payment.TestIgtfNoteDebitAdvancePayment):
    pass


@tagged("reconcile_journal_items")
class TestJournalItemsNoteDebitUnit(ReconcileFromJournalItemsMixin, test_igtf_note_debit_unit.TestIgtfNoteDebitUnit):
    pass
