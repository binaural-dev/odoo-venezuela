from datetime import timedelta
from unittest.mock import patch

from odoo import Command
from odoo.tests import tagged

from odoo.addons.l10n_ve_accountant.tests.test_indexed_payments import TestIndexedPayments

from odoo.addons.l10n_ve_invoice_digital.services.tfhka_service_base import TfhkaDataError

RATE = 40.0


@tagged("post_install", "-at_install", "l10n_ve_invoice_digital_payment_forms")
class TestTfhkaPaymentForms(TestIndexedPayments):
    """Tarea 90605 (HT-06): formasPago con pagos reales, registrados con el
    asistente de pago en una compañía en bolívares, como en el staging TFHKA.

    La reproducción de la tarea: factura de 116 Bs pagada con Efectivo Bs. 40,
    Banesco 40 y BNC 36. El método de pago de Efectivo Bs. no tiene cuenta, así
    que su pago no genera asiento y no aparecía en formasPago.
    """

    def setUp(self):
        super().setUp()
        self.invoice_date = self.payment_date
        self._set_rate(self.currency_usd, self.payment_date, RATE)
        self.company.igtf_percentage = 3.0
        # El impuesto de la base es del 0 %: TFHKA lo conoce como exento.
        self.test_tax_group.name = "Exento"
        igtf_customer = self.env["account.account"].create({
            "name": "IGTF Clientes",
            "code": "236000",
            "account_type": "liability_current",
            "company_ids": [(6, 0, [self.company.id])],
        })
        self.company.customer_account_igtf_id = igtf_customer
        self.partner.default_advance_customer_account_id = igtf_customer

        forms = self.env["payment.method.tfhka"]
        self.cash = self._journal("Efectivo Bs.", "EFBS", "cash", forms.search([("code", "=", "08")], limit=1))
        self.banesco = self._journal("Banco Banesco", "BANE", "bank", forms.search([("code", "=", "02")], limit=1))
        self.bnc = self._journal("Banco BNC", "BNC", "bank", forms.search([("code", "=", "05")], limit=1))
        self.usd_igtf = self._journal(
            "Banco USD", "BUSD", "bank", forms.search([("code", "=", "02")], limit=1),
            currency=self.currency_usd, is_igtf=True,
        )
        self.service = self.env["tfhka.document.service"]

    # ------------------------------------------------------------- helpers

    def _journal(self, name, code, journal_type, payment_form, currency=None, is_igtf=False):
        self.assertTrue(payment_form, "las formas de pago 02, 05 y 08 vienen en los datos del módulo")
        manual_in = self.env.ref("account.account_payment_method_manual_in")
        journal = self.env["account.journal"].sudo().create({
            "name": name,
            "type": journal_type,
            "code": code,
            "currency_id": currency.id if currency else False,
            "is_igtf": is_igtf,
            "company_id": self.company.id,
            "default_account_id": self.account_bank.id,
            "inbound_payment_method_line_ids": [Command.create({
                "name": f"Manual {code}",
                "payment_method_id": manual_in.id,
                "payment_account_id": self.account_bank.id,
            })],
        })
        journal.payment_method_code = payment_form
        return journal

    def _remove_cash_payment_account(self):
        """Como la línea de método id 5 del staging: sin cuenta de pago."""
        self.cash.inbound_payment_method_line_ids.payment_account_id = False

    def _invoice(self, amount=116.0):
        invoice = self._create_vef_invoice(amount=amount)
        invoice.show_payment_box = True
        return invoice

    def _pay(self, invoices, journal, amount=None, currency=None, without_entry=False):
        """Registra el pago con el asistente y devuelve los pagos creados.

        ``without_entry``: sin la contabilidad de Enterprise (como en esta base
        de pruebas) Odoo le pone siempre una cuenta de respaldo al pago; con
        ella (como en el staging) un método sin cuenta deja el pago sin
        asiento. Se simula esa condición con el mismo indicador que mira Odoo.
        """
        currency = currency or self.currency_vef
        last_id = self.env["account.payment"].search([], order="id desc", limit=1).id or 0
        # Con el contexto de la acción, como desde la pantalla: l10n_ve_igtf
        # toma las facturas de ahí (un active_id a mano dejaría solo una).
        wizard = self.env["account.payment.register"].with_context(
            **invoices.action_register_payment()["context"]
        ).create({
            "journal_id": journal.id,
            "currency_id": currency.id,
            "payment_date": self.payment_date,
        })
        wizard.is_igtf = bool(journal.is_igtf)
        if len(invoices) > 1:
            wizard.group_payment = True
        if amount is not None:
            wizard.amount = amount
        if without_entry:
            with patch.object(
                type(self.env["account.move"]), "_get_invoice_in_payment_state", return_value="in_payment"
            ):
                wizard.action_create_payments()
        else:
            wizard.action_create_payments()
        return self.env["account.payment"].search([("id", ">", last_id)])

    def _payment_forms(self, invoice):
        """Lo que _prepare_totals adjunta como formasPago, con la suma ya
        validada contra lo pagado."""
        invoice.invalidate_recordset()
        totals, _foreign = self.service._prepare_totals(invoice)
        return totals.get("formasPago", [])

    def _total(self, forms):
        return round(sum(float(form["monto"]) * float(form.get("tipoCambio") or 1.0) for form in forms), 2)

    # --------------------------------------------------------------- tests

    def test_reproduction_cash_payment_without_entry_blocks(self):
        """Paso 3 de la reproducción: el envío se bloquea nombrando el pago y
        su diario, antes de llamar a TFHKA."""
        self._remove_cash_payment_account()
        invoice = self._invoice()
        cash_payment = self._pay(invoice, self.cash, 40.0, without_entry=True)
        self._pay(invoice, self.banesco, 40.0)
        self._pay(invoice, self.bnc, 36.0)
        self.assertFalse(cash_payment.move_id, "Sin cuenta de pago, Odoo 20 no le crea asiento.")
        self.assertIn(cash_payment, invoice.matched_payment_ids)

        with self.assertRaises(TfhkaDataError) as error:
            self.service._prepare_totals(invoice)
        message = str(error.exception)
        self.assertIn(cash_payment.name, message)
        self.assertIn("Efectivo Bs.", message)

    def test_acceptance_three_forms_add_up_to_total(self):
        """Criterio de aceptación: con la cuenta configurada, la factura sale
        con las tres formas y la suma coincide con el total."""
        invoice = self._invoice()
        self._pay(invoice, self.cash, 40.0)
        self._pay(invoice, self.banesco, 40.0)
        self._pay(invoice, self.bnc, 36.0)

        forms = self._payment_forms(invoice)
        self.assertEqual(
            sorted((form["forma"], float(form["monto"])) for form in forms),
            [("02", 40.0), ("05", 36.0), ("08", 40.0)],
        )
        self.assertEqual(self._total(forms), invoice.amount_total)

    def test_payment_covering_two_invoices_reports_its_share(self):
        """Una transferencia para dos facturas: cada una informa lo que se le
        aplicó, no el pago completo, y la suma cuadra."""
        first = self._invoice(116.0)
        second = self._invoice(84.0)
        payment = self._pay(first | second, self.banesco)
        self.assertEqual(len(payment), 1)
        self.assertAlmostEqual(payment.amount, 200.0, places=2)

        self.assertEqual([float(form["monto"]) for form in self._payment_forms(first)], [116.0])
        self.assertEqual([float(form["monto"]) for form in self._payment_forms(second)], [84.0])

    def test_overpayment_reports_amount_applied_to_invoice(self):
        invoice = self._invoice()
        payment = self._pay(invoice, self.banesco, 150.0)
        self.assertAlmostEqual(payment.amount, 150.0, places=2)
        self.assertEqual([float(form["monto"]) for form in self._payment_forms(invoice)], [116.0])

    def test_usd_payment_with_igtf_at_another_rate(self):
        """Pago en USD con IGTF, a una tasa distinta de la de la factura: se
        informa el pago completo (lo aplicado más el IGTF) y la suma cuadra
        con lo pagado más el IGTF."""
        self.invoice_date = self.payment_date - timedelta(days=7)
        self._set_rate(self.currency_usd, self.invoice_date, RATE)
        self._set_rate(self.currency_usd, self.payment_date, 45.0)
        invoice = self._invoice(4000.0)
        payment = self._pay(invoice, self.usd_igtf, currency=self.currency_usd)
        self.assertGreater(payment.igtf_amount, 0.0)

        forms = self._payment_forms(invoice)
        self.assertEqual(len(forms), 1)
        self.assertAlmostEqual(float(forms[0]["monto"]), payment.amount, places=2)
        self.assertIn("tipoCambio", forms[0])

    def test_usd_igtf_payment_for_two_invoices_splits_igtf(self):
        """El IGTF de un pago para dos facturas se reparte en proporción a lo
        aplicado a cada una; entre las dos suman el pago completo."""
        first = self._invoice(4000.0)
        second = self._invoice(2000.0)
        payment = self._pay(first | second, self.usd_igtf, currency=self.currency_usd)
        self.assertGreater(payment.igtf_amount, 0.0)

        first_forms = self._payment_forms(first)
        second_forms = self._payment_forms(second)
        self.assertAlmostEqual(
            float(first_forms[0]["monto"]) + float(second_forms[0]["monto"]), payment.amount, places=2,
        )
        self.assertAlmostEqual(float(first_forms[0]["monto"]), 2 * float(second_forms[0]["monto"]), places=1)

    def test_payment_without_entry_settled_by_bank_reconciliation_is_not_blocked(self):
        """Odoo pasa a «reconciled» el pago sin asiento cuando una conciliación
        de la factura cubre su monto exacto: ese dinero ya viaja en formasPago
        por el asiento conciliado."""
        self._remove_cash_payment_account()
        invoice = self._invoice()
        cash_payment = self._pay(invoice, self.cash, 116.0, without_entry=True)
        self.assertEqual(cash_payment.state, "paid")

        receivable = invoice.line_ids.filtered(lambda line: line.account_type == "asset_receivable")
        entry = self.env["account.move"].create({
            "move_type": "entry",
            "journal_id": self.banesco.id,
            "line_ids": [
                Command.create({
                    "account_id": receivable.account_id.id,
                    "partner_id": invoice.partner_id.id,
                    "credit": 116.0,
                }),
                Command.create({"account_id": self.account_bank.id, "debit": 116.0}),
            ],
        })
        entry.action_post()
        (entry.line_ids + receivable).filtered(lambda line: line.account_type == "asset_receivable").reconcile()
        self.assertEqual(cash_payment.state, "reconciled")
        self.assertFalse(cash_payment.move_id)

        forms = self._payment_forms(invoice)
        self.assertEqual([(form["forma"], float(form["monto"])) for form in forms], [("02", 116.0)])

    def test_payment_without_entry_validated_without_reconciliation_blocks(self):
        """«Validar» deja el pago sin asiento en «reconciled» sin conciliar
        nada: su dinero no está en formasPago."""
        self._remove_cash_payment_account()
        invoice = self._invoice()
        cash_payment = self._pay(invoice, self.cash, 116.0, without_entry=True)
        cash_payment.action_validate()
        self.assertEqual(cash_payment.state, "reconciled")

        with self.assertRaises(TfhkaDataError) as error:
            self.service._prepare_totals(invoice)
        self.assertIn(cash_payment.name, str(error.exception))
