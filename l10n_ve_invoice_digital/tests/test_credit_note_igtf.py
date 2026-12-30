from datetime import timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.tests import Form, tagged

from odoo.addons.l10n_ve_accountant.tests.common_rates import set_rate
from odoo.addons.l10n_ve_igtf.tests.common_currency import CurrencyFixtureCommon
from odoo.addons.l10n_ve_igtf.tests.form_helpers import set_payment_amount

from . import test_tfhka_transient_errors as transient

INVOICE_RATE = 40.0
TODAY_RATE = 50.0


class RecordingTfhka(transient.FakeTfhka):
    """Imprenta simulada que además guarda el encabezado de cada documento."""

    def __init__(self):
        super().__init__()
        self.headers = []

    def __call__(self, url, json=None, **kwargs):
        if url.endswith("/Emision"):
            self.headers.append(json["documentoElectronico"]["encabezado"])
        return super().__call__(url, json=json, **kwargs)


@tagged("post_install", "-at_install", "tfhka_credit_note_igtf")
class TestCreditNoteIgtf(CurrencyFixtureCommon):
    """Ticket 17362: la NC total devuelve el IGTF y las formas de pago de la factura.

    Compañía en bolívares. La factura es de hace tres días, a 40; hoy la tasa es 50.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        env.user.tz = "America/Caracas"
        cls.today = fields.Date.context_today(env.user)
        cls.invoice_date = cls.today - timedelta(days=3)
        set_rate(env, cls.usd, cls.invoice_date, cls.company, INVOICE_RATE)
        set_rate(env, cls.usd, cls.today, cls.company, TODAY_RATE)
        cls.usd.code_tfhka = "USD"

        igtf_account = env["account.account"].create({
            "name": "IGTF Clientes", "code": "236TFH", "account_type": "liability_current",
            "company_ids": [Command.set(cls.company.ids)],
        })
        cls.company.write({
            "invoice_digital_tfhka": True,
            "digitalization_with_payment_tfhka": True,
            "group_sales_invoicing_series": False,
            "url_tfhka": "https://api.tfhka.com",
            "token_auth_tfhka": "token_fake",
            "igtf_percentage": 3.0,
            "taxpayer_type": "special",
            "customer_account_igtf_id": igtf_account.id,
            "supplier_account_igtf_id": igtf_account.id,
        })
        cls.partner.write({
            "vat": "J12345678", "prefix_vat": "J", "is_company": True, "country_id": env.ref("base.ve").id,
            "phone": "04141234567", "email": "cliente@example.com", "street": "Calle de prueba",
            "taxpayer_type": "special",
            # Sin cuenta de anticipos el cobro no lleva IGTF.
            "default_advance_customer_account_id": igtf_account.id,
            "default_advance_supplier_account_id": igtf_account.id,
        })
        cls.pricelist = env["product.pricelist"].create({"name": "Dólares", "currency_id": cls.usd.id})
        cls.product.taxes_id = env["account.tax"].create({
            "name": "IVA 16% prueba", "amount": 16, "amount_type": "percent", "type_tax_use": "sale",
            "company_id": cls.company.id, "country_id": cls.company.country_id.id,
            "tax_group_id": env["account.tax.group"].create({
                "name": "IVA 16%", "country_id": cls.company.country_id.id,
            }).id,
        })
        sequence = env["ir.sequence"].create
        # Números separados: la imprenta simulada no distingue el tipo de documento.
        cls.sale_journal.write({
            "digital_invoice": True,
            "sequence_id": sequence({"name": "FAC", "prefix": "FAC/", "padding": 6}).id,
            "refund_sequence_id": sequence({"name": "NC", "prefix": "NC/", "padding": 6, "number_next": 501}).id,
        })
        cls.bank["USD"].write({
            "is_igtf": True,
            "payment_method_code": env["payment.method.tfhka"].create({
                "code": "20", "description": "Divisas de prueba",
            }).id,
        })

    def setUp(self):
        super().setUp()
        # El envío escribe tfhka.api.log en un cursor aparte.
        self.registry_enter_test_mode()
        self.tfhka = RecordingTfhka()

    def _new_invoice(self, **values):
        invoice = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.usd.id,
            "pricelist_id": self.pricelist.id,
            "invoice_date": self.invoice_date,
            "invoice_date_display": self.invoice_date,
            "invoice_date_due": self.today,
            "show_payment_box": True,
            "invoice_line_ids": [Command.create({
                "product_id": self.product.id, "quantity": 2, "price_unit": 50.0,
                "tax_ids": [Command.set(self.product.taxes_id.ids)],
            })],
            **values,
        })
        invoice.with_context(move_action_post_alert=True).action_post()
        return invoice

    def _pay(self, invoice, currency=None, amount=None, date=None):
        """Cobro, por defecto completo, en divisas y a la fecha de la factura."""
        currency = currency or self.usd
        with Form.from_action(self.env, invoice.action_register_payment()) as form:
            form.journal_id = self.bank[currency.name]
            form.save()
            form.currency_id = currency
            form.save()
            form.payment_date = date or self.invoice_date
            form.save()
            if amount:
                set_payment_amount(form, amount)
                form.save()
        form.record._create_payments()
        if not amount:
            self.assertIn(invoice.payment_state, ("paid", "in_payment"))
        self.assertGreater(invoice.bi_igtf, 0.0)

    def _credit_note(self, invoice, is_modify=False, quantity=None):
        wizard = self.env["account.move.reversal"].with_context(
            active_model="account.move", active_ids=invoice.ids,
        ).create({"journal_id": invoice.journal_id.id, "date": self.today, "reason": "Devolución"})
        wizard.reverse_moves(is_modify=is_modify)
        credit = self.env["account.move"].search([("reversed_entry_id", "=", invoice.id)])
        if quantity:
            credit.invoice_line_ids.quantity = quantity
        if credit.state == "draft":
            credit.with_context(move_action_post_alert=True).action_post()
        return credit

    def _send(self, move):
        """Lo envía y devuelve el encabezado que recibió la imprenta."""
        move._tfhka_enqueue_digitalization()
        with patch(transient.POST, self.tfhka):
            move._tfhka_process_digitalization()
        self.assertEqual(move.tfhka_digitalization_state, "success", move.tfhka_digitalization_error)
        return self.tfhka.headers[-1]

    def test_full_credit_note_matches_the_invoice(self):
        invoice = self._new_invoice()
        self._pay(invoice)
        sent = self._send(invoice)["totales"]
        self.assertEqual(sent["totalIGTF"], "139.2")  # 3 % de 116 USD, a 40
        self.assertEqual(sent["totalAPagar"], "4779.2")
        self.assertEqual(len(sent["formasPago"]), 1)

        credit = self._credit_note(invoice)
        self.assertEqual(self._send(credit)["totales"], sent)

    def test_full_multi_currency_credit_note_matches_the_invoice(self):
        self.company.multi_currency_invoice_tfhka = True
        invoice = self._new_invoice(multi_currency_invoice=True, line_currency_id=self.usd.id)
        self._pay(invoice)
        sent = self._send(invoice)
        self.assertEqual(sent["totalesOtraMoneda"]["totalIGTF"], "3.48")
        self.assertEqual(sent["totalesOtraMoneda"]["totalAPagar"], "119.48")
        self.assertEqual(sent["totalesOtraMoneda"]["tipoCambio"], "40.0000")

        header = self._send(self._credit_note(invoice))
        self.assertEqual(header["totales"], sent["totales"])
        self.assertEqual(header["totalesOtraMoneda"], sent["totalesOtraMoneda"])

    def test_invoice_paid_after_being_sent(self):
        """La factura se envió sin cobrar: no informó IGTF, y la nota tampoco."""
        invoice = self._new_invoice()
        sent = self._send(invoice)["totales"]
        self._pay(invoice)
        self.assertEqual(sent["totalIGTF"], "0.0")
        self.assertNotIn("formasPago", sent)

        self.assertEqual(self._send(self._credit_note(invoice))["totales"], sent)

    def test_reverse_and_modify_keeps_the_sent_igtf(self):
        """«Revertir y crear factura» rompe la conciliación con el pago."""
        invoice = self._new_invoice()
        self._pay(invoice)
        sent = self._send(invoice)["totales"]

        credit = self._credit_note(invoice, is_modify=True)
        self.assertEqual(invoice.bi_igtf, 0.0)
        self.assertEqual(self._send(credit)["totales"], sent)

    def test_without_api_log_uses_the_invoice_in_odoo(self):
        """El historial se purga a los tres meses, y una factura puede no haberse enviado."""
        invoice = self._new_invoice()
        self._pay(invoice)
        sent = self._send(invoice)["totales"]
        self.env["tfhka.api.log"].search([("res_id", "=", invoice.id)]).unlink()

        self.assertEqual(self._send(self._credit_note(invoice))["totales"], sent)

    def test_without_api_log_skips_what_is_not_a_payment(self):
        """Una retención conciliada no es una forma de pago ni bloquea la nota."""
        invoice = self._new_invoice()
        retention = self.env["account.move"].create({
            "move_type": "entry",
            "journal_id": self.company.currency_exchange_journal_id.id,
            "date": self.today,
            "line_ids": [
                Command.create({
                    "account_id": self.company.expense_currency_exchange_account_id.id, "debit": 480.0,
                }),
                Command.create({
                    "account_id": self.acc_receivable.id, "partner_id": self.partner.id, "credit": 480.0,
                }),
            ],
        })
        retention.action_post()
        (invoice | retention).line_ids.filtered(lambda line: line.account_id == self.acc_receivable).reconcile()
        self.assertTrue(self.env["tfhka.document.service"]._prepare_payments(invoice))

        self.assertNotIn("formasPago", self._send(self._credit_note(invoice))["totales"])

    def test_without_api_log_a_payment_without_code_is_not_hidden(self):
        """Un cobro cuyo diario no tiene código no se omite: la nota queda en
        error de datos, igual que quedaría la factura."""
        invoice = self._new_invoice()
        self._pay(invoice, amount=51.5)
        self._pay(invoice, currency=self.vef)
        self.assertFalse(self.bank["VEF"].payment_method_code)

        credit = self._credit_note(invoice)
        credit._tfhka_enqueue_digitalization()
        with patch(transient.POST, self.tfhka):
            credit._tfhka_process_digitalization()
        self.assertEqual(credit.tfhka_digitalization_state, "data_error")
        self.assertFalse(self.tfhka.headers)

    def test_without_api_log_skips_a_retention_payment(self):
        """La retención que registra la localización es un pago (``is_retention``)."""
        invoice = self._new_invoice()
        self._pay(invoice, amount=51.5)
        self._pay(invoice, currency=self.vef)
        retention = self.env["account.payment"].search([("journal_id", "=", self.bank["VEF"].id)], limit=1)
        # Solo la marca: el comprobante de retención no interviene aquí.
        self.env.cr.execute("UPDATE account_payment SET is_retention = true WHERE id = %s", [retention.id])
        retention.invalidate_recordset(["is_retention"])

        totals = self._send(self._credit_note(invoice))["totales"]
        self.assertEqual([payment["forma"] for payment in totals["formasPago"]], ["20"])

    def test_invoice_sent_again_after_a_rejection(self):
        """Cuenta el envío que aceptó la imprenta, no el que rechazó."""
        invoice = self._new_invoice()
        self.tfhka.emision = [transient._response(200, {"codigo": "203", "mensaje": "Rechazada"})]
        invoice._tfhka_enqueue_digitalization()
        with patch(transient.POST, self.tfhka):
            invoice._tfhka_process_digitalization()
        self._pay(invoice)
        sent = self._send(invoice)["totales"]
        self.assertEqual(sent["totalIGTF"], "139.2")

        self.assertEqual(self._send(self._credit_note(invoice))["totales"], sent)

    def test_invoice_whose_answer_was_lost(self):
        """La imprenta la emitió pero la respuesta no llegó: queda registrada
        al consultarla, sin ningún envío con éxito en el historial."""
        invoice = self._new_invoice()
        self.tfhka.emision = [transient.HTML_502]
        self.tfhka.accepts_before_failing = True
        invoice._tfhka_enqueue_digitalization()
        with patch(transient.POST, self.tfhka):
            invoice._tfhka_process_digitalization()
            self.assertFalse(invoice.is_digitalized)
            invoice._tfhka_process_digitalization()
        self.assertTrue(invoice.is_digitalized)
        self.assertEqual(len(self.tfhka.sent), 1)
        sent = self.tfhka.headers[-1]["totales"]
        self.assertEqual(sent["totalIGTF"], "0.0")
        # El cobro posterior no estaba en lo que se envió.
        self._pay(invoice)

        self.assertEqual(self._send(self._credit_note(invoice))["totales"], sent)

    def test_unsent_invoice_without_payment_box(self):
        invoice = self._new_invoice(show_payment_box=False)
        self._pay(invoice)

        totals = self._send(self._credit_note(invoice))["totales"]
        self.assertEqual(totals["totalIGTF"], "139.2")
        self.assertNotIn("formasPago", totals)

    def test_rejected_invoice_does_not_count_as_sent(self):
        invoice = self._new_invoice()
        self.tfhka.emision = [transient._response(200, {"codigo": "203", "mensaje": "Rechazada"})]
        invoice._tfhka_enqueue_digitalization()
        with patch(transient.POST, self.tfhka):
            invoice._tfhka_process_digitalization()
        self.assertFalse(invoice.is_digitalized)
        self.assertEqual(self.tfhka.headers[-1]["totales"]["totalIGTF"], "0.0")
        self._pay(invoice)

        totals = self._send(self._credit_note(invoice))["totales"]
        self.assertEqual(totals["totalIGTF"], "139.2")
        self.assertEqual(len(totals["formasPago"]), 1)

    def test_several_payments(self):
        self.bank["VEF"].payment_method_code = self.bank["USD"].payment_method_code.copy({"code": "21"})
        invoice = self._new_invoice()
        self._pay(invoice, amount=51.5)
        self._pay(invoice, currency=self.vef)
        sent = self._send(invoice)["totales"]
        self.assertEqual(sent["totalIGTF"], "60.0")  # 3 % de los 50 USD cobrados en divisas, a 40
        self.assertEqual({payment["forma"] for payment in sent["formasPago"]}, {"20", "21"})

        self.assertEqual(self._send(self._credit_note(invoice))["totales"], sent)

    def test_bolivar_invoice_paid_in_foreign_currency(self):
        invoice = self._new_invoice(
            currency_id=self.vef.id,
            pricelist_id=self.pricelist.copy({"currency_id": self.vef.id}).id,
            show_payment_box=False,
            invoice_line_ids=[Command.create({
                "product_id": self.product.id, "quantity": 1, "price_unit": 4000.0,
                "tax_ids": [Command.set(self.product.taxes_id.ids)],
            })],
        )
        self._pay(invoice)
        sent = self._send(invoice)["totales"]
        self.assertEqual(sent["totalIGTF"], "139.2")

        self.assertEqual(self._send(self._credit_note(invoice))["totales"], sent)

    def test_foreign_totals_do_not_depend_on_the_credit_note_rate(self):
        """Con la tasa de la nota editada a mano, el IGTF en divisa sigue siendo el de la factura."""
        self.company.multi_currency_invoice_tfhka = True
        invoice = self._new_invoice(multi_currency_invoice=True, line_currency_id=self.usd.id)
        self._pay(invoice)
        sent = self._send(invoice)["totalesOtraMoneda"]

        credit = self._credit_note(invoice)
        credit.foreign_rate = TODAY_RATE
        totals = self._send(credit)["totalesOtraMoneda"]
        self.assertEqual(totals["totalIGTF"], "3.48")
        self.assertEqual(totals["totalAPagar"], sent["totalAPagar"])

    def test_same_amount_in_another_currency_is_not_a_full_refund(self):
        invoice = self._new_invoice()
        self._pay(invoice)
        self._send(invoice)
        credit = self._new_invoice(
            move_type="out_refund",
            reversed_entry_id=invoice.id,
            currency_id=self.vef.id,
            pricelist_id=self.pricelist.copy({"currency_id": self.vef.id}).id,
            show_payment_box=False,
        )
        self.assertEqual(credit.amount_total, invoice.amount_total)

        totals = self._send(credit)["totales"]
        self.assertEqual(totals["totalIGTF"], "0.0")
        self.assertNotIn("formasPago", totals)

    def test_partial_credit_note_has_no_igtf(self):
        invoice = self._new_invoice()
        self._pay(invoice)
        self._send(invoice)

        totals = self._send(self._credit_note(invoice, quantity=1))["totales"]
        self.assertEqual(totals["totalIGTF"], "0.0")
        self.assertEqual(totals["totalAPagar"], "2320.0")
        self.assertNotIn("formasPago", totals)
