from odoo.tests import tagged, Form
from datetime import timedelta, date
from odoo.exceptions import UserError
from odoo import Command, fields
from odoo.addons.l10n_ve_invoice_digital.services.tfhka_service_base import TfhkaSequenceMismatchError
from unittest.mock import patch, MagicMock
import logging
from types import SimpleNamespace
from odoo.addons.l10n_ve_invoice.tests.common import ForeignRateTransactionCase

<<<<<<< HEAD
from .common import seed_daily_rates
=======
from .common import make_compute_rate_tolerant, seed_today_vef_rate
from .test_tfhka_transient_errors import HTML_502, POST, FakeTfhka
>>>>>>> 860bc5742 (Merge pull request #1861 from binaural-dev/19.0_fix-ti_17231_tfhka_cola_502)

_logger = logging.getLogger(__name__)

RETENTION_FORM_VIEWS = {
    "iva": "l10n_ve_payment_extension.view_retention_iva_form_l10n_ve_payment_extension",
    "islr": "l10n_ve_payment_extension.view_retention_islr_form_l10n_ve_payment_extension",
    "municipal": "l10n_ve_payment_extension.view_retention_municipal_form_l10n_ve_payment_extension",
}

@tagged("post_install", "-at_install", "l10n_ve_invoice_digital", "retention_digital") 
class TestAccumulatedRate(ForeignRateTransactionCase):
    def setUp(self):
        super().setUp()
        self.currency_vef = self.env.ref("base.VEF")
        self.currency_usd = self.env.ref("base.USD")
        self.company = self.env.ref("base.main_company")
        self.env.user.tz = "America/Caracas"

        self.purchase_journal = self.env['account.journal'].search([
            ('company_id', '=', self.company.id),
            ('type', '=', 'purchase')
        ], limit=1)

        if not self.purchase_journal:
            self.purchase_journal = self.env['account.journal'].create({
                'name': 'Purchase Journal',
                'code': 'PURCH',
                'type': 'purchase',
                'company_id': self.company.id,
            })

        self.expense_account = self.env['account.account'].search([
            ('company_ids', 'in', self.company.id),
            ('account_type', '=', 'expense'),
            ('active', '=', True)
        ], limit=1)

        if not self.expense_account:
            self.expense_account = self.env['account.account'].create({
                'name': 'Test Expense Account',
                'code': '600000',
                'account_type': 'expense',
                'company_ids': [(6, 0, [self.company.id])],
                'reconcile': False,
            })

        # Cuenta de pasivo (para partner)
        self.payable_account = self.env['account.account'].search([
            ('company_ids', 'in', self.company.id),
            ('account_type', '=', 'liability_payable'),
            ('active', '=', True)
        ], limit=1)

        if not self.payable_account:
            self.payable_account = self.env['account.account'].create({
                'name': 'Test Payable Account',
                'code': '200000',
                'account_type': 'liability_payable',
                'company_ids': [(6, 0, [self.company.id])],
                'reconcile': True,
            })

        # Diarios de retenciones (l10n_ve_payment_extension los exige en la compañía)
        retention_account = self.env['account.account'].create({
            'name': 'Retenciones por pagar',
            'code': '210099',
            'account_type': 'liability_current',
            'company_ids': [(6, 0, [self.company.id])],
            'reconcile': True,
        })
        retention_journal = self.env['account.journal'].with_context(
            chart_template_load=True
        ).create({
            'name': 'Retenciones',
            'code': 'RETN',
            'type': 'bank',
            'company_id': self.company.id,
            'default_account_id': retention_account.id,
        })
        for line in (
            retention_journal.inbound_payment_method_line_ids
            | retention_journal.outbound_payment_method_line_ids
        ).filtered(lambda l: not l.payment_account_id):
            line.payment_account_id = retention_account
        self.company.write({
            'iva_supplier_retention_journal_id': retention_journal.id,
            'iva_customer_retention_journal_id': retention_journal.id,
            'islr_supplier_retention_journal_id': retention_journal.id,
            'islr_customer_retention_journal_id': retention_journal.id,
            'municipal_supplier_retention_journal_id': retention_journal.id,
            'municipal_customer_retention_journal_id': retention_journal.id,
        })

        self.type_person = self.env['type.person'].create({
            'name': 'No Juridica',
        })
        
        # En una base sin datos de demo el VEF viene inactivo y sin ninguna tasa
        # cargada. Sin esto el foreign_rate de la factura queda en 0 (lo calcula
        # _compute_rate contra res.currency.rate, no lo toma del valor que se le
        # pase a la linea) y las lineas de retencion violan el constraint
        # _constraint_amounts_in_zero de l10n_ve_payment_extension.
        self.currency_vef.active = True
        self.env["res.currency.rate"].create({
            "name": date(2020, 1, 1),
            "currency_id": self.currency_vef.id,
            "company_rate": 2.0,
            "company_id": self.company.id,
        })
        # account_move.create() de l10n_ve_accountant exige ademas una tasa
        # fechada *hoy* (ver seed_today_vef_rate): la de arriba es para que
        # las lineas de retencion no violen _constraint_amounts_in_zero, esta
        # es para que la creacion de la factura/retencion en si no reviente.
        seed_daily_rates(self.env, self.company)


        iva_sequence = self.env["ir.sequence"].create({
            "name": "Secuencia de iva para proveedores",
            "code": "payment.retention.iva",
            "prefix": "",
            "padding": 8,
            "number_next_actual": 1,
        })

        bank_account = self.env["account.account"].search([("account_type", "=", "liquidity")], limit=1)
        transitory_account = self.env["account.account"].search([("account_type", "=", "other")], limit=1)
        profit_account = self.env["account.account"].search([("account_type", "=", "income")], limit=1)
        loss_account = self.env["account.account"].search([("account_type", "=", "expense")], limit=1)

        # O19: l10n_ve_accountant exige cuenta en cada linea de metodo de pago
        # de un diario bancario; Odoo las autocrea sin payment_account_id.
        # Se usa el escape de bootstrap que la propia restriccion contempla.
        self.iva_journal = self.env["account.journal"].with_context(install_mode=True).create({
            "name": "Retenciones IVA",
            "code": "RETIVA",
            "type": "bank",
            "sequence_id": iva_sequence.id,
            "company_id": self.env.company.id,
            "bank_account_id": bank_account.id,
            "default_account_id": transitory_account.id,
            "profit_account_id": profit_account.id,
            "loss_account_id": loss_account.id,
        })

        self.payment_method_inbound = self.env['account.payment.method'].create({
                'name': 'Manual',
                'code': 12,
                'payment_type': 'inbound'
        })

        self.payment_method_outbound = self.env['account.payment.method'].create({
            'name': 'Manual',
            'code': 12,
            'payment_type': 'outbound'
            })

        self.islr_supplier_retention_journal = self.env["account.journal"].with_context(install_mode=True).create({
            "name": "Retenciones ISLR PROVEEDOR",
            "code": "RTISLR",
            "type": "bank",
            "sequence_id": iva_sequence.id,
            "company_id": self.env.company.id,
            "bank_account_id": bank_account.id,
            "default_account_id": transitory_account.id,
            "profit_account_id": profit_account.id,
            "loss_account_id": loss_account.id,
            "inbound_payment_method_line_ids": [Command.create({
                'payment_method_id':self.payment_method_inbound.id, 
                'name': 'Manual'
            })],
            "outbound_payment_method_line_ids": [Command.create({
                'payment_method_id': self.payment_method_outbound.id, 
                'name': 'Manual'
            })],
        })

        self.company.write({
            "currency_id": self.currency_usd.id,
            "foreign_currency_id": self.currency_vef.id,
            "iva_supplier_retention_journal_id": self.iva_journal.id,
            "islr_supplier_retention_journal_id": self.islr_supplier_retention_journal.id,
            "url_tfhka": "https://api.tfhka.com",
            "token_auth_tfhka": "token_fake",
            "invoice_digital_tfhka": True,
        })

        self.tax_group_iva16 = self.env["account.tax.group"].create({"name": "IVA 16%"})

        self.tax_iva16 = self.env["account.tax"].create({
            "name": "IVA 16%",
            "amount": 16,
            "amount_type": "percent",
            "type_tax_use": "purchase",
            "tax_group_id": self.tax_group_iva16.id,
        })

        self.product = self.env["product.product"].create({
            "name": "Producto Prueba",
            "type": "service",
            "list_price": 100,
            "barcode": "123456789",
            "purchase_ok": True,
            "supplier_taxes_id": [(6, 0, [self.tax_iva16.id])],
        })

        self.payment_concept = self.env["payment.concept"].create({
            "name": "Test Payment Concept",
            "status": True,
        })

        self.line_payment_concept = self.env["payment.concept.line"].create({
            'type_person_id': self.env.ref('l10n_ve_payment_extension.type_person_l10n_ve_payment_extension').id,
            'payment_concept_id': self.payment_concept.id,
            'code': 52,
            'percentage_tax_base': 100,
            'tariff_id': self.env.ref('l10n_ve_payment_extension.fees_retention_data_percentage_one_l10n_ve_payment_extension').id,
            'pay_from': 0.13,
        })

        # _check_islr_concept_amounts (l10n_ve_payment_extension) requires the
        # invoice's own product to advertise the same payment_concept as the
        # retention line built from it (account_retention.py:684-690) --
        # without this, every ISLR retention built from self.product fails
        # action_post() with "the payment concept does not match any product
        # on that invoice", regardless of anything else in the fixture.
        self.product.payment_concept = self.payment_concept.id

        self.payment_concept.write({"line_payment_concept_ids": [(6, 0, [self.line_payment_concept.id])]})

        self.partner_a = self.env["res.partner"].create({
            "name": "Test Partner A",
            "customer_rank": 1,
            'vat': 'J12345678',
            'prefix_vat': 'J',
            "country_id": self.env.ref('base.ve').id,
            'phone': '04141234567',
            'email': 'cliente@prueba.com',
            'street': 'Calle Falsa 123',
            "type_person_id": self.env.ref('l10n_ve_payment_extension.type_person_l10n_ve_payment_extension').id,
            "withholding_type_id": self.env["account.withholding.type"]
            .search([("name", "=", "75%")], limit=1)
            .id,
        })

        sequence = self.env["ir.sequence"].create({
            "name": "Secuencia Factura",
            "code": "account.move",
            "prefix": "INV/",
            "padding": 8,
            "number_next_actual": 1,
        })
        refund_sequence = self.env["ir.sequence"].create({
            "name": "nota de credito",
            "code": "",
            "prefix": "NC/",
            "padding": 8,
            "number_next_actual": 1,
        })

        self.journal = self.env["account.journal"].create({
            "name": "Diario de Ventas",
            "code": "VEN",
            "type": "purchase",
            "sequence_id": sequence.id,
            "refund_sequence_id": refund_sequence.id,
            "company_id": self.env.company.id,
        })

    def _create_invoice(self):
        invoice = self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": self.partner_a.id,
            "journal_id": self.journal.id,
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [
                (
                    0,
                    0,
                    {
                        "product_id": self.product.id,
                        "quantity": 2,
                        "price_unit": 100,
                        "tax_ids": [(6, 0, [self.tax_iva16.id])],
                        "price_subtotal": 200,
                        "price_total": 232,
                        "foreign_rate": 2.0,
                        "foreign_inverse_rate": 2.0,
                        "foreign_price": 200,
                        "foreign_subtotal": 400,
                        "foreign_price_total": 464,
                    },
                ),
            ],
        })

        return invoice

    def _create_retention(self, type_retention, invoice):
        # context_today, not the UTC today(): _check_dates_not_in_future
        # compares date_accounting against fields.Date.context_today too
        # (self.env.user.tz is "America/Caracas", UTC-4, per setUp), and a
        # UTC today can already be tomorrow while Caracas' calendar day
        # hasn't rolled over yet -- same pitfall l10n_ve_payment_extension's
        # own account_retention.py documents and avoids elsewhere.
        today = fields.Date.context_today(self)

        # The form of the retention type, as the menu opens it: without it Form takes
        # the default view of account.retention, which does not save the IVA aliquot.
        view = RETENTION_FORM_VIEWS[type_retention]
        with Form(self.env["account.retention"].with_context(default_type="in_invoice", default_type_retention=type_retention), view=view) as retention_form:
            retention_form.partner_id = self.partner_a
            retention_form.date_accounting = today

        retention = retention_form.save()

        # An IVA retention already loads a line per invoice with taxes when the
        # partner is set (onchange_partner_id), as on screen: adding the invoice
        # again would duplicate it at the same aliquot, which cannot be posted.
        if invoice in retention.retention_line_ids.move_id:
            return retention

        with Form(retention, view=view) as retention_form_edit:
            with retention_form_edit.retention_line_ids.new() as line:
                line.move_id = invoice
                if type_retention == "islr":
                    line.payment_concept_id = self.payment_concept

        retention = retention_form_edit.save()

        return retention

    def test_retention_already_issued_is_registered_without_sending(self):
        invoice = self._create_invoice()
        invoice.action_post()
        retention = self._create_retention("iva", invoice)
        retention.action_post()
        retention.write({"is_digitalized": False, "tfhka_transaction_id": "abc", "tfhka_sent_number": "7"})
        self.company.write({"invoice_digital_tfhka": True})
        client = type(self.env["tfhka.api.client"])
        state = {"numeroControl": "00-00000007", "transaccionId": "abc"}

        with patch.object(client, "query_numbering"), \
                patch.object(client, "get_document_state", return_value=state), \
                patch.object(client, "emit") as emit:
            self.env["tfhka.retention.service"].send_retention(retention)

        emit.assert_not_called()
        self.assertTrue(retention.is_digitalized)
        self.assertEqual(retention.control_number_tfhka, "00-00000007")
        self.assertEqual(retention.document_number_tfhka, "7")
        self.assertFalse(retention.tfhka_sent_number)

    def _queued_retention(self):
        invoice = self._create_invoice()
        invoice.action_post()
        retention = self._create_retention("iva", invoice)
        retention.with_context(l10n_ve_invoice_digital_auto_retention=True).action_post()
        self.assertEqual(retention.tfhka_digitalization_state, "queued")
        fake = FakeTfhka()
        fake.last = int(retention.number) - 1
        return retention, fake

    def _tick(self):
        self.env["account.retention"]._tfhka_cron_process_queue()

    def test_lost_answer_of_a_retention_is_not_sent_twice(self):
        retention, fake = self._queued_retention()
        number = int(retention.number)
        fake.emision = [HTML_502]
        fake.accepts_before_failing = True
        with patch(POST, fake):
            self._tick()
            self.assertEqual(retention.tfhka_digitalization_state, "queued", retention.tfhka_digitalization_error)
            with self.assertRaises(UserError):
                retention.action_cancel()
            self._tick()
        self.assertEqual(retention.tfhka_digitalization_state, "success", retention.tfhka_digitalization_error)
        self.assertEqual(retention.control_number_tfhka, "00-%s" % number)
        self.assertEqual(fake.sent, [number])

    def test_number_assigned_by_tfhka_is_registered(self):
        """Si TFHKA asigna su propio número, es el que hay que guardar: con él
        se anula después la retención."""
        retention, fake = self._queued_retention()
        fake.assigned = int(retention.number) + 5
        with patch(POST, fake):
            self._tick()
        self.assertEqual(retention.tfhka_digitalization_state, "success", retention.tfhka_digitalization_error)
        self.assertEqual(fake.sent, [int(retention.number)])
        self.assertEqual(retention.document_number_tfhka, str(fake.assigned))
        self.assertTrue([body for body in retention.message_ids.mapped("body") if str(fake.assigned) in body])

    def _retention_waiting_a_retry(self):
        """Un 502 antes de enviar: vuelve a la cola sin número enviado."""
        retention, fake = self._queued_retention()

        def down(url, **kwargs):
            return HTML_502

        with patch(POST, down):
            self._tick()
        self.assertEqual(retention.tfhka_digitalization_state, "queued")
        self.assertFalse(retention.tfhka_sent_number)
        return retention, fake

    def test_cancelled_retention_leaves_the_queue(self):
        retention, fake = self._retention_waiting_a_retry()
        retention.action_cancel()
        self.assertEqual(retention.tfhka_digitalization_state, "none")
        # Aunque algo la dejara en cola, el cron no la toma.
        retention.tfhka_digitalization_state = "queued"
        with patch(POST, fake):
            self._tick()
        self.assertEqual(fake.sent, [])

    def test_cancelled_retention_is_not_queued_again(self):
        """«Review Sequence Mismatch» la dejaba en cola para siempre."""
        retention, _fake = self._retention_waiting_a_retry()
        retention.action_cancel()
        retention.tfhka_digitalization_state = "data_error"
        self.env["account.retention.alert.wizard"].create({"move_id": retention.id}).action_confirm()
        self.assertEqual(retention.tfhka_digitalization_state, "data_error")

    def test_recalculated_retention_is_sent_once_it_is_emitted_again(self):
        """Recalcular la pasa a borrador y la vuelve a emitir: en borrador no
        se envía, y después no se pierde de la cola."""
        retention, fake = self._retention_waiting_a_retry()
        retention.with_context(bypass_retention_lock=True).action_draft()
        with patch(POST, fake):
            self._tick()
            self.assertEqual(fake.sent, [])
            retention.with_context(bypass_retention_lock=True).action_post()
            fake.last = int(retention.number) - 1
            self._tick()
        self.assertEqual(retention.tfhka_digitalization_state, "success", retention.tfhka_digitalization_error)
        self.assertEqual(fake.sent, [int(retention.number)])

    def test_retention_being_sent_cannot_be_cancelled(self):
        retention, _fake = self._queued_retention()
        retention.tfhka_digitalization_state = "processing"
        with self.assertRaises(UserError):
            retention.action_cancel()

    # def _create_subsidiary(self, name="Sucursal prueba"):
    #     analytic_plan = self.env['account.analytic.plan'].create({
    #         'name': 'Plan para pruebas',
    #     })

    #     return self.env['account.analytic.account'].create({
    #         'name': name,
    #         'is_subsidiary': True,
    #         'company_id': self.env.company.id,
    #         'plan_id': analytic_plan.id,
    #         'code': "002",
    #     })

    def mock_api(company, endpoint_key, payload, *args, **kwargs):

        if endpoint_key == "emision":
            return {"codigo": "200", "resultado": {"numeroControl": "00-00000001"}}
        elif endpoint_key == "ultimo_documento":
            return {"codigo": "200", "numeroDocumento": 1}
        elif endpoint_key == "consulta_numeraciones":
            return {"numeraciones": 
                [
                    {"serie": "NO APLICA", "hasta": "100000", "correlativo": "01"},
                    {"serie": "A", "hasta": "110000","correlativo": "100052"},
                ],
                "codigo": "200",
                "mensaje": "Consulta realizada exitosamente",
            }
    
    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    def test_01_create_retention_iva_success(self, mock_call):
        account_move = self._create_invoice()
        account_move.action_post()
        retention_iva = self._create_retention("iva", account_move) 
        retention_iva.action_post()
        _logger.info(f"Estado de la retencion: {retention_iva.state}")

        retention_iva.with_context(account_retention_alert=True).generate_document_digital()
        self.assertEqual(retention_iva.is_digitalized, True)

    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    def test_02_create_retention_islr_success(self, mock_call):

        account_move = self._create_invoice()
        account_move.action_post()
        retention_islr = self._create_retention("islr", account_move)
        retention_islr.action_post()

        retention_islr.with_context(account_retention_alert=True).generate_document_digital()
        self.assertEqual(retention_islr.is_digitalized, True)

    # DetallesRetencion debe usar los nombres de campo de la spec TFHKA (Tabla 24):
    # "retenido" (monto retenido, obligatorio) y "porcentaje" (alicuota), no
    # "retenidoIVA"/"porcentajeIVA" para esos valores. "retenidoIVA" sigue
    # existiendo pero para el monto de retención especial
    # (related_percentage_tax_base). No usa API.
    def test_retention_details_field_names(self):
        account_move = self._create_invoice()
        account_move.action_post()
        retention_iva = self._create_retention("iva", account_move)
        retention_iva.action_post()

        details = self.env['tfhka.retention.service']._prepare_detail_lines(retention_iva, "05")
        self.assertTrue(details, "get_retention_details debe devolver al menos una línea")
        detail = details[0]
        self.assertIn("retenido", detail)
        self.assertIn("porcentaje", detail)
        self.assertIn("retenidoIVA", detail)
        self.assertNotIn("porcentajeIVA", detail)

    # Anulacion de retencion via wizard (endpoint /Anular)
    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    def test_annul_retention_wizard(self, mock_call):
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()
        retention.with_context(account_retention_alert=True).generate_document_digital()
        self.assertTrue(retention.is_digitalized)

        wizard = self.env['tfhka.annul.wizard'].create({
            'retention_id': retention.id,
            'reason': 'Error de emision',
        })
        wizard.action_confirm()
        self.assertTrue(retention.annulled_tfhka)

    # API de TFHKA para consultar numeraciones
    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request')
    def test_03_query_numbering_success(self, mock_call):

        mock_call.return_value = {
            "numeraciones": [
                {
                    "titulo": "NUMERACIÓN DE 1 A 100000",
                    "serie": "NO APLICA",
                    "tipoDocumento": "TODOS",
                    "prefijo": "00",
                    "desde": "1",
                    "hasta": "100000",
                    "correlativo": "645",
                    "estado": "True"
                }
            ],
            "codigo": "200",
            "mensaje": "Consulta realizada exitosamente"
        }

        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()

        series = ""
        response = self.env['tfhka.api.client'].query_numbering(retention.company_id, series)
        _logger.info("Response from query_numbering: %s", response)

        # Verificamos que la respuesta fue la esperada
        self.assertEqual(response, None)

    # API de TFHKA para obtener el último número de documento
    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request')
    def test_04_get_last_document_number_success(self, mock_call):
        mock_call.return_value = {
            "numeroDocumento": 126,
            "codigo": "200",
            "mensaje": "Consulta realizada exitosamente"
        }

        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()

        document_type = "02"
        response = self.env['tfhka.api.client'].get_last_document_number(retention.company_id, document_type)
        _logger.info("Response from get_last_document_number: %s", response)

        # Verificamos que la respuesta fue la esperada
        self.assertEqual(response, 126)

    # API de TFHKA para generar documento digital (factura, nota de crédito, nota de débito)
    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request')
    def test_05_generate_document_data_success(self, mock_call):
        mock_call.return_value = {
            "resultado": {
                "imprentaDigital": "THE FACTORY HKA VENEZUELA, C.A.",
                "autorizado": "Imprenta Digital Autorizada mediante Providencia SENIAT/INTI/XXXXXXX de fecha 09/09/2022",
                "serie": "",
                "tipoDocumento": "01",
                "numeroDocumento": "329",
                "numeroControl": "00-00000646",
                "fechaAsignacion": "03/02/2023",
                "horaAsignacion": "01:26:30 PM",
                "fechaAsignacionNumeroControl": "10/06/2025",
                "horaAsignacionNumeroControl": "02:49:11 PM",
                "rangoAsignado": "Nros. de Control desde el 00-00000001 hasta 00-00100000",
                "urlConsulta": "https://democonsulta.thefactoryhka.com.ve/?doc=4veMdK7d7zPkGconw/7fyG8qQxFGrk9KhWAr1hCY8D7lq3an6kwmqgXyxFca+9EI"
            },
            "codigo": "200",
            "mensaje": "Documento procesado correctamente"
        }

        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()

        document_type = "02"
        document_number = "12345678"
        validation_sequence = True
        response = self.env['tfhka.retention.service'].generate_document_data(retention, document_number, document_type, validation_sequence)
        _logger.info("Response from generate_document_data: %s", response)

        # Verificamos que la respuesta fue la esperada
        self.assertEqual(response, None)

    # Validacion de secuencia entre la API y Odoo
    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    def test_06_generate_document_digital_sequence_error(self, mock_call):
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()

        res = retention.with_context(account_retention_alert=True).generate_document_digital()

        _logger.info(res)

        self.assertIsNone(res) 
        # self.assertEqual(retention.is_digitalized, True)

        _logger.info("Test passed: Sequence validation error raised as expected.")

    # API de TFHKA para consultar numeraciones con número de serie agotado
    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request')
    def test_07_query_numbering_numbering_sold_out_error(self, mock_call):

        mock_call.return_value = {
            "numeraciones": [
                {
                    "titulo": "NUMERACIÓN DE 1 A 100000",
                    "serie": "NO APLICA",
                    "tipoDocumento": "TODOS",
                    "prefijo": "00",
                    "desde": "1",
                    "hasta": "100000",
                    "correlativo": "100000",
                    "estado": "True"
                }
            ],
            "codigo": "200",
            "mensaje": "Consulta realizada exitosamente"
        }

        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()

        series = ""
        with self.assertRaises(UserError) as e:
            self.env['tfhka.api.client'].query_numbering(retention.company_id, series)
            _logger.error(e.exception)
        
        _logger.info("Test passed: Numbering sold out error raised as expected.")

    # Llamada a la API de TFHKA URL vacía
    def test_08_call_tfhka_api_URL_error(self):
        self.company.write({"url_tfhka": "",})

        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()

        endpoint_key = "emision"
        payload={
            "serie": "",
            "tipoDocumento": "",
            "prefix": ""
        }
        with self.assertRaises(UserError) as e:
            self.env['tfhka.api.client']._request(retention.company_id, endpoint_key, payload)
            _logger.error(e.exception)

        _logger.info("Test passed: URL for TFHKA is empty, UserError raised as expected.")

    # Llamada a la API de TFHKA Token vacío
    def test_09_call_tfhka_api_token_error(self):
        self.company.write({"token_auth_tfhka": ""})

        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()

        endpoint_key = "emision"
        payload={
            "serie": "",
            "tipoDocumento": "",
            "prefix": ""
        }
        with self.assertRaises(UserError) as e:
            self.env['tfhka.api.client']._request(retention.company_id, endpoint_key, payload)
            _logger.error(e.exception)

        _logger.info("Test passed: Token for TFHKA is empty, UserError raised as expected.")

    # Llamada a la API de TFHKA con error 400
    @patch('requests.post')
    def test_10_call_tfhka_api_status_code_400_error(self, mock_call):
        mock_response = MagicMock()
        mock_response.status_code = 400
        mock_call.return_value = mock_response

        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()

        endpoint_key = "emision"
        payload={
            "serie": "",
            "tipoDocumento": "",
            "prefix": ""
        }
        with self.assertRaises(UserError) as e:
            self.env['tfhka.api.client']._request(retention.company_id, endpoint_key, payload)
            _logger.error(e.exception)

        _logger.info("Test passed: code 400 error, UserError raised as expected.")

    # Llamada a la API de TFHKA con error 200 pero con mensaje de error
    @patch('requests.post')
    def test_11_call_tfhka_api_status_code_200_error(self, mock_call):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "codigo": "400",
            "mensaje": "Error en la petición"
        }
        mock_call.return_value = mock_response

        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()

        endpoint_key = "emision"
        payload={
            "serie": "",
            "tipoDocumento": "",
            "prefix": ""
        }
        with self.assertRaises(UserError) as e:
            self.env['tfhka.api.client']._request(retention.company_id, endpoint_key, payload)
            _logger.error(e.exception)

        _logger.info("Test passed: code 200 error, UserError raised as expected.")

    def test_12_generate_document_digital_already_digitized(self):
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()
        retention.is_digitalized = True
        with self.assertRaises(UserError):
            retention.generate_document_digital()

    def test_13_get_total_retention_base_vef(self):
        vef_company = self.env["res.company"].create({
            "name": "Compañía VEF Test",
            "currency_id": self.env.ref("base.VEF").id,
        })
        vef_company.currency_id = self.env.ref("base.VEF")
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()
        retention.base_currency_is_vef = True
        total = self.env['tfhka.retention.service']._prepare_totals(retention, "05")
        self.assertIn("totalBaseImponible", total)

    def test_14_get_retention_details_islr(self):
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("islr", account_move)
        retention.action_post()
        details = self.env['tfhka.retention.service']._prepare_detail_lines(retention, "06")
        self.assertTrue(len(details) > 0)
        self.assertIn("CodigoConcepto", details[0])

    def test_15_call_tfhka_api_undefined_endpoint(self):
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()
        with self.assertRaises(UserError):
            self.env['tfhka.api.client']._request(retention.company_id, "no_existe", {})

    @patch('requests.post')
    def test_16_call_tfhka_api_401_refresh(self, mock_post):
        self.company.write({
            "username_tfhka": "u",
            "password_tfhka": "p",
            "url_tfhka": "https://api.tfhka.com",
            "token_auth_tfhka": "old",
            "invoice_digital_tfhka": True,
        })
        def side_effect(url, *args, **kwargs):
            resp = MagicMock()
            if "/Autenticacion" in url:
                resp.status_code = 200
                resp.json.return_value = {
                    "codigo": 200,
                    "mensaje": "OK",
                    "token": "refreshed_token",
                    "expiracion": "2025-12-31T23:59:59",
                }
            else:
                if not hasattr(side_effect, 'emision_calls'):
                    side_effect.emision_calls = 0
                side_effect.emision_calls += 1
                if side_effect.emision_calls == 1:
                    resp.status_code = 401
                    resp.text = "Unauthorized"
                else:
                    resp.status_code = 200
                    resp.json.return_value = {"codigo": "200", "mensaje": "OK", "resultado": {"numeroControl": "00-00000001"}}
            return resp
        mock_post.side_effect = side_effect
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()
        result = self.env['tfhka.api.client']._request(retention.company_id, "emision", {})
        self.assertEqual(result["codigo"], "200")

    def test_17_get_subject_retention_missing_vat(self):
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()
        retention.partner_id.vat = False
        with self.assertRaises(UserError):
            self.env['tfhka.retention.service']._get_fiscal_party(retention)

    def test_18_get_subject_retention_missing_country(self):
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()
        retention.partner_id.country_id = False
        with self.assertRaises(UserError):
            self.env['tfhka.retention.service']._get_fiscal_party(retention)

    def test_19_get_subject_retention_missing_phone(self):
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()
        retention.partner_id.mobile = False
        retention.partner_id.phone = False
        with self.assertRaises(UserError):
            self.env['tfhka.retention.service']._get_fiscal_party(retention)

    def test_20_get_subject_retention_missing_email(self):
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()
        retention.partner_id.email = False
        with self.assertRaises(UserError):
            self.env['tfhka.retention.service']._get_fiscal_party(retention)

    def test_21_compute_visibility_button(self):
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()
        retention._compute_visibility_button()
        self.assertFalse(retention.show_digital_retention_iva)
        self.assertFalse(retention.show_digital_retention_islr)

    def test_23_generate_document_data_with_validation_sequence(self):
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()
        # Simular generación con validation_sequence=True
        with patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request') as mock_call:
            mock_call.return_value = {
                "resultado": {"numeroControl": "00-00000001"},
                "codigo": "200",
                "mensaje": "OK",
            }
            self.env['tfhka.retention.service'].generate_document_data(retention, "R00001", "05", True)
            self.assertTrue(retention.is_digitalized)
            messages = retention.message_ids.mapped('body')
            self.assertTrue(any("Warning accepted" in str(m) for m in messages))

    def test_24_get_last_document_number_zero(self):
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()
        with patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request') as mock_call:
            mock_call.return_value = 0
            result = self.env['tfhka.api.client'].get_last_document_number(retention.company_id, "05")
            self.assertEqual(result, 0)

    def test_25_query_numbering_no_series(self):
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()
        with patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request') as mock_call:
            mock_call.return_value = {
                "numeraciones": [],
                "codigo": "200",
                "mensaje": "OK",
            }
            with self.assertRaises(UserError):
                self.env['tfhka.api.client'].query_numbering(retention.company_id)

    def test_26_get_retention_details_islr_without_code(self):
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("islr", account_move)
        retention.action_post()
        for line in retention.retention_line_ids:
            line.code = False
        details = self.env['tfhka.retention.service']._prepare_detail_lines(retention, "06")
        self.assertTrue(len(details) > 0)
        self.assertNotIn("CodigoConcepto", details[0])

    # ------------------------------------------------------------------
    # Cobertura adicional: account_retention.py / tfhka_retention_service.py
    # ------------------------------------------------------------------

    def test_27_send_retention_company_disabled(self):
        self.company.invoice_digital_tfhka = False
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()
        result = self.env['tfhka.retention.service'].send_retention(retention)
        self.assertIsNone(result)

    def test_28_send_retention_document_number_long_string(self):
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()
        with patch(
            'odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient.get_last_document_number',
            return_value="12345678",
        ):
            with patch(
                'odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient.query_numbering',
                return_value=None,
            ):
                with patch(
                    'odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient.emit',
                    return_value={"codigo": "200", "resultado": {"numeroControl": "00-00000001"}},
                ):
                    result = retention.with_context(account_retention_alert=True).generate_document_digital()
        # documentNumberStr con longitud > 6: se toma el resto desde la posicion 6 + 1
        self.assertIsInstance(result, type(None))

    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    def test_29_send_retention_sequence_mismatch_raises_data_error(self, mock_call):
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()
        # Sin account_retention_alert en el contexto: si la secuencia de Odoo
        # no coincide con la de The Factory, ya no se abre un wizard inline
        # (nadie está ahí para contestarlo, esto corre fuera del cron) --
        # se levanta TfhkaSequenceMismatchError, que el mixin clasifica como
        # data_error.
        with self.assertRaises(TfhkaSequenceMismatchError):
            retention.generate_document_digital()

    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    def test_manual_retry_with_sequence_mismatch_ends_in_data_error_not_success(self, mock_call):
        """Regression test for the real bug: before the fix, send_retention()
        returned the wizard action dict without raising, so
        _tfhka_process_digitalization() (which only looks at exceptions)
        wrote tfhka_digitalization_state='success' and is_digitalized=True
        without the document ever having been sent to TFHKA."""
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()

        retention._tfhka_enqueue_digitalization()
        retention._tfhka_process_digitalization()

        self.assertEqual(retention.tfhka_digitalization_state, "data_error")
        self.assertFalse(retention.is_digitalized)
        self.assertIn("does not match", retention.tfhka_digitalization_error)

    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    def test_confirming_sequence_mismatch_wizard_requeues_and_next_tick_digitalizes(self, mock_call):
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()

        retention._tfhka_enqueue_digitalization()
        retention._tfhka_process_digitalization()
        self.assertEqual(retention.tfhka_digitalization_state, "data_error")

        action = retention.action_tfhka_review_sequence_mismatch()
        self.assertEqual(action.get('res_model'), 'account.retention.alert.wizard')
        wizard = self.env['account.retention.alert.wizard'].create({
            'move_id': action['context']['default_move_id'],
            'message': action['context']['default_message'],
        })
        wizard.action_confirm()
        self.assertEqual(retention.tfhka_digitalization_state, "queued")
        self.assertTrue(retention.tfhka_auto_accept_sequence_mismatch)

        retention._tfhka_process_digitalization()
        self.assertEqual(retention.tfhka_digitalization_state, "success")
        self.assertTrue(retention.is_digitalized)

    def test_30_annul_retention_not_digitalized_raises(self):
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()
        with self.assertRaises(UserError):
            self.env['tfhka.retention.service'].annul_retention(retention, "Motivo de prueba")

    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    def test_31_annul_retention_already_annulled_raises(self, mock_call):
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()
        retention.with_context(account_retention_alert=True).generate_document_digital()
        self.env['tfhka.retention.service'].annul_retention(retention, "Primera anulacion")
        self.assertTrue(retention.annulled_tfhka)
        with self.assertRaises(UserError):
            self.env['tfhka.retention.service'].annul_retention(retention, "Segunda anulacion")

    def test_32_generate_document_data_falsy_response(self):
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()
        with patch(
            'odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient.emit',
            return_value=None,
        ):
            result = self.env['tfhka.retention.service'].generate_document_data(
                retention, "R00099", "05", True
            )
        self.assertIsNone(result)
        self.assertFalse(retention.is_digitalized)

    def test_33_generate_document_data_validation_sequence_false(self):
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()
        with patch(
            'odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request'
        ) as mock_call:
            mock_call.return_value = {
                "resultado": {"numeroControl": "00-00000002"},
                "codigo": "200",
                "mensaje": "OK",
            }
            self.env['tfhka.retention.service'].generate_document_data(retention, "R00002", "05", False)
        self.assertTrue(retention.is_digitalized)
        messages = retention.message_ids.mapped('body')
        self.assertFalse(any("Warning accepted" in str(m) for m in messages))

    def test_34_prepare_identification_empty_recordset(self):
        result = self.env['tfhka.retention.service']._prepare_identification(
            self.env['account.retention'].browse([]), "05", "1"
        )
        self.assertIsNone(result)

    def test_35_prepare_identification_debit_origin(self):
        account_move = self._create_invoice()
        account_move.action_post()
        debit_note = self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": self.partner_a.id,
            "journal_id": self.journal.id,
            "invoice_date": fields.Date.today(),
            "debit_origin_id": account_move.id,
            "invoice_line_ids": [(0, 0, {
                "product_id": self.product.id,
                "quantity": 1,
                "price_unit": 100,
                "tax_ids": [(6, 0, [self.tax_iva16.id])],
            })],
        })
        debit_note.action_post()
        retention = self._create_retention("iva", debit_note)
        retention.action_post()
        ident = self.env['tfhka.retention.service']._prepare_identification(retention, "05", "1")
        self.assertEqual(ident["numeroFacturaAfectada"], str(account_move.sequence_number))

    def test_36_prepare_identification_reversed_entry(self):
        account_move = self._create_invoice()
        account_move.action_post()
        refund = self.env["account.move"].create({
            "move_type": "in_refund",
            "partner_id": self.partner_a.id,
            "journal_id": self.journal.id,
            "invoice_date": fields.Date.today(),
            "reversed_entry_id": account_move.id,
            "invoice_line_ids": [(0, 0, {
                "product_id": self.product.id,
                "quantity": 1,
                "price_unit": 100,
                "tax_ids": [(6, 0, [self.tax_iva16.id])],
            })],
        })
        refund.action_post()
        retention = self._create_retention("iva", refund)
        retention.action_post()
        ident = self.env['tfhka.retention.service']._prepare_identification(retention, "05", "1")
        self.assertEqual(ident["numeroFacturaAfectada"], str(account_move.sequence_number))

    def test_37_prepare_totals_empty_recordset(self):
        result = self.env['tfhka.retention.service']._prepare_totals(
            self.env['account.retention'].browse([]), "05"
        )
        self.assertIsNone(result)

    def test_38_prepare_detail_lines_base_currency_vef(self):
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()
        retention.base_currency_is_vef = True
        details = self.env['tfhka.retention.service']._prepare_detail_lines(retention, "05")
        self.assertTrue(details)
        self.assertIn("montoTotal", details[0])

    # Boton unico de anulacion (action_cancel_retention): reemplaza a los dos
    # botones sueltos (nativo "Cancel" + "Cancel in TFHKA").
    def test_39_action_cancel_retention_not_digitized_cancels_directly(self):
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()
        self.assertFalse(retention.is_digitalized)
        result = retention.action_cancel_retention()
        self.assertEqual(retention.state, "cancel")
        self.assertFalse(isinstance(result, dict) and result.get("res_model") == "tfhka.annul.wizard")

    def test_40_action_cancel_retention_digitized_opens_wizard(self):
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()
        retention.is_digitalized = True
        action = retention.action_cancel_retention()
        self.assertEqual(action["res_model"], "tfhka.annul.wizard")
        self.assertEqual(action["context"]["default_retention_id"], retention.id)
        # No cancela todavia: falta confirmar el wizard con el motivo.
        self.assertEqual(retention.state, "emitted")

    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    def test_41_annul_wizard_confirm_chains_native_cancel(self, mock_call):
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()
        retention.with_context(account_retention_alert=True).generate_document_digital()
        self.assertTrue(retention.is_digitalized)

        wizard = self.env['tfhka.annul.wizard'].create({
            'retention_id': retention.id,
            'reason': 'Error de emision',
        })
        wizard.action_confirm()
        # Un solo paso deja los dos lados consistentes: anulada en TFHKA y
        # cancelada en Odoo (pagos/conciliacion reversados).
        self.assertTrue(retention.annulled_tfhka)
        self.assertEqual(retention.state, "cancel")

    # Auto-digitalizacion condicionada al origen: si la retencion se postea
    # dentro de la cadena de account.move.action_post() (contexto propagado
    # por l10n_ve_invoice_digital/models/account_move.py), se auto-digitaliza;
    # si se postea manualmente (flujo individual, sin ese contexto), no.
    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    def test_42_action_post_with_invoice_context_auto_digitizes_iva(self, mock_call):
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.with_context(l10n_ve_invoice_digital_auto_retention=True).action_post()
        # action_post() ahora solo encola (ver tfhka.digitalization.mixin);
        # el cron es el que efectivamente llama a TFHKA.
        self.assertEqual(retention.tfhka_digitalization_state, "queued")
        self.env["account.retention"]._tfhka_cron_process_queue()
        self.assertTrue(retention.is_digitalized)

    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    def test_43_action_post_with_invoice_context_auto_digitizes_islr(self, mock_call):
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("islr", account_move)
        retention.with_context(l10n_ve_invoice_digital_auto_retention=True).action_post()
        self.assertEqual(retention.tfhka_digitalization_state, "queued")
        self.env["account.retention"]._tfhka_cron_process_queue()
        self.assertTrue(retention.is_digitalized)

    def test_44_action_post_without_invoice_context_stays_manual(self):
        account_move = self._create_invoice()
        account_move.action_post()
        retention = self._create_retention("iva", account_move)
        retention.action_post()
        # Flujo individual: sigue "emitted" sin digitalizar, con el boton
        # manual visible (show_digital_retention_iva=False => no invisible).
        self.assertFalse(retention.is_digitalized)
        self.assertFalse(retention.show_digital_retention_iva)

    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    def test_45_invoice_post_auto_digitizes_supplier_iva_retention(self, mock_call):
        # Extremo a extremo real: el contexto debe propagarse a traves de la
        # cadena de super() hasta l10n_ve_payment_extension, que crea y
        # postea la retencion IVA de proveedor al confirmar la factura.
        account_move = self._create_invoice()
        account_move.generate_iva_retention = True
        account_move.action_post()
        retention = self.env["account.retention"].search([
            ("type_retention", "=", "iva"),
            ("type", "=", "in_invoice"),
            ("partner_id", "=", self.partner_a.id),
        ], order="id desc", limit=1)
        self.assertTrue(retention, "La retencion IVA deberia haberse creado automaticamente al postear la factura")
        self.assertEqual(retention.state, "emitted")
        self.assertEqual(retention.tfhka_digitalization_state, "queued")
        self.env["account.retention"]._tfhka_cron_process_queue()
        self.assertTrue(retention.is_digitalized)

    def test_46_prepare_detail_lines_monto_exento(self):
        tax_group_exento = self.env["account.tax.group"].create({"name": "Exento"})
        tax_exento = self.env["account.tax"].create({
            "name": "Exento",
            "amount": 0,
            "amount_type": "percent",
            "type_tax_use": "purchase",
            "tax_group_id": tax_group_exento.id,
        })
        invoice = self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": self.partner_a.id,
            "journal_id": self.journal.id,
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [
                (0, 0, {
                    "product_id": self.product.id,
                    "quantity": 2,
                    "price_unit": 100,
                    "tax_ids": [(6, 0, [self.tax_iva16.id])],
                    "price_subtotal": 200,
                    "price_total": 232,
                    "foreign_rate": 2.0,
                    "foreign_inverse_rate": 2.0,
                    "foreign_price": 200,
                    "foreign_subtotal": 400,
                    "foreign_price_total": 464,
                }),
                (0, 0, {
                    "product_id": self.product.id,
                    "quantity": 1,
                    "price_unit": 50,
                    "tax_ids": [(6, 0, [tax_exento.id])],
                    "price_subtotal": 50,
                    "price_total": 50,
                    "foreign_rate": 2.0,
                    "foreign_inverse_rate": 2.0,
                    "foreign_price": 50,
                    "foreign_subtotal": 100,
                    "foreign_price_total": 100,
                }),
            ],
        })
        invoice.action_post()
        retention = self._create_retention("iva", invoice)
        retention.action_post()
        # base_currency_is_vef=True fuerza la lectura de base_amount_currency
        # (montos en la moneda del documento) dentro de tax_totals['subtotals'],
        # para no depender de como se propagan los campos foreign_* de linea
        # hacia tax_totals en facturas de compra.
        retention.base_currency_is_vef = True

        details = self.env['tfhka.retention.service']._prepare_detail_lines(retention, "05")
        self.assertTrue(details)
        self.assertEqual(details[0]["montoExento"], "50.0")

    def test_46b_exempt_amount_by_rate_not_by_name(self):
        # Tarea 90429: con el plan en inglés el grupo exento se llama
        # «VAT 0%» y montoExento salía en cero. Se reconoce por la alícuota
        # de sus impuestos, no por el nombre.
        tax_group = self.env["account.tax.group"].create({"name": "VAT 0%"})
        tax_zero = self.env["account.tax"].create({
            "name": "VAT 0% purchase",
            "amount": 0,
            "amount_type": "percent",
            "type_tax_use": "purchase",
            "tax_group_id": tax_group.id,
        })
        move = SimpleNamespace(tax_totals={"subtotals": [{"tax_groups": [
            {"group_name": "VAT 0%", "involved_tax_ids": tax_zero.ids, "base_amount_currency": 50.0},
            {"group_name": "VAT 16%", "involved_tax_ids": self.tax_iva16.ids, "base_amount_currency": 200.0},
        ]}]})

        exempt = self.env["tfhka.retention.service"]._get_exempt_amount(move, True)
        self.assertEqual(exempt, 50.0)

    def test_47_prepare_detail_lines_uses_vendor_series_when_set(self):
        """Ticket helpdesk #15078: si el proveedor tiene serie cargada, se
        envia esa serie en lugar de la inferida del nombre del documento."""
        invoice = self._create_invoice()
        invoice.vendor_series_tfhka = "ABC"
        invoice.action_post()
        retention = self._create_retention("iva", invoice)
        retention.action_post()

        details = self.env['tfhka.retention.service']._prepare_detail_lines(retention, "05")
        self.assertTrue(details)
        self.assertEqual(details[0]["serieDocumento"], "ABC")
        self.assertEqual(
            details[0]["numeroDocumento"],
            ''.join(c for c in invoice.name if c.isdigit()),
        )

    def test_48_prepare_detail_lines_falls_back_without_vendor_series(self):
        """Sin serie de proveedor cargada se conserva el comportamiento
        anterior: la serie se infiere del nombre del documento (sin
        regresion para proveedores que no manejan serie)."""
        invoice = self._create_invoice()
        self.assertFalse(invoice.vendor_series_tfhka)
        invoice.action_post()
        retention = self._create_retention("iva", invoice)
        retention.action_post()

        details = self.env['tfhka.retention.service']._prepare_detail_lines(retention, "05")
        self.assertTrue(details)
        self.assertEqual(
            details[0]["serieDocumento"],
            ''.join(c for c in invoice.name if c.isalpha()),
        )

    def test_hd15078_vendor_series_readonly_after_confirm(self):
        """Pedido de Yuliana (09/10) en el ticket helpdesk #15078: la serie
        de proveedor se bloquea al confirmar la factura, para no reescribir
        un valor que ya pudo haberse usado al digitalizar una retencion."""
        invoice = self._create_invoice()
        invoice.vendor_series_tfhka = "ABC"
        invoice.action_post()

        with Form(invoice) as invoice_form:
            self.assertTrue(invoice_form._get_modifier("vendor_series_tfhka", "readonly"))
            with self.assertRaises(AssertionError):
                invoice_form.vendor_series_tfhka = "XYZ"

    def test_hd15078_vendor_series_hidden_on_customer_invoices(self):
        """La serie de proveedor (ticket helpdesk #15078) es exclusiva de
        facturas/notas de credito de proveedor; en documentos de venta el
        campo no debe aparecer."""
        with Form(self.env["account.move"].with_context(default_move_type="out_invoice")) as invoice_form:
            self.assertTrue(invoice_form._get_modifier("vendor_series_tfhka", "invisible"))

    # HD-15459 (seguimiento): una factura de proveedor usada por una
    # retención ya digitalizada con TFHKA no se puede cancelar ni reabrir --
    # la retención ya envió los montos/fecha de esa factura a TFHKA.
    def test_hd15459_vendor_bill_blocked_when_retention_digitalized(self):
        invoice = self._create_invoice()
        invoice.action_post()
        retention = self._create_retention("iva", invoice)
        retention.action_post()
        retention.is_digitalized = True

        with self.assertRaises(UserError):
            invoice.button_cancel()
        with self.assertRaises(UserError):
            invoice.button_draft()

    def test_hd15459_vendor_bill_allowed_when_retention_not_digitalized(self):
        invoice = self._create_invoice()
        invoice.action_post()
        retention = self._create_retention("iva", invoice)
        retention.action_post()
        self.assertFalse(retention.is_digitalized)

        invoice.button_cancel()
        self.assertEqual(invoice.state, "cancel")

    # # Retencion con Sucursal
    # @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    # def test_12_generate_document_digital_subsidiary_succes(self, mock_call):
    #     self.company.write({"subsidiary": True})
    #     subsidiary = self._create_subsidiary()

    #     account_move = self._create_invoice()
    #     retention = self._create_retention("iva", account_move, "20230800000003", subsidiary)

    #     retention.generate_document_digital()
    #     self.assertEqual(retention.is_digitalized, True)
    #     _logger.info("Test passed: Digital document with subsidiary successfully generated.")

    # # Error de referencia de Retencion con Sucursal
    # @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    # def test_13_generate_document_digital_subsidiary_error(self, mock_call):
    #     self.company.write({"subsidiary": True})
    #     subsidiary = self._create_subsidiary()
    #     subsidiary.code = ""
    #     account_move = self._create_invoice()
    #     retention = self._create_retention("iva", account_move, "20230800000003", subsidiary)

