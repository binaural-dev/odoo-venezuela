"""Corre pruebas existentes aplicando los créditos desde Contabilidad > Apuntes contables.

`ReconcileFromJournalItemsMixin` se hereda junto con una clase de pruebas que aplica créditos
con «Agregar» de la factura (`account.move.js_assign_outstanding_line`). Cada una de esas
llamadas pasa por la lista de apuntes: se seleccionan la línea por cobrar o por pagar de la
factura y el crédito, se pulsa «Conciliar» y se confirma el asistente con `Form`. Las
aserciones de la prueba original no cambian: si la vista aplica lo mismo que la factura, pasan.

Las llamadas internas de los módulos (el asistente mismo, la revisión del cruce, la nota de
débito de IGTF que aplica su propio crédito) no se desvían.
"""
import sys
import unittest
from unittest.mock import patch

from odoo.tests import Form

from odoo.addons.l10n_ve_accountant.models.exchange_preview import REHEARSAL_ATTR
from odoo.addons.l10n_ve_accountant.wizard.move_line_reconcile_wizard import FROM_JOURNAL_ITEMS

PASSTHROUGH = 'l10n_ve_test_invoice_widget'


class LeftOut(Exception):
    """The view left the credit out (it is not offered by the invoice): carries the reason shown."""


def reconcile_from_journal_items(invoice, line_id):
    """Aplica `line_id` a `invoice` desde la lista de apuntes, con `Form`. Devuelve lo mismo que el
    asistente (el resultado del último crédito aplicado, o la acción que cierra)."""
    env = invoice.env
    credit = env['account.move.line'].browse(line_id)
    selection = invoice.line_ids.filtered(
        lambda line: line.account_id.account_type in ('asset_receivable', 'liability_payable')
        and not line.reconciled) | credit
    action = selection.action_reconcile()
    if not (isinstance(action, dict) and action.get('res_model') == 'l10n_ve.reconcile.wizard'):
        return action
    Wizard = env['l10n_ve.reconcile.wizard'].with_context(action.get('context') or {})
    wizard = Wizard.browse(action['res_id'])
    with Form(wizard) as form:
        # The document that receives the credit is the one the test applied it from.
        form.document_ids.clear()
        form.document_ids.add(invoice)
        for index in range(len(form.plan_ids)):
            with form.plan_ids.edit(index) as row:
                row.apply = row.line_id == credit and row.document_id == invoice
    rejected = wizard.rejected_ids.filtered(lambda row: row.line_id == credit)
    if rejected:
        raise LeftOut(rejected.reason)
    wizard.action_preview()
    if wizard.message or wizard.date_message:
        with Form(wizard) as form:
            form.acknowledged = True
    result = wizard.action_reconcile()
    if isinstance(result, dict) and result.get('res_model') == 'l10n_ve.reconcile.wizard':
        raise AssertionError("The reconcile wizard showed the result again instead of applying it.")
    if isinstance(result, dict) and result.get('type') == 'ir.actions.act_window_close':
        return True
    return result


# What a user does from the invoice: a test applying a credit, or the invoice's own «Apply advance» window.
# A module that applies credits from its own code (a sync endpoint, a payment flow) keeps its own path.
USER_CALLERS = ('/tests/', 'revalorize_advance_wizard.py')


def _called_by_the_user(frame):
    return any(part in frame.f_code.co_filename for part in USER_CALLERS)


class ReconcileFromJournalItemsMixin:
    """Mezclar ANTES de la clase de pruebas: `class X(ReconcileFromJournalItemsMixin, TestY)`."""

    # Odoo only collects the test methods a class defines itself, unless it asks for inherited ones.
    allow_inherited_tests_method = True
    # Tests that hand `js_assign_outstanding_line` a line the invoice does not offer (the user cannot
    # pick it from the invoice): {test method: text of the reason the view must show}. The view must
    # leave it out; the test then goes on through the invoice to keep the rest of its checks.
    expected_left_out = {}

    def setUp(self):
        super().setUp()
        type(self)._l10n_ve_current_test = self._testMethodName

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if 'l10n_ve.reconcile.wizard' not in cls.env:
            # A module can extend these tests without depending on l10n_ve_accountant.
            raise unittest.SkipTest("Reconciling from Journal Items needs l10n_ve_accountant installed.")
        Move = cls.env.registry['account.move']
        original = Move.js_assign_outstanding_line

        def js_assign_outstanding_line(self, line_id):
            context = self.env.context
            if (context.get(FROM_JOURNAL_ITEMS) or context.get(PASSTHROUGH)
                    or getattr(self.env.cr, REHEARSAL_ATTR, None) is not None
                    or not _called_by_the_user(sys._getframe(1))):
                return original(self, line_id)
            try:
                return reconcile_from_journal_items(self, line_id)
            except LeftOut as left_out:
                test_class = cls
                expected = test_class.expected_left_out.get(getattr(test_class, '_l10n_ve_current_test', None))
                if not expected or expected not in str(left_out):
                    raise AssertionError("The view left the credit out: %s" % left_out) from None
                return original(self.with_context(**{PASSTHROUGH: True}), line_id)

        reviewed = Move.l10n_ve_assign_outstanding_reviewed

        def l10n_ve_assign_outstanding_reviewed(self, line_id):
            # The review of the invoice's cross keeps its own path.
            return reviewed(self.with_context(**{PASSTHROUGH: True}), line_id)

        cls.startClassPatcher(patch.object(Move, 'js_assign_outstanding_line', js_assign_outstanding_line))
        cls.startClassPatcher(patch.object(
            Move, 'l10n_ve_assign_outstanding_reviewed', l10n_ve_assign_outstanding_reviewed))
