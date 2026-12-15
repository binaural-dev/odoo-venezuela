from lxml import etree

from odoo.exceptions import UserError
from odoo.tests import Form, tagged

from .common import ExchangeNoteCommon

RECEIVABLE_PAYABLE = ("asset_receivable", "liability_payable")


@tagged("l10n_ve_exchange_difference", "-at_install", "post_install")
class TestExchangeMode89944(ExchangeNoteCommon):
    """TA-89944: al pagar (asistente «Pagar») o al aplicar un pago pendiente
    («Agregar»), el usuario elige si el diferencial cambiario se registra con
    nota de débito/crédito o con el asiento automático, en clientes y en
    proveedores.

    Tasas del fixture: 40 Bs/USD el 2026-01-01 y el 2026-01-15, 36 Bs/USD el
    2026-08-01. Un documento de 100 USD vale 4.000 Bs a 40 y 3.600 Bs a 36: el
    diferencial es de 400 Bs."""

    _correlative = 0

    # --- Helpers -----------------------------------------------------------------------------

    def _create_bill(self, invoice_date, price=100.0):
        TestExchangeMode89944._correlative += 1
        with Form(self.env["account.move"].with_context(default_move_type="in_invoice")) as bill_form:
            bill_form.partner_id = self.partner
            bill_form.invoice_date = invoice_date
            bill_form.journal_id = self.purchase_journal
            bill_form.currency_id = self.usd
            bill_form.correlative = "00-89944-%04d" % TestExchangeMode89944._correlative
            # El número del proveedor solo se ve (y se exige) mientras el diario muestra la vista
            # previa de la secuencia (l10n_ve_invoice).
            if not bill_form._get_modifier("name", "invisible"):
                bill_form.name = "FAC-89944-%04d" % TestExchangeMode89944._correlative
        bill = bill_form.save()
        with Form(bill) as bill_edit:
            with bill_edit.invoice_line_ids.new() as line:
                line.product_id = self.sale_product
                line.quantity = 1
                line.price_unit = price
        return bill_edit.save()

    def _post(self, moves):
        drafts = moves.filtered(lambda m: m.state == "draft")
        if drafts:
            drafts.with_context(move_action_post_alert=True).action_post()
        return moves

    def _payment_wizard(self, moves, payment_date, amount=None, group_payment=None):
        self._post(moves)
        with Form.from_action(self.env, moves.action_register_payment()) as pay_form:
            pay_form.journal_id = self.usd_bank_journal
            pay_form.payment_date = payment_date
            if amount is not None:
                pay_form.amount = amount
            if group_payment is not None:
                pay_form.group_payment = group_payment
        return pay_form.record

    def _create_payments_reviewed(self, wizard, mode=None, correlative=None):
        """Como el botón «Crear pago»: con diferencial se reabre el asistente con la
        revisión, se elige cómo registrarlo y se confirma (dos veces si se cambió)."""
        result = wizard.with_context(l10n_ve_payment_review=True).action_create_payments()
        for _attempt in range(3):
            if not (isinstance(result, dict) and result.get("res_model") == wizard._name):
                return result
            with Form(wizard) as review:
                if mode and review.l10n_ve_exchange_mode != mode:
                    review.l10n_ve_exchange_mode = mode
                if correlative and not review._get_modifier("l10n_ve_exchange_note_correlative", "invisible"):
                    review.l10n_ve_exchange_note_correlative = correlative
                review.l10n_ve_review_acknowledged = True
            result = wizard.with_context(l10n_ve_payment_review=True).action_create_payments()
        self.fail("La revisión del pago no terminó.")

    def _pay(self, moves, payment_date, mode=None, amount=None, group_payment=None, correlative=None):
        wizard = self._payment_wizard(moves, payment_date, amount=amount, group_payment=group_payment)
        self._create_payments_reviewed(wizard, mode, correlative)
        self.env.invalidate_all()

    def _notes(self, invoice):
        return self.env["account.move"].search([
            ("l10n_ve_exchange_invoice_id", "=", invoice.id),
            ("l10n_ve_exchange_original_id", "=", False),
            ("move_type", "!=", "entry"),
        ])

    def _rp_line(self, invoice):
        return invoice.line_ids.filtered(lambda l: l.account_type in RECEIVABLE_PAYABLE)

    def _exchange_entries(self, invoice):
        line = self._rp_line(invoice)
        partials = line.matched_debit_ids | line.matched_credit_ids
        counterparts = partials.debit_move_id | partials.credit_move_id
        partials |= counterparts.matched_debit_ids | counterparts.matched_credit_ids
        return partials.exchange_move_id

    def _assert_closed(self, invoice):
        line = self._rp_line(invoice)
        self.assertTrue(line.reconciled, "La CxC/CxP de %s debió quedar conciliada." % invoice.name)
        self.assertTrue(self.company.currency_id.is_zero(line.amount_residual), "Residual en Bs distinto de 0.")
        self.assertTrue(self.usd.is_zero(line.amount_residual_currency), "Residual en USD distinto de 0.")
        self.assertIn(invoice.payment_state, ("paid", "in_payment"))

    def _assert_note(self, invoice, move_type, amount, account):
        notes = self._notes(invoice)
        self.assertEqual(len(notes), 1, "Debió emitirse una sola nota.")
        self.assertEqual(notes.move_type, move_type)
        self.assertEqual(notes.state, "posted")
        self.assertEqual(notes.currency_id, self.company.currency_id)
        self.assertAlmostEqual(notes.amount_total, amount, places=2)
        for line in notes.line_ids:
            self.assertFalse(line.foreign_debit or line.foreign_credit, "La nota va con 0 en USD.")
        self.assertEqual(notes.invoice_line_ids.account_id, account)
        self.assertFalse(self._exchange_entries(invoice), "Con nota no debe haber asiento automático.")
        return notes

    def _assert_entry(self, invoice):
        self.assertFalse(self._notes(invoice), "Con asiento contable no debe emitirse ninguna nota.")
        self.assertTrue(self._exchange_entries(invoice), "Debió crearse el asiento automático de diferencial.")

    # --- Valor por defecto y disponibilidad ----------------------------------------------------

    def test_default_comes_from_each_setting(self):
        invoice = self._post(self._create_invoice("2026-01-01"))
        bill = self._post(self._create_bill("2026-01-01"))
        self.assertTrue(self.company.l10n_ve_exchange_use_nd_nc)
        self.assertFalse(self.company.l10n_ve_exchange_use_nd_nc_vendor)
        self.assertEqual(self._payment_wizard(invoice, "2026-08-01").l10n_ve_exchange_mode, "note")
        self.assertEqual(self._payment_wizard(bill, "2026-08-01").l10n_ve_exchange_mode, "entry")

        self.company.write({"l10n_ve_exchange_use_nd_nc": False, "l10n_ve_exchange_use_nd_nc_vendor": True})
        self.assertEqual(self._payment_wizard(invoice, "2026-08-01").l10n_ve_exchange_mode, "entry")
        wizard = self._payment_wizard(bill, "2026-08-01")
        self.assertEqual(wizard.l10n_ve_exchange_mode, "note")
        self.assertTrue(wizard.l10n_ve_exchange_note_available)

    def test_partner_not_allowed_offers_only_entry(self):
        self.company.l10n_ve_exchange_validate_partner_note = True
        self.partner.with_company(self.company).l10n_ve_exchange_allow_note = False
        invoice = self._create_invoice("2026-01-01")
        wizard = self._payment_wizard(invoice, "2026-08-01")
        self.assertFalse(wizard.l10n_ve_exchange_note_available)
        self.assertEqual(wizard.l10n_ve_exchange_mode, "entry")
        self._create_payments_reviewed(wizard)
        self.env.invalidate_all()
        self._assert_entry(invoice)
        self._assert_closed(invoice)

    def test_note_unavailable_without_product(self):
        self.company.write({"l10n_ve_exchange_use_nd_nc": False})
        self.company.l10n_ve_exchange_note_product_id = False
        wizard = self._payment_wizard(self._create_bill("2026-01-01"), "2026-08-01")
        self.assertFalse(wizard.l10n_ve_exchange_note_available)
        self.assertEqual(wizard.l10n_ve_exchange_mode, "entry")

    # --- Clientes ------------------------------------------------------------------------------

    def test_customer_loss_note_is_credit_note(self):
        invoice = self._create_invoice("2026-01-01")
        self._pay(invoice, "2026-08-01", mode="note")
        self._assert_note(invoice, "out_refund", 400.0, self.acc_exchange_loss)
        self._assert_closed(invoice)

    def test_customer_gain_note_is_debit_note(self):
        invoice = self._create_invoice("2026-08-01")
        self._pay(invoice, "2026-01-15", mode="note")
        note = self._assert_note(invoice, "out_invoice", 400.0, self.acc_exchange_gain)
        self.assertEqual(note.debit_origin_id, invoice)
        self.assertEqual(note.journal_id, self.debit_note_journal)
        self._assert_closed(invoice)

    def test_customer_loss_entry(self):
        invoice = self._create_invoice("2026-01-01")
        self._pay(invoice, "2026-08-01", mode="entry")
        self._assert_entry(invoice)
        self._assert_closed(invoice)

    def test_customer_gain_entry(self):
        invoice = self._create_invoice("2026-08-01")
        self._pay(invoice, "2026-01-15", mode="entry")
        self._assert_entry(invoice)
        self._assert_closed(invoice)

    def test_customer_note_chosen_with_setting_off(self):
        self.company.l10n_ve_exchange_use_nd_nc = False
        invoice = self._create_invoice("2026-01-01")
        self._pay(invoice, "2026-08-01", mode="note")
        self._assert_note(invoice, "out_refund", 400.0, self.acc_exchange_loss)
        self._assert_closed(invoice)

    def test_customer_current_flow_without_choice(self):
        """El flujo actual (sin pasar por el campo, solo con el ajuste) no cambia."""
        invoice = self._post(self._create_invoice("2026-01-01"))
        with Form.from_action(self.env, invoice.action_register_payment()) as pay_form:
            pay_form.journal_id = self.usd_bank_journal
            pay_form.payment_date = "2026-08-01"
        pay_form.record.action_create_payments()
        self.env.invalidate_all()
        self._assert_note(invoice, "out_refund", 400.0, self.acc_exchange_loss)
        self._assert_closed(invoice)

    # --- Proveedores ---------------------------------------------------------------------------

    def test_vendor_gain_note_is_credit_note(self):
        bill = self._create_bill("2026-01-01")
        self._pay(bill, "2026-08-01", mode="note")
        note = self._assert_note(bill, "in_refund", 400.0, self.acc_exchange_gain)
        self.assertEqual(note.reversed_entry_id, bill)
        self.assertEqual(note.journal_id, bill.journal_id)
        self.assertEqual(str(note.date), "2026-08-01", "La nota lleva la fecha del pago.")
        self._assert_closed(bill)

    def test_vendor_loss_note_is_debit_note(self):
        bill = self._create_bill("2026-08-01")
        self._pay(bill, "2026-01-15", mode="note")
        note = self._assert_note(bill, "in_invoice", 400.0, self.acc_exchange_loss)
        self.assertEqual(note.debit_origin_id, bill)
        self.assertEqual(note.journal_id, bill.journal_id)
        self._assert_closed(bill)

    def test_vendor_gain_entry(self):
        bill = self._create_bill("2026-01-01")
        self._pay(bill, "2026-08-01", mode="entry")
        self._assert_entry(bill)
        self._assert_closed(bill)

    def test_vendor_loss_entry(self):
        bill = self._create_bill("2026-08-01")
        self._pay(bill, "2026-01-15", mode="entry")
        self._assert_entry(bill)
        self._assert_closed(bill)

    def test_vendor_note_number_completed_after_posting(self):
        bill = self._create_bill("2026-01-01")
        self._pay(bill, "2026-08-01", mode="note")
        note = self._notes(bill)
        with Form(note) as note_form:
            note_form.name = "NC-PROV-0001"
        self.assertEqual(note.name, "NC-PROV-0001")
        self.assertEqual(note.state, "posted")
        self.assertFalse(note.correlative)
        self._assert_closed(bill)

    def test_vendor_note_form_correlative_readonly_and_not_required_while_pending(self):
        """El número de control visible del formulario es de solo lectura una vez publicada y no se exige
        mientras está pendiente: si se exigiera, el navegador bloquearía el botón del asistente. `Form`
        no sirve aquí porque el campo también está, oculto, en la cabecera."""
        arch = etree.fromstring(self.env["account.move"].get_view(view_type="form")["arch"])
        nodes = [node for node in arch.iter("field")
                 if node.get("name") == "correlative" and node.get("invisible") != "1"]
        self.assertEqual(len(nodes), 1)
        self.assertIn("state == 'posted'", nodes[0].get("readonly"))
        self.assertIn("not l10n_ve_exchange_correlative_pending", nodes[0].get("required"))

    def test_vendor_note_reversed_when_unreconciled(self):
        bill = self._create_bill("2026-01-01")
        self._pay(bill, "2026-08-01", mode="note")
        note = self._notes(bill)
        payment_line = (self._rp_line(bill).matched_debit_ids.debit_move_id).filtered(
            lambda l: l.move_id != note)
        payment_line.move_id.line_ids.remove_move_reconcile()
        self.env.invalidate_all()
        self.assertTrue(note.reversal_move_ids, "Al desconciliar el pago, la nota de proveedor se revierte.")
        self.assertEqual(note.reversal_move_ids.move_type, "in_invoice")
        self.assertTrue(note.reversal_move_ids.l10n_ve_exchange_diff_entry)

    # --- Pagos parciales, lote y sin diferencial -------------------------------------------------

    def test_partial_payments_at_different_rates(self):
        bill = self._create_bill("2026-01-01")
        self._pay(bill, "2026-08-01", mode="note", amount=50.0)
        self._pay(bill, "2026-08-01", mode="note", amount=50.0)
        notes = self._notes(bill)
        self.assertEqual(len(notes), 2, "Una nota por cada pago parcial.")
        self.assertAlmostEqual(sum(notes.mapped("amount_total")), 400.0, places=2)
        self._assert_closed(bill)

    def test_batch_payment_one_choice_for_all(self):
        bills = self._create_bill("2026-01-01") | self._create_bill("2026-01-01")
        self._pay(bills, "2026-08-01", mode="note", group_payment=False)
        for bill in bills:
            self._assert_note(bill, "in_refund", 400.0, self.acc_exchange_gain)
            self._assert_closed(bill)

    def test_no_exchange_difference_pays_directly(self):
        invoice = self._post(self._create_invoice("2026-08-01"))
        wizard = self._payment_wizard(invoice, "2026-08-01")
        result = wizard.with_context(l10n_ve_payment_review=True).action_create_payments()
        self.env.invalidate_all()
        self.assertFalse(isinstance(result, dict) and result.get("res_model") == wizard._name)
        self.assertFalse(wizard.l10n_ve_review_needed)
        self.assertFalse(self._notes(invoice))
        self.assertFalse(self._exchange_entries(invoice))
        self._assert_closed(invoice)

    # --- Revisión del asistente de pago (TA-88008) -----------------------------------------------

    def test_review_shows_choice_and_recalculates_when_changed(self):
        invoice = self._post(self._create_invoice("2026-01-01"))
        wizard = self._payment_wizard(invoice, "2026-08-01")
        result = wizard.with_context(l10n_ve_payment_review=True).action_create_payments()
        self.assertEqual(result["res_model"], wizard._name, "Con diferencial se reabre el asistente.")
        self.assertEqual(wizard.l10n_ve_exchange_mode_shown, "note")
        self.assertEqual(wizard.l10n_ve_exchange_document, "Debit/credit note")
        self.assertFalse(self._notes(invoice), "Nada se guarda antes de confirmar.")

        with Form(wizard) as review:
            review.l10n_ve_exchange_mode = "entry"
            review.l10n_ve_review_acknowledged = True
        result = wizard.with_context(l10n_ve_payment_review=True).action_create_payments()
        self.assertEqual(result["res_model"], wizard._name, "Otra opción: se vuelve a mostrar.")
        self.assertFalse(wizard.l10n_ve_review_changed)
        self.assertEqual(wizard.l10n_ve_exchange_mode_shown, "entry")
        self.assertEqual(wizard.l10n_ve_exchange_document, "Journal entry")
        self.assertAlmostEqual(abs(wizard.l10n_ve_exchange_native), 400.0, places=2)
        self.assertFalse(self._exchange_entries(invoice) or self._notes(invoice))

        with Form(wizard) as review:
            review.l10n_ve_review_acknowledged = True
        wizard.with_context(l10n_ve_payment_review=True).action_create_payments()
        self.env.invalidate_all()
        self._assert_entry(invoice)
        self._assert_closed(invoice)

    def test_review_cancel_saves_nothing(self):
        bill = self._post(self._create_bill("2026-01-01"))
        wizard = self._payment_wizard(bill, "2026-08-01")
        result = wizard.with_context(l10n_ve_payment_review=True).action_create_payments()
        self.assertEqual(result["res_model"], wizard._name)
        self.env.invalidate_all()
        self.assertFalse(self._notes(bill))
        self.assertFalse(self.env["account.payment"].search([("partner_id", "=", self.partner.id)]))
        self.assertEqual(bill.payment_state, "not_paid")

    # --- «Agregar» con un pago pendiente --------------------------------------------------------

    def _outstanding_payment(self, payment_type, partner_type, payment_date):
        payment = self.env["account.payment"].create({
            "payment_type": payment_type,
            "partner_type": partner_type,
            "partner_id": self.partner.id,
            "amount": 100.0,
            "currency_id": self.usd.id,
            "journal_id": self.usd_bank_journal.id,
            "date": payment_date,
        })
        payment.action_post()
        return payment.move_id.line_ids.filtered(lambda l: l.account_type in RECEIVABLE_PAYABLE)

    def _add_reviewed(self, invoice, line, mode, correlative=None):
        result = invoice.l10n_ve_assign_outstanding_reviewed(line.id)
        self.assertEqual(result["res_model"], "l10n_ve.exchange.review.wizard")
        wizard = self.env["l10n_ve.exchange.review.wizard"].browse(result["res_id"])
        with Form(wizard) as review:
            if wizard.exchange_mode != mode:
                review.exchange_mode = mode
            if correlative:
                review.exchange_note_correlative = correlative
            review.acknowledged = True
        result = wizard.action_apply()
        if isinstance(result, dict) and result.get("res_model") == wizard._name:
            wizard = wizard.browse(result["res_id"])
            self.assertEqual(wizard.exchange_mode_shown, mode)
            self.assertEqual(wizard.exchange_note_correlative or None, correlative,
                             "Al volver a mostrarse se conserva el número de control cargado.")
            with Form(wizard) as review:
                review.acknowledged = True
            wizard.action_apply()
        self.env.invalidate_all()

    def test_add_outstanding_vendor_payment_with_note(self):
        bill = self._post(self._create_bill("2026-01-01"))
        line = self._outstanding_payment("outbound", "supplier", "2026-08-01")
        self._add_reviewed(bill, line, "note")
        self._assert_note(bill, "in_refund", 400.0, self.acc_exchange_gain)
        self._assert_closed(bill)

    def test_add_outstanding_customer_payment_with_entry(self):
        invoice = self._post(self._create_invoice("2026-01-01"))
        line = self._outstanding_payment("inbound", "customer", "2026-08-01")
        self._add_reviewed(invoice, line, "entry")
        self._assert_entry(invoice)
        self._assert_closed(invoice)

    def test_add_review_cancel_saves_nothing(self):
        invoice = self._post(self._create_invoice("2026-01-01"))
        line = self._outstanding_payment("inbound", "customer", "2026-08-01")
        result = invoice.l10n_ve_assign_outstanding_reviewed(line.id)
        self.assertEqual(result["res_model"], "l10n_ve.exchange.review.wizard")
        self.env.invalidate_all()
        self.assertFalse(line.reconciled)
        self.assertFalse(self._notes(invoice))

    # --- Número de control de la nota de proveedor ------------------------------------------------

    def test_vendor_note_correlative_from_payment_review(self):
        bill = self._create_bill("2026-01-01")
        self._pay(bill, "2026-08-01", mode="note", correlative=" 00-NC-7001 ")
        note = self._assert_note(bill, "in_refund", 400.0, self.acc_exchange_gain)
        self.assertEqual(note.correlative, "00-NC-7001")
        self.assertFalse(note.l10n_ve_exchange_correlative_pending)
        self.assertEqual(bill.l10n_ve_exchange_pending_note_count, 0, "Sin aviso en la factura.")
        self._assert_closed(bill)

    def test_vendor_note_without_correlative_assigned_from_bill(self):
        bill = self._create_bill("2026-01-01")
        self._pay(bill, "2026-08-01", mode="note")
        note = self._notes(bill)
        self.assertFalse(note.correlative)
        self.assertTrue(note.l10n_ve_exchange_correlative_pending, "La nota muestra el botón.")
        self.assertEqual(bill.l10n_ve_exchange_pending_note_count, 1, "La factura muestra el aviso.")

        action = bill.action_l10n_ve_exchange_assign_correlative()
        wizard = self.env[action["res_model"]].browse(action["res_id"])
        self.assertEqual(wizard.line_ids.note_id, note)
        with Form(wizard) as wizard_form:
            with wizard_form.line_ids.edit(0) as line:
                line.correlative = "00-NC-7002"
        wizard.action_assign()
        self.env.invalidate_all()
        self.assertEqual(note.correlative, "00-NC-7002")
        self.assertEqual(note.state, "posted")
        self.assertFalse(note.l10n_ve_exchange_correlative_pending, "Asignado: sin botón en la nota.")
        self.assertEqual(bill.l10n_ve_exchange_pending_note_count, 0, "Asignado: sin aviso en la factura.")
        with self.assertRaises(UserError):
            bill.action_l10n_ve_exchange_assign_correlative()

    def test_vendor_note_correlative_assigned_from_note_button(self):
        bill = self._create_bill("2026-01-01")
        self._pay(bill, "2026-08-01", mode="note")
        note = self._notes(bill)
        action = note.action_l10n_ve_exchange_assign_correlative()
        wizard = self.env[action["res_model"]].browse(action["res_id"])
        self.assertEqual(wizard.line_ids.note_id, note)
        with Form(wizard) as wizard_form:
            with wizard_form.line_ids.edit(0) as line:
                line.correlative = "00-NC-7003"
        wizard.action_assign()
        self.env.invalidate_all()
        self.assertEqual(note.correlative, "00-NC-7003")
        self.assertFalse(note.l10n_ve_exchange_correlative_pending)

    def test_correlative_wizard_requires_a_value(self):
        bill = self._create_bill("2026-01-01")
        self._pay(bill, "2026-08-01", mode="note")
        action = bill.action_l10n_ve_exchange_assign_correlative()
        wizard = self.env[action["res_model"]].browse(action["res_id"])
        with self.assertRaises(UserError):
            wizard.action_assign()
        self.assertTrue(self._notes(bill).l10n_ve_exchange_correlative_pending)

    def test_correlative_only_offered_for_one_vendor_bill_with_note(self):
        invoice = self._post(self._create_invoice("2026-01-01"))
        self.assertFalse(self._payment_wizard(invoice, "2026-08-01").l10n_ve_exchange_correlative_allowed,
                         "En clientes el número de control lo da la compañía.")
        bills = self._create_bill("2026-01-01") | self._create_bill("2026-01-01")
        self.assertFalse(self._payment_wizard(bills, "2026-08-01", group_payment=False)
                         .l10n_ve_exchange_correlative_allowed, "Con varias facturas no se sabe a qué nota va.")

        bill = self._create_bill("2026-01-01")
        wizard = self._payment_wizard(bill, "2026-08-01")
        self.assertTrue(wizard.l10n_ve_exchange_correlative_allowed)
        wizard.with_context(l10n_ve_payment_review=True).action_create_payments()
        with Form(wizard) as review:
            review.l10n_ve_exchange_mode = "entry"
            self.assertTrue(review._get_modifier("l10n_ve_exchange_note_correlative", "invisible"),
                            "Con asiento contable no se pide.")
            review.l10n_ve_exchange_mode = "note"
            self.assertFalse(review._get_modifier("l10n_ve_exchange_note_correlative", "invisible"))
        # Cargado y luego cambiado a asiento: no se asigna a nada.
        self.assertFalse(self._notes(bill))

    def test_add_outstanding_vendor_payment_with_correlative(self):
        self.company.l10n_ve_exchange_use_nd_nc_vendor = False
        bill = self._post(self._create_bill("2026-01-01"))
        line = self._outstanding_payment("outbound", "supplier", "2026-08-01")
        self._add_reviewed(bill, line, "note", correlative="00-NC-7004")
        note = self._assert_note(bill, "in_refund", 400.0, self.acc_exchange_gain)
        self.assertEqual(note.correlative, "00-NC-7004")
        self.assertEqual(bill.l10n_ve_exchange_pending_note_count, 0)
        self._assert_closed(bill)
