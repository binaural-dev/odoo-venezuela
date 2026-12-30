from odoo import Command, fields
from odoo.exceptions import ValidationError
from odoo.tests import Form, tagged

from odoo.addons.l10n_ve_accountant.tests.common_rates import set_rate
from odoo.addons.l10n_ve_igtf.tests.common_currency import CurrencyFixtureCommon


@tagged("post_install", "-at_install", "tfhka_note_multi_currency")
class TestNoteMultiCurrency(CurrencyFixtureCommon):
    """NC y ND de una factura con tarifa en bolívares y cobro en dólares.

    Con "Mostrar cuadro de pago", ese cobro pone la factura en dos monedas y la
    nota hereda la configuración, pero no el cobro que la justifica.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        env.user.tz = "America/Caracas"
        cls.today = fields.Date.context_today(env.user)
        set_rate(env, cls.usd, cls.today, cls.company, 40.0)
        cls.company.write({"invoice_digital_tfhka": True, "multi_currency_invoice_tfhka": True})
        cls.pricelist = env["product.pricelist"].create({"name": "Bolívares", "currency_id": cls.vef.id})
        cls.invoice = env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": cls.partner.id,
            "journal_id": cls.sale_journal.id,
            "currency_id": cls.vef.id,
            "pricelist_id": cls.pricelist.id,
            "invoice_date": cls.today,
            "invoice_date_display": cls.today,
            "show_payment_box": True,
            "invoice_line_ids": [Command.create({
                "product_id": cls.product.id, "quantity": 1, "price_unit": 4000.0,
                "tax_ids": [Command.set(cls.product.taxes_id.ids)],
            })],
        })
        cls.invoice.with_context(move_action_post_alert=True).action_post()

    def _pay_in_dollars(self):
        with Form.from_action(self.env, self.invoice.action_register_payment()) as form:
            form.journal_id = self.bank["USD"]
            form.save()
            form.currency_id = self.usd
            form.save()
        form.record._create_payments()
        self.assertIn(self.invoice.payment_state, ("paid", "in_payment"))
        self.assertTrue(self.invoice.multi_currency_invoice_lock)
        self.assertTrue(self.invoice.multi_currency_invoice)
        self.assertEqual(self.invoice.line_currency_id, self.usd)

    def _reverse(self, is_modify=False):
        self.env["account.move.reversal"].with_context(
            active_model="account.move", active_ids=self.invoice.ids,
        ).create({
            "journal_id": self.sale_journal.id, "date": self.today, "reason": "Devolución",
        }).reverse_moves(is_modify=is_modify)
        return self.env["account.move"].search([("reversed_entry_id", "=", self.invoice.id)])

    def _assert_in_two_currencies(self, note):
        note.invalidate_recordset()
        # Leer el bloqueo, como hace el formulario, apagaba la multi-moneda.
        self.assertFalse(note.multi_currency_invoice_lock)
        self.assertTrue(note.multi_currency_invoice)
        self.assertTrue(note.multi_currency_available)
        self.assertEqual(note.line_currency_id, self.usd)
        self.assertIn(self.usd, note.allowed_line_currency_ids)
        self.assertEqual(self.env["tfhka.document.service"]._get_currency_context(note)["alt_currency"], self.usd)

    def test_credit_note_keeps_the_invoice_currencies(self):
        self._pay_in_dollars()
        self._assert_in_two_currencies(self._reverse())

    def test_reverse_and_modify(self):
        self._pay_in_dollars()
        self._assert_in_two_currencies(self._reverse(is_modify=True))

    def test_debit_note_keeps_the_invoice_currencies(self):
        self._pay_in_dollars()
        self.env["account.debit.note"].with_context(
            active_model="account.move", active_ids=self.invoice.ids,
        ).create({"date": self.today, "reason": "Ajuste", "copy_lines": True}).create_debit()
        note = self.env["account.move"].search([("debit_origin_id", "=", self.invoice.id)])
        self._assert_in_two_currencies(note)

    def test_note_of_a_single_currency_invoice(self):
        note = self._reverse()
        self.assertFalse(note.multi_currency_invoice)
        self.assertFalse(note.multi_currency_available)
        with self.assertRaises(ValidationError):
            note.multi_currency_invoice = True

    def test_opening_the_reversed_invoice_keeps_its_currencies(self):
        """«Revertir y crear factura» quita el cobro; abrir la factura no la cambia."""
        self._pay_in_dollars()
        note = self._reverse(is_modify=True)
        Form(self.invoice)
        self.assertTrue(self.invoice.multi_currency_invoice)
        self.assertEqual(self.invoice.line_currency_id, self.usd)
        Form(note)
        self._assert_in_two_currencies(note)

    def test_unreconciled_payment_leaves_the_invoice_in_one_currency(self):
        """Sin nota, quitar el cobro en dólares devuelve la factura a bolívares."""
        self._pay_in_dollars()
        self.invoice.line_ids.filtered(
            lambda line: line.account_id.account_type == "asset_receivable"
        ).with_context(skip_check=True).remove_move_reconcile()
        self.assertEqual(self.invoice.payment_state, "not_paid")
        Form(self.invoice)
        self.assertFalse(self.invoice.multi_currency_invoice)
        self.assertFalse(self.invoice.line_currency_id)

    def test_opening_a_digitalized_invoice_does_not_change_it(self):
        """Se envió en una moneda y se cobró después."""
        self.invoice.is_digitalized = True
        with Form.from_action(self.env, self.invoice.action_register_payment()) as form:
            form.journal_id = self.bank["USD"]
            form.currency_id = self.usd
        form.record._create_payments()
        Form(self.invoice)
        self.invoice.correlative = "00-1"
        self.assertFalse(self.invoice.multi_currency_invoice)
        self.assertFalse(self.invoice.line_currency_id)

    def test_box_checked_after_paying_takes_the_payment_currency(self):
        """La tarifa está en bolívares: la moneda de línea es la del cobro."""
        self.company.digitalization_with_payment_tfhka = True
        self.sale_journal.write({
            "digital_invoice": True,
            "sequence_id": self.env["ir.sequence"].create({"name": "FAC", "prefix": "FAC/"}).id,
        })
        self.invoice.show_payment_box = False
        with Form.from_action(self.env, self.invoice.action_register_payment()) as form:
            form.journal_id = self.bank["USD"]
            form.currency_id = self.usd
        form.record._create_payments()
        with Form(self.invoice) as invoice_form:
            invoice_form.show_payment_box = True
        self.assertTrue(self.invoice.multi_currency_invoice)
        self.assertEqual(self.invoice.line_currency_id, self.usd)
