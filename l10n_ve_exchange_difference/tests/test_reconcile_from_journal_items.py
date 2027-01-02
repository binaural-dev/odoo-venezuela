"""Diferencial cambiario en nota o asiento (89944) desde Apuntes contables.

Cada clase hereda una suite de este módulo que aplica créditos con «Agregar» de la factura y la
corre aplicándolos desde Contabilidad > Apuntes contables («Conciliar»), con `Form`. Las
aserciones son las mismas: lo que se compara es que la vista haga lo mismo que la factura.
"""
from odoo.tools import format_date
from odoo.tests import tagged

from odoo.addons.l10n_ve_accountant.tests.common_reconcile_from_journal_items import (
    CHECK_VIEW,
    ReconcileFromJournalItemsMixin,
    acknowledge,
    shows_check,
    verify,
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


from odoo import Command  # noqa: E402
from odoo.tests import Form  # noqa: E402

from . import test_exchange_mode_89944  # noqa: E402


@tagged("reconcile_journal_items")
class TestJournalItemsExchangeMode(test_exchange_mode_89944.TestExchangeMode89944):
    """«Registrar diferencial como» en «Conciliar» desde Apuntes contables, con `Form`. Solo hereda los
    fixtures: Odoo no recoge los métodos de prueba heredados."""

    def _open_from_journal_items(self, *lines):
        """«Conciliar» on the selected journal items, then «Verify», as the user does."""
        action = self.env["account.move.line"].concat(*lines).action_reconcile()
        self.assertEqual(action["res_model"], "l10n_ve.reconcile.wizard")
        wizard = self.env["l10n_ve.reconcile.wizard"].browse(action["res_id"])
        verify(wizard)
        return wizard

    def _confirm(self, wizard):
        acknowledge(wizard)
        result = wizard.action_reconcile()
        self.assertFalse(shows_check(result))
        self.env.invalidate_all()

    def _choose(self, wizard, mode, correlative=None, row=0):
        """«Registrar como» of one credit, in its row of the verification window, as the user does."""
        with Form(wizard, view=CHECK_VIEW) as form:
            with form.plan_ids.edit(row) as plan:
                plan.exchange_mode = mode
                if correlative:
                    plan.exchange_note_correlative = correlative

    def test_customer_payment_recorded_as_entry(self):
        invoice = self._post(self._create_invoice("2026-01-01"))
        line = self._outstanding_payment("inbound", "customer", "2026-08-01")
        wizard = self._open_from_journal_items(self._rp_line(invoice), line)
        self.assertAlmostEqual(abs(wizard.native), 400.0, places=2)
        self._choose(wizard, "entry")
        verify(wizard)
        self._confirm(wizard)
        self._assert_entry(invoice)
        self._assert_closed(invoice)

    def test_vendor_payment_recorded_as_note_with_control_number(self):
        self.company.l10n_ve_exchange_use_nd_nc_vendor = False
        bill = self._post(self._create_bill("2026-01-01"))
        line = self._outstanding_payment("outbound", "supplier", "2026-08-01")
        wizard = self._open_from_journal_items(self._rp_line(bill), line)
        self._choose(wizard, "note")
        verify(wizard)
        self._choose(wizard, "note", correlative="00-NC-7104")
        self._confirm(wizard)
        note = self._assert_note(bill, "in_refund", 400.0, self.acc_exchange_gain)
        self.assertEqual(note.correlative, "00-NC-7104")
        self._assert_closed(bill)

    def test_changing_the_option_after_the_preview_shows_it_again(self):
        invoice = self._post(self._create_invoice("2026-01-01"))
        line = self._outstanding_payment("inbound", "customer", "2026-08-01")
        wizard = self._open_from_journal_items(self._rp_line(invoice), line)
        self._choose(wizard, "note")
        verify(wizard)
        self._choose(wizard, "entry")  # changed without verifying again
        acknowledge(wizard)
        result = wizard.action_reconcile()
        self.assertTrue(shows_check(result), "Nothing is saved: it is shown again.")
        self.assertTrue(wizard.changed)
        self.assertFalse(wizard.acknowledged)
        self.assertFalse(self._rp_line(invoice).reconciled)
        self.assertFalse(self._notes(invoice))
        self._confirm(wizard)
        self._assert_entry(invoice)
        self._assert_closed(invoice)

    def _sequence_numbers(self):
        """Next number of every sequence and date range: `nextval` is not undone by a rollback."""
        self.env.invalidate_all()
        numbers = {("seq", s.id): s.number_next_actual for s in self.env["ir.sequence"].sudo().search([])}
        numbers.update({("range", r.id): r.number_next_actual
                        for r in self.env["ir.sequence.date_range"].sudo().search([])})
        return numbers

    def _saved_records(self):
        return {model: self.env[model].sudo().search_count([])
                for model in ("account.move", "account.move.line", "account.partial.reconcile",
                              "account.full.reconcile")}

    def test_verify_saves_nothing_and_takes_no_number(self):
        """«Verify» (twice) and «Back» rehearse the cross with a note and roll it back: no entry, line or
        reconciliation is left and no sequence number is taken. «Reconcile» then numbers the note with
        the first free number of its journal."""
        self.company.l10n_ve_exchange_use_nd_nc_vendor = False
        bill = self._post(self._create_bill("2026-01-01"))
        line = self._outstanding_payment("outbound", "supplier", "2026-08-01")
        residual, state = bill.amount_residual, bill.payment_state
        records, numbers = self._saved_records(), self._sequence_numbers()
        wizard = self._open_from_journal_items(self._rp_line(bill), line)
        self._choose(wizard, "note")
        verify(wizard)
        self._choose(wizard, "note", correlative="00-NC-7401")
        self.assertTrue(self._rows_with_exchange(wizard), "The rehearsal found the exchange difference")
        self.assertEqual(wizard.action_back(), {"type": "ir.actions.client", "tag": "l10n_ve_reconcile_back"})
        self.env.invalidate_all()
        self.assertEqual(self._saved_records(), records, "The rehearsal leaves nothing saved")
        self.assertEqual(self._sequence_numbers(), numbers, "The rehearsal takes no sequence number")
        self.assertFalse(line.reconciled)
        self.assertFalse(self._notes(bill))
        self.assertEqual((bill.amount_residual, bill.payment_state), (residual, state))

        self._confirm(wizard)
        note = self._assert_note(bill, "in_refund", 400.0, self.acc_exchange_gain)
        self.assertEqual(note.correlative, "00-NC-7401")
        taken = {key: value - numbers[key] for key, value in self._sequence_numbers().items()
                 if key in numbers and value != numbers[key]}
        sequence = note.journal_id.refund_sequence_id
        self.assertEqual(sum(value for (kind, rid), value in taken.items()
                             if (kind, rid) == ("seq", sequence.id)
                             or (kind == "range" and rid in sequence.date_range_ids.ids)), 1,
                         "Only the real run takes the note's number")
        self._assert_closed(bill)

    def _rows_with_exchange(self, wizard):
        return wizard.plan_ids.sorted("sequence").filtered(lambda plan: plan.exchange_native)

    def test_each_vendor_credit_chooses_note_or_entry(self):
        """Two bills paid with two payments: one credit as a note with its control number, the other as an entry.
        Each bill ends as if its credit had been applied from it with that option."""
        self.company.l10n_ve_exchange_use_nd_nc_vendor = False
        older, newer = self._post(self._create_bill("2026-01-01")), self._post(self._create_bill("2026-01-01"))
        first = self._outstanding_payment("outbound", "supplier", "2026-08-01")
        second = self._outstanding_payment("outbound", "supplier", "2026-08-01")
        wizard = self._open_from_journal_items(self._rp_line(older), self._rp_line(newer), first, second)
        rows = self._rows_with_exchange(wizard)
        self.assertEqual(len(rows), 2, "One exchange difference per credit")
        self.assertTrue(all(rows.mapped("exchange_note_available")))
        self.assertTrue(wizard.exchange_choice_shown)
        plans = wizard.plan_ids.sorted("sequence")
        self._choose(wizard, "note", row=list(plans).index(rows[0]))
        self._choose(wizard, "entry", row=list(plans).index(rows[1]))
        verify(wizard)
        rows = self._rows_with_exchange(wizard)
        self.assertEqual(rows.mapped("exchange_mode"), ["note", "entry"])
        self.assertTrue(wizard.exchange_correlative_shown)
        self._choose(wizard, "note", correlative="00-NC-7201", row=list(plans).index(rows[0]))
        self._confirm(wizard)
        note = self._assert_note(older, "in_refund", 400.0, self.acc_exchange_gain)
        self.assertEqual(note.correlative, "00-NC-7201")
        self._assert_entry(newer)
        self._assert_closed(older)
        self._assert_closed(newer)

    def test_each_vendor_note_gets_its_own_control_number(self):
        self.company.l10n_ve_exchange_use_nd_nc_vendor = True
        older, newer = self._post(self._create_bill("2026-01-01")), self._post(self._create_bill("2026-01-01"))
        first = self._outstanding_payment("outbound", "supplier", "2026-08-01")
        second = self._outstanding_payment("outbound", "supplier", "2026-08-01")
        wizard = self._open_from_journal_items(self._rp_line(older), self._rp_line(newer), first, second)
        plans = list(wizard.plan_ids.sorted("sequence"))
        rows = self._rows_with_exchange(wizard)
        self.assertEqual(rows.mapped("exchange_mode"), ["note", "note"], "The company setting comes first")
        for row, number in zip(rows, ("00-NC-7301", "00-NC-7302")):
            self._choose(wizard, "note", correlative=number, row=plans.index(row))
        self._confirm(wizard)
        self.assertEqual(self._notes(older).correlative, "00-NC-7301")
        self.assertEqual(self._notes(newer).correlative, "00-NC-7302")

    def test_each_note_shows_the_date_the_locked_period_moves_it_to(self):
        invoice = self._post(self._set_document_date(self._create_invoice("2026-01-01"), "2026-01-01"))
        other = self._post(self._set_document_date(self._create_invoice("2026-01-01"), "2026-01-01"))
        first = self._outstanding_payment("inbound", "customer", "2026-08-01")
        second = self._outstanding_payment("inbound", "customer", "2026-08-01")
        self.company.sale_lock_date = "2026-09-30"
        wizard = self._open_from_journal_items(self._rp_line(invoice), self._rp_line(other), first, second)
        plans = list(wizard.plan_ids.sorted("sequence"))
        for row in self._rows_with_exchange(wizard):
            self._choose(wizard, "note", row=plans.index(row))
        verify(wizard)
        rows = self._rows_with_exchange(wizard)
        self.assertEqual(len(rows), 2)
        self.assertTrue(wizard.date_message)
        for row in rows:
            self.assertGreater(str(row.exchange_date), "2026-09-30", "Shown after the locked period")
            self.assertIn("Locked period", row.exchange_date_warning)
            self.assertIn(format_date(self.env, row.exchange_date), row.exchange_date_warning,
                          "The notice on the row says where the date moves")
        shown = {row.document_id: row.exchange_date for row in rows}
        self._confirm(wizard)
        for document, date in shown.items():
            self.assertEqual(self._notes(document).date, date, document.name)

    def test_a_cross_made_meanwhile_shows_the_new_result_again(self):
        """Someone applies the payment the plan uses to another invoice while the wizard is open: Reconcile
        saves nothing and shows the new result, now with the other payment and its own rate."""
        self.usd.write({"rate_ids": [Command.create({"name": "2026-09-01", "company_rate": 1 / 38.0})]})
        invoice = self._post(self._create_invoice("2026-01-01"))
        other = self._post(self._create_invoice("2026-01-01"))
        first = self._outstanding_payment("inbound", "customer", "2026-08-01")
        second = self._outstanding_payment("inbound", "customer", "2026-09-01")
        wizard = self._open_from_journal_items(self._rp_line(invoice), first, second)
        shown = wizard.native
        acknowledge(wizard)
        used = wizard.plan_ids.filtered("applied").line_id
        self.assertEqual(len(used), 1)
        left = (first | second) - used
        other.js_assign_outstanding_line(used.id)
        self.assertTrue(used.reconciled)
        result = wizard.action_reconcile()
        self.assertTrue(shows_check(result), "Nothing is saved: it is shown again.")
        self.assertTrue(wizard.changed)
        self.assertNotAlmostEqual(wizard.native, shown, places=2)
        self.assertFalse(self._rp_line(invoice).reconciled)
        self._confirm(wizard)
        self.assertTrue(left.reconciled)
        self._assert_closed(invoice)
