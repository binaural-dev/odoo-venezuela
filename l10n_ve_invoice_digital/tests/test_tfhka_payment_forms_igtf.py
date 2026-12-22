from unittest.mock import patch

from odoo import Command
from odoo.tests import Form, tagged

from odoo.addons.l10n_ve_igtf.tests import test_igtf_principal_matrix as _principal
from odoo.addons.l10n_ve_igtf.tests.form_helpers import set_payment_amount
from odoo.addons.l10n_ve_invoice_digital.services.tfhka_document_service import TfhkaDocumentService
from odoo.addons.l10n_ve_invoice_digital.services.tfhka_service_base import TfhkaDataError

# Por módulo, sin importar la clase, para que el cargador no repita sus pruebas.
_Fixtures = _principal.TestIgtfPrincipalMatrix


@tagged("post_install", "-at_install", "l10n_ve_invoice_digital_payment_forms")
class TestTfhkaPaymentFormsIgtf(_Fixtures):
    """Tarea 90605 (HT-06): formasPago con pagos en divisa, IGTF y tasas
    reales (855,6625 al facturar y 860,1753 al cobrar).

    Con tasas redondas la suma cuadra al céntimo y no se ve el redondeo de
    cada forma ni el IGTF de la diferencia de cambio. Cada factura se cobra
    con el asistente, como en pantalla, y ``_prepare_totals`` valida la suma:
    si la bloquea, la prueba falla.
    """

    for _name in dir(_Fixtures):
        if _name.startswith("test_"):
            locals()[_name] = None
    del _name

    def setUp(self):
        super().setUp()
        forms = self.env["payment.method.tfhka"]
        self.transfer = forms.search([("code", "=", "02")], limit=1)
        self.foreign = forms.search([("code", "=", "09")], limit=1)
        self.assertTrue(self.transfer and self.foreign, "las formas 02 y 09 vienen en los datos del módulo")
        for key, journal in self.journals.items():
            journal.payment_method_code = self.transfer if key == "VEF" else self.foreign
        self.service = self.env["tfhka.document.service"]

    # ------------------------------------------------------------- helpers

    def _sale(self, currency, date):
        invoice = self._invoice("ven", currency, date=date)
        invoice.show_payment_box = True
        return invoice

    def _collect(self, invoices, journal_key, currency, date=None, amount=None, principal=None,
                 write_off=False, indexed=None):
        """Cobra con el asistente. ``amount`` es lo que entra al banco y
        ``principal`` el monto sin IGTF; ``write_off`` marca la factura como
        pagada y lleva la diferencia a otra cuenta."""
        with Form.from_action(self.env, invoices.action_register_payment()) as form:
            form.journal_id = self.journals[journal_key]
            form.save()
            form.currency_id = currency
            form.save()
            form.payment_date = date or self.d_pay2
            form.save()
            if len(invoices) > 1:
                form.group_payment = True
                form.save()
            if indexed is not None:
                form.indexed_default = indexed
                form.save()
            if principal is not None:
                form.amount_without_difference = principal
                form.save()
            if amount is not None:
                set_payment_amount(form, amount)
                form.save()
            if write_off:
                form.payment_difference_handling = "reconcile"
                form.writeoff_account_id = self.account_writeoff
                form.save()
        return form.record._create_payments()

    def _assert_forms(self, invoice, expected):
        """``expected``: [(forma, monto)]. Que no lance error ya dice que la
        suma cuadra con lo pagado más el IGTF."""
        invoice.invalidate_recordset()
        totals, _foreign = self.service._prepare_totals(invoice)
        self.assertEqual(
            [(form["forma"], float(form["monto"])) for form in totals.get("formasPago", [])], expected,
        )
        return totals

    # --------------------------------------------------------------- tests

    def test_vef_invoice_paid_in_usd_with_igtf(self):
        """El principal y el IGTF se redondean por separado en dólares: a 860
        Bs. por dólar, dos medios centavos son más de 4 Bs."""
        invoice = self._sale(self.currency_vef, self.d_pay2)
        self._collect(invoice, "USD-IGTF", self.currency_usd)
        self._assert_forms(invoice, [("09", 138.91)])

        other_day = self._sale(self.currency_vef, self.d_invoice)
        self._collect(other_day, "USD-IGTF", self.currency_usd)
        self._assert_forms(other_day, [("09", 138.91)])

        self.company.indexaxion_payment_mode = "to_agreed"
        not_indexed = self._sale(self.currency_vef, self.d_invoice)
        self._collect(not_indexed, "USD-IGTF", self.currency_usd, indexed=False)
        self._assert_forms(not_indexed, [("09", 139.64)])

    def test_usd_invoice_paid_at_another_rate_with_igtf(self):
        """El IGTF del pago va a la tasa del pago y el del documento a la de
        la factura: difieren en el 3 % de la diferencia de cambio."""
        full = self._sale(self.currency_usd, self.d_invoice)
        self._collect(full, "USD-IGTF", self.currency_usd)
        self._assert_forms(full, [("09", 1030.0)])

        partial = self._sale(self.currency_usd, self.d_invoice)
        self._collect(partial, "USD-IGTF", self.currency_usd, principal=400.0)
        self._assert_forms(partial, [("09", 412.0)])

        mixed = self._sale(self.currency_usd, self.d_invoice)
        self._collect(mixed, "VEF", self.currency_vef, date=self.d_invoice, amount=400000.0)
        self._collect(mixed, "USD-IGTF", self.currency_usd)
        self._assert_forms(mixed, [("02", 400000.0), ("09", 548.51)])

    def test_one_usd_payment_for_two_invoices_at_another_rate(self):
        first = self._sale(self.currency_usd, self.d_invoice)
        second = self._sale(self.currency_usd, self.d_invoice)
        payment = self._collect(first | second, "USD-IGTF", self.currency_usd)
        self.assertAlmostEqual(payment.amount, 2060.0, places=2)
        self._assert_forms(first, [("09", 1030.0)])
        self._assert_forms(second, [("09", 1030.0)])

    def test_difference_written_off_is_not_reported(self):
        """La diferencia marcada como pagada no la entregó el cliente: la
        forma informa lo que entró al banco."""
        vef = self._sale(self.currency_vef, self.d_pay2)
        payment = self._collect(vef, "VEF", self.currency_vef, amount=115000.0, write_off=True)
        self.assertEqual(vef.payment_state, "paid")
        self._assert_forms(vef, [("02", payment.amount)])
        self.assertAlmostEqual(payment.amount, 115000.0, places=2)

        for date in (self.d_pay2, self.d_invoice):
            usd = self._sale(self.currency_usd, date)
            payment = self._collect(usd, "USD-IGTF", self.currency_usd, principal=950.0, write_off=True)
            self.assertEqual(usd.payment_state, "paid")
            self.assertAlmostEqual(payment.amount, 978.5, places=2)
            self._assert_forms(usd, [("09", 978.5)])

    def test_early_payment_discount_is_not_reported(self):
        self.company.account_journal_early_pay_discount_loss_account_id = self.account_writeoff
        term = self.env["account.payment.term"].create({
            "name": "2 % a 10 días",
            "early_discount": True,
            "discount_percentage": 2,
            "discount_days": 10,
            "early_pay_discount_computation": "included",
            "line_ids": [Command.create({"value": "percent", "value_amount": 100, "nb_days": 30})],
        })
        invoice = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_vef.id,
            "invoice_date": self.d_pay2,
            "invoice_date_display": self.d_pay2,
            "invoice_payment_term_id": term.id,
            "invoice_line_ids": [Command.create({
                "product_id": self.product.id,
                "quantity": 1,
                "price_unit": 200.0,
                "account_id": self.account_income.id,
                "tax_ids": [Command.set(self.test_tax.ids)],
            })],
        })
        invoice.with_context(move_action_post_alert=True).action_post()
        invoice.show_payment_box = True
        payment = self._collect(invoice, "VEF", self.currency_vef)
        self.assertAlmostEqual(payment.amount, 196.0, places=2)
        self.assertEqual(invoice.payment_state, "paid")
        self._assert_forms(invoice, [("02", 196.0)])

    def test_overpayment_with_igtf_reports_debt_and_igtf(self):
        """De 1.100 cobrados, 1.030 son la deuda y su IGTF; el resto queda
        como anticipo o en otra cuenta."""
        for write_off in (False, True):
            invoice = self._sale(self.currency_usd, self.d_pay2)
            payment = self._collect(invoice, "USD-IGTF", self.currency_usd, principal=1100.0, write_off=write_off)
            self.assertAlmostEqual(payment.amount, 1100.0, places=2)
            totals = self._assert_forms(invoice, [("09", 1030.0)])
            self.assertEqual(totals["totalAPagar"], str(round(1030.0 * 860.1753, 2)))

    def test_advance_with_igtf_reports_its_igtf(self):
        """El IGTF del anticipo está en el asiento del cruce, no en el widget:
        el documento lo cobraba y la forma de pago no lo traía."""
        full = self._sale(self.currency_usd, self.d_pay2)
        self._apply_advance(full, self._advance("ven", "USD-IGTF", self.currency_usd, self.d_pay2, 1030.0))
        self._assert_forms(full, [("09", 1030.0)])

        partial = self._sale(self.currency_usd, self.d_pay2)
        self._apply_advance(partial, self._advance("ven", "USD-IGTF", self.currency_usd, self.d_pay2, 412.0))
        self._assert_forms(partial, [("09", 412.0)])

        other_day = self._sale(self.currency_usd, self.d_pay2)
        self._apply_advance(other_day, self._advance("ven", "USD-IGTF", self.currency_usd, self.d_invoice, 1030.0))
        self._assert_forms(other_day, [("09", 1030.0)])

        # Factura en Bs.: el cruce se informa en bolívares.
        vef = self._sale(self.currency_vef, self.d_pay2)
        self._apply_advance(vef, self._advance("ven", "USD-IGTF", self.currency_usd, self.d_pay2, 500.0))
        self._assert_forms(vef, [("09", 119483.71)])

    def test_missing_payment_still_blocks_with_exchange_difference(self):
        """El margen por la diferencia de cambio no tapa un pago que falta."""
        invoice = self._sale(self.currency_usd, self.d_invoice)
        self._collect(invoice, "VEF", self.currency_vef, amount=50000.0)
        self._collect(invoice, "USD-IGTF", self.currency_usd)
        invoice.invalidate_recordset()
        all_forms = self.service._prepare_payments(invoice)
        self.assertEqual(len(all_forms), 2)
        for reported in (all_forms[:1], all_forms[1:]):
            with patch.object(TfhkaDocumentService, "_prepare_payments", return_value=reported):
                with self.assertRaises(TfhkaDataError):
                    self.service._prepare_totals(invoice)

    def test_payment_with_wrong_rate_still_blocks(self):
        invoice = self._sale(self.currency_usd, self.d_invoice)
        self._collect(invoice, "USD-IGTF", self.currency_usd)
        invoice.invalidate_recordset()
        forms = self.service._prepare_payments(invoice)
        forms[0]["tipoCambio"] = "900.0000"
        with patch.object(TfhkaDocumentService, "_prepare_payments", return_value=forms):
            with self.assertRaises(TfhkaDataError):
                self.service._prepare_totals(invoice)
