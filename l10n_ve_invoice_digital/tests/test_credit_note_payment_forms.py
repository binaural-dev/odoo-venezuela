from odoo import Command
from odoo.tests import Form, tagged

from odoo.addons.l10n_ve_accountant.tests.common_rates import set_rate
from odoo.addons.l10n_ve_igtf.tests.form_helpers import disable_inherited_tests

from .test_credit_note_igtf import TestCreditNoteIgtf

RATE = 950.047


@disable_inherited_tests
@tagged("post_install", "-at_install", "tfhka_credit_note_payment_forms")
class TestCreditNotePaymentForms(TestCreditNoteIgtf):
    """Ticket 17362: factura en bolívares de 110.200 cobrada en dólares, con
    IGTF, y en bolívares, y su nota total. Todo por los formularios."""

    def setUp(self):
        super().setUp()
        set_rate(self.env, self.usd, self.today, self.company, RATE)
        self.bank["VEF"].payment_method_code = self.bank["USD"].payment_method_code.copy({"code": "21"})

    def _invoice(self, show_payment_box):
        return self._new_invoice(
            currency_id=self.vef.id,
            pricelist_id=self.pricelist.copy({"currency_id": self.vef.id}).id,
            invoice_date=self.today,
            invoice_date_display=self.today,
            show_payment_box=show_payment_box,
            invoice_line_ids=[Command.create({
                "product_id": self.product.id, "quantity": 1, "price_unit": 95000.0,
                "tax_ids": [Command.set(self.product.taxes_id.ids)],
            })],
        )

    def _register(self, invoice, currency, amount=None):
        """Cobro con ``amount`` o, sin él, con el que propone el asistente."""
        with Form.from_action(self.env, invoice.action_register_payment()) as form:
            form.journal_id = self.bank[currency.name]
            form.currency_id = currency
            form.payment_date = self.today
            if amount:
                form.amount = amount
            amount = form.amount
        form.record._create_payments()
        return amount

    def _pay_both(self, invoice):
        self._register(invoice, self.vef, amount=3310.06)
        self.assertAlmostEqual(self._register(invoice, self.usd), 115.89)
        self.assertEqual(invoice.payment_state, "paid")

    def _reverse(self, invoice, is_modify):
        with Form(self.env["account.move.reversal"].with_context(
            active_model="account.move", active_ids=invoice.ids,
        )) as form:
            form.journal_id = invoice.journal_id
            form.reason = "Devolución"
        if is_modify:
            form.record.modify_moves()
        else:
            form.record.refund_moves()
        note = self.env["account.move"].search([("reversed_entry_id", "=", invoice.id)])
        # El usuario abre los dos documentos antes de enviar la nota.
        Form(invoice)
        Form(note)
        if note.state == "draft":
            note.with_context(move_action_post_alert=True).action_post()
        Form(invoice)
        Form(note)
        return note

    def _assert_full_case(self, box_first, is_modify):
        invoice = self._invoice(show_payment_box=box_first)
        self._pay_both(invoice)
        with Form(invoice) as form:
            if not box_first:
                form.show_payment_box = True
        sent = self._send(invoice)

        totals = sent["totales"]
        self.assertEqual(totals["totalIGTF"], "3206.7")
        self.assertEqual(totals["totalAPagar"], "113406.7")
        forms = {payment["moneda"]: payment for payment in totals["formasPago"]}
        self.assertEqual(len(totals["formasPago"]), 2)
        self.assertEqual((forms["USD"]["forma"], forms["USD"]["monto"]), ("20", "115.89"))
        self.assertEqual(forms["USD"]["tipoCambio"], "950.0470")
        self.assertEqual((forms["VES"]["forma"], forms["VES"]["monto"]), ("21", "3310.06"))
        # Cuadran dentro de medio céntimo de dólar.
        self.assertAlmostEqual(
            115.89 * RATE + 3310.06, float(totals["totalAPagar"]), delta=RATE * 0.005,
        )
        self.assertEqual(sent["totalesOtraMoneda"]["totalAPagar"], "119.38")

        header = self._send(self._reverse(invoice, is_modify))
        self.assertEqual(header["totales"], totals)
        self.assertEqual(header["totalesOtraMoneda"], sent["totalesOtraMoneda"])
        self.assertEqual(header["identificacionDocumento"]["montoFacturaAfectada"], "119.38")

    def test_box_checked_before_paying(self):
        self._assert_full_case(box_first=True, is_modify=False)

    def test_box_checked_before_paying_reverse_and_modify(self):
        self._assert_full_case(box_first=True, is_modify=True)

    def test_box_checked_after_paying(self):
        self._assert_full_case(box_first=False, is_modify=False)

    def test_box_checked_after_paying_reverse_and_modify(self):
        self._assert_full_case(box_first=False, is_modify=True)

    def test_without_payment_box(self):
        for is_modify in (False, True):
            invoice = self._invoice(show_payment_box=False)
            self._pay_both(invoice)
            sent = self._send(invoice)
            self.assertNotIn("formasPago", sent["totales"])
            self.assertNotIn("totalesOtraMoneda", sent)
            self.assertEqual(sent["totales"]["totalIGTF"], "3206.7")

            header = self._send(self._reverse(invoice, is_modify))
            self.assertEqual(header["totales"], sent["totales"])
            self.assertEqual(header["identificacionDocumento"]["montoFacturaAfectada"], "113406.7")

    def test_affected_amount_of_partial_and_debit_notes(self):
        """Informan el total que se envió con la factura, aunque luego cambie."""
        invoice = self._invoice(show_payment_box=False)
        sent = self._send(invoice)["totales"]
        self.assertEqual(sent["totalAPagar"], "110200.0")
        self._pay_both(invoice)

        partial = self._new_invoice(
            move_type="out_refund", reversed_entry_id=invoice.id, currency_id=self.vef.id,
            pricelist_id=invoice.pricelist_id.id, invoice_date=self.today,
            invoice_date_display=self.today, show_payment_box=False,
        )
        self.env["account.debit.note"].with_context(
            active_model="account.move", active_ids=invoice.ids,
        ).create({"date": self.today, "reason": "Ajuste", "copy_lines": True}).create_debit()
        debit = self.env["account.move"].search([("debit_origin_id", "=", invoice.id)])
        debit.invoice_date_due = self.today
        debit.with_context(move_action_post_alert=True).action_post()
        for note in (partial, debit):
            header = self._send(note)
            self.assertEqual(header["identificacionDocumento"]["montoFacturaAfectada"], "110200.0")
