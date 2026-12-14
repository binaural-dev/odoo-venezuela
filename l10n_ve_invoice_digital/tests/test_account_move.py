from odoo.exceptions import UserError, ValidationError
from odoo import fields, Command
from odoo.tests import TransactionCase, tagged
from unittest.mock import patch, MagicMock
from datetime import datetime, timedelta
import logging
import requests

_logger = logging.getLogger(__name__)

@tagged("post_install", "-at_install", "l10n_ve_invoice_digital", "invoice_digital") 
class TestAccountMoveApiCalls(TransactionCase):

    def setUp(self):
        super().setUp()
        self.env.registry.clear_cache()
        _ = self.env["account.move"]
        Account = self.env["account.account"]
        Journal = self.env["account.journal"]
        self.env.user.tz = "America/Caracas"

        # ───────────────────────────────────────────────────── monedas
        self.company = self.env.ref("base.main_company")
        self.currency_usd = self.env.ref("base.USD")
        self.currency_vef = self.env.ref("base.VEF")

        # En una base sin datos de demo el VEF viene inactivo, y los tests que
        # fuerzan la compañia a VEF (_force_company_currency) no pueden validar
        # la factura: action_post rechaza las monedas inactivas. No se carga
        # ninguna tasa a proposito -- los tests de este archivo fijan el rate a
        # mano (manually_set_rate).
        self.currency_vef.active = True

        self.company.write(
            {
                "currency_id": self.currency_usd.id,
                "currency_foreign_id": self.currency_vef.id,
                "invoice_digital_tfhka": True,
                "country_id": self.env.ref('base.ve').id,
            }
        )
        self.env.user.company_id = self.company.id

        # ───────────────────────────────────────────────────── helpers
        def acc(code, ttype, name, recon=False):
            a = Account.search(
                [("code", "=", code), ("company_id", "=", self.company.id)], limit=1
            )
            if not a:
                a = Account.create(
                    {
                        "name": name,
                        "code": code,
                        "account_type": ttype,
                        "reconcile": recon,
                        "company_id": self.company.id,
                    }
                )
            return a

        # ───────────────────────────────────────────────────── cuentas
        self.acc_receivable = acc("1101", "asset_receivable", "CxC", True)
        self.acc_income = acc("4001", "income", "Ingresos")
        self.acc_igtf_cli = acc("236IGTF", "expense", "IGTF Clientes")

        # anticipo pasivo ↔️ activo
        self.advance_cust_acc = acc(
            "21600", "liability_current", "Anticipo Clientes", True
        )
        self.advance_supp_acc = acc(
            "13600", "asset_current", "Anticipo Proveedores", True
        )

        # ───────────────────────────────────────────────────── diarios

        # Crear el diario y secuencia
        sequence = self.env['ir.sequence'].create({
            'name': 'Secuencia Factura',
            'code': 'account.move',
            'prefix': 'INV/',
            'padding': 8,
            "number_next_actual": 2,
        })
        
        refund_sequence = self.env['ir.sequence'].create({
            'name': 'nota de credito',
            'code': '',
            'prefix': 'NC/',
            'padding': 8,
            "number_next_actual": 2,
        })
        note_sequence = self.env['ir.sequence'].create({
            'name': 'nota de debito',
            'code': '',
            'prefix': 'ND/',
            'padding': 8,
            "number_next_actual": 2,
        })
        self.journal = self.env['account.journal'].create({
            'name': 'Diario de Ventas',
            'code': 'VEN',
            'type': 'sale',
            'sequence_id': sequence.id,
            "refund_sequence_id": refund_sequence.id,
            'company_id': self.env.company.id,
        })

        self.debit_journal = self.env['account.journal'].create({
            'name': 'Nota de Debito',
            'code': '',
            'type': 'sale',
            'sequence_id': note_sequence.id,
            "refund_sequence_id": refund_sequence.id,
            'company_id': self.env.company.id,
        })

        self.bank_journal_usd = (
            Journal.search(
                [("type", "=", "bank"), ("currency_id", "=", self.currency_usd.id)],
                limit=1,
            )
            or Journal.create(
                {
                    "name": "Banco USD",
                    "code": "BNKUS",
                    "type": "bank",
                    "currency_id": self.currency_usd.id,
                    "company_id": self.company.id,
                }
            )
        )
        self.bank_journal_usd.write({"is_igtf": True})

        # ➡️ Diario puente para “cruce anticipo + IGTF”
        self.cross_journal = Journal.create(
            {
                "name": "Cruce Anticipo IGTF",
                "code": "CRIG",
                "type": "general",
                "company_id": self.company.id,
            }
        )

        # ───────────────────────────────────────────────────── compañía
        self.company.write(
            {
                "igtf_percentage": 3.0,
                "customer_account_igtf_id": self.acc_igtf_cli.id,
            }
        )

        # ───────────────────────────────────────── método de pago manual
        manual_in = self.env.ref("account.account_payment_method_manual_in")
        self.pm_line_in_usd = (
            self.env["account.payment.method.line"].search(
                [
                    ("journal_id", "=", self.bank_journal_usd.id),
                    ("payment_method_id", "=", manual_in.id),
                    ("payment_type", "=", "inbound"),
                ],
                limit=1,
            )
            or self.env["account.payment.method.line"].create(
                {
                    "name": "Manual Inbound USD",
                    "journal_id": self.bank_journal_usd.id,
                    "payment_method_id": manual_in.id,
                    "payment_type": "inbound",
                }
            )
        )

        # ───────────────────────────────────────────────── partner/product
        self.partner = self.env['res.partner'].create({
            'name': 'Cliente Prueba',
            'vat': 'J12345678',
            'prefix_vat': 'J',
            'country_id': self.env.ref('base.ve').id,
            'phone': '04141234567',
            'email': 'cliente@prueba.com',
            'street': 'Calle Falsa 123',
        })

        self.tax_group = self.env['account.tax.group'].create({
            'name': 'IVA',
        })
        
        self.tax_iva16 = self.env['account.tax'].create({
            'name': 'IVA 16%',
            'amount': 16,
            'amount_type': 'percent',
            'type_tax_use': 'sale',
            'tax_group_id': self.tax_group.id,
        })

        # Grupo exento con el nombre EN INGLES a proposito: asi lo llama el
        # template de localizacion (account.tax.group-ve.csv trae "VAT 0%" como
        # nombre base e "IVA 0%" solo como traduccion name@es). Si el codigo
        # vuelve a resolver el impuesto por nombre, estos tests fallan.
        self.tax_group_exento = self.env['account.tax.group'].create({
            'name': 'VAT 0%',
        })

        self.tax_iva0 = self.env['account.tax'].create({
            'name': 'VAT 0%',
            'amount': 0,
            'amount_type': 'percent',
            'type_tax_use': 'sale',
            'tax_group_id': self.tax_group_exento.id,
        })

        # Crear el producto
        self.product = self.env['product.product'].create({
            'name': 'Producto Prueba',
            'type': 'service',
            'list_price': 100,
            'barcode': '123456789',
            'taxes_id': [Command.set([self.tax_iva16.id])],
        })

    def _create_invoice(
            self, 
            products, 
            move_type="out_invoice", 
            reversed_entry_id=None, 
            debit_origin_id=None, 
            ref = "Test Invoice",
            foreign_rate=38,
            foreign_inverse_rate=38,
            currency_id=None,
            foreign_currency_id=None,
            do_post=True,
            post_context=None,
        ):
        """Helper function to create an invoice with given parameters.
        Args:
            products (list): List of dictionaries with product details.
            foreign_rate (float): Foreign exchange rate.
            foreign_inverse_rate (float): Inverse foreign exchange rate.
            currency_id (int): Invoice currency ID (defaults to USD).
            foreign_currency_id (int): Foreign currency ID (defaults to VEF).
            do_post (bool): Whether to post the invoice after creation.
            post_context (dict): Context dict passed to action_post.
        """
        invoice_lines = [
            Command.create(
                {
                    "product_id": product["product_id"],
                    "quantity": product.get("quantity", 1),
                    "price_unit": product["price_unit"],
                    "tax_ids": product.get("tax_ids", []),
                    "account_id": self.acc_income.id, 
                }
            )
            for product in products
        ]

        name = self.journal.sequence_id.next_by_id()

        if move_type == "out_refund" and reversed_entry_id:
            name = self.journal.refund_sequence_id.next_by_id()

        if move_type == "out_invoice" and debit_origin_id:
            name = self.debit_journal.sequence_id.next_by_id()

        invoice_vals = {
            "name": name,
            "move_type": move_type,
            "partner_id": self.partner.id,
            "foreign_currency_id": foreign_currency_id or self.currency_vef.id,
            "currency_id": currency_id or self.currency_usd.id,
            "state": "draft",
            "foreign_rate": foreign_rate,
            "foreign_inverse_rate": foreign_inverse_rate,
            "manually_set_rate": True,
            "invoice_line_ids": invoice_lines,
            "invoice_date": fields.Date.context_today(self.env.user),
            "journal_id": self.journal.id,
            "correlative": 1,
        }

        # Solo para notas de crédito
        if move_type == "out_refund" and reversed_entry_id:
            invoice_vals["reversed_entry_id"] = reversed_entry_id.id
            invoice_vals["ref"] = ref

        if move_type == "out_invoice" and debit_origin_id:
            invoice_vals["debit_origin_id"] = debit_origin_id.id
            invoice_vals["ref"] = ref
        
        invoice = self.env["account.move"].create(invoice_vals)

        if do_post:
            # move_action_post_alert=True por defecto: sin ese contexto,
            # l10n_ve_accountant.action_post() devuelve el diccionario del wizard
            # de alerta y NO postea, asi que la factura quedaba en borrador y las
            # assertions de los tests se evaluaban sobre un asiento sin contabilizar.
            # Para probar el camino del wizard hay que pasar post_context={} explicito.
            context = {"move_action_post_alert": True} if post_context is None else post_context
            invoice.with_context(**context).action_post()
        return invoice

    def _force_company_currency(self, company, currency):
        """Fuerza currency_id evitando el guard de account.company.write()
        ("no se puede cambiar la moneda si ya existen asientos"). Solo se
        usa para aislar la lógica de _prepare_totals/_prepare_tax_subtotals
        bajo compañía VEF; el UPDATE ocurre dentro de la transacción del
        test y se revierte con el rollback normal de TransactionCase.
        """
        self.env.cr.execute(
            "UPDATE res_company SET currency_id = %s WHERE id = %s",
            (currency.id, company.id),
        )
        company.invalidate_recordset(["currency_id"])

    def _create_subsidiary(self, name="Sucursal prueba"):
        analytic_plan = self.env['account.analytic.plan'].create({
            'name': 'Plan para pruebas',
        })

        return self.env['account.analytic.account'].create({
            'name': name,
            'is_subsidiary': True,
            'company_id': self.env.company.id,
            'plan_id': analytic_plan.id,
            'code': "002",
        })

    def _create_payment(
        self,
        amount=100,
        *,
        currency=None,
        journal=None,
        fx_rate=None,
        fx_rate_inv=None,
        pm_line=None,
    ):
        """Crea y valida un payment genérico."""
        currency = currency or self.currency_usd
        journal = journal or self.bank_journal_usd
        pm_line = pm_line or self.pm_line_in_usd

        vals = {
            "payment_type": "inbound",
            "partner_type": "customer",
            "partner_id": self.partner.id,
            "amount": amount,
            "currency_id": currency.id,
            "journal_id": journal.id,
            "payment_method_line_id": pm_line.id,
            "date": fields.Date.context_today(self.env.user),
        }
        if fx_rate:
            vals.update({"foreign_rate": fx_rate, "foreign_inverse_rate": fx_rate_inv})

        pay = self.env["account.payment"].create(vals)
        pay.action_post()
        _logger.debug(f"Pago creado → {pay.name} | monto {amount} {currency.name}")
        return pay
    
    # Simula las respuestas SUCCES de la API de TFHKA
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
        
    # API de TFHKA para consultar numeraciones
    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request')
    def test_01_query_numbering_success(self, mock_call):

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

        self.invoice = self._create_invoice(
            products=[
                {
                    "product_id": self.product.id,
                    "price_unit": 1,
                    "tax_ids": [self.tax_iva16.id],
                }
            ]
        )

        series = ""
        response = self.env['tfhka.api.client'].query_numbering(self.invoice.company_id, series)
        _logger.info("Response from query_numbering: %s", response)

        # Verificamos que la respuesta fue la esperada
        self.assertEqual(response, None)

    # API de TFHKA para obtener el último número de documento
    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request')
    def test_02_get_last_document_number_success(self, mock_call):
        mock_call.return_value = {
            "numeroDocumento": 126,
            "codigo": "200",
            "mensaje": "Consulta realizada exitosamente"
        }

        self.invoice = self._create_invoice(
            products=[
                {
                    "product_id": self.product.id,
                    "price_unit": 1,
                    "tax_ids": [self.tax_iva16.id],
                }
            ]
        )

        series = ""
        document_type = "02"
        response = self.env['tfhka.api.client'].get_last_document_number(self.invoice.company_id, document_type, series)
        _logger.info("Response from get_last_document_number: %s", response)

        # Verificamos que la respuesta fue la esperada
        # self.assertEqual(response, None)

    # API de TFHKA para generar documento digital (factura, nota de crédito, nota de débito)
    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request')
    def test_03_generate_document_data_success(self, mock_call):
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

        self.invoice = self._create_invoice(
            products=[
                {
                    "product_id": self.product.id,
                    "price_unit": 1,
                    "tax_ids": [self.tax_iva16.id],
                }
            ]
        )

        series = ""
        document_type = "02"
        document_number = "12345678"
        response = self.env['tfhka.document.service'].generate_document_data(self.invoice, document_number, document_type, series)
        _logger.info("Response from generate_document_data: %s", response)

        # Verificamos que la respuesta fue la esperada
        # self.assertEqual(response, None)

    # Correcciones de get_item_details: tasaIVA/codigoImpuesto correctos
    # (sin singleton ni KeyError). No usa API.
    def test_payload_item_details_fields(self):
        invoice = self._create_invoice(
            products=[
                {
                    "product_id": self.product.id,
                    "price_unit": 100,
                    "tax_ids": [self.tax_iva16.id],
                }
            ]
        )
        items = self.env['tfhka.document.service']._prepare_detail_lines(invoice)
        self.assertTrue(items, "get_item_details debe devolver al menos un ítem")
        item = items[0]
        self.assertEqual(item["tasaIVA"], "16.0")
        self.assertEqual(item["codigoImpuesto"], "G")

    # El tipoCambio de TotalesOtraMoneda debe ir con 4 decimales (spec TFHKA). No usa API.
    def test_payload_foreign_totals_tipo_cambio_4_decimals(self):
        invoice = self._create_invoice(
            products=[
                {
                    "product_id": self.product.id,
                    "price_unit": 100,
                    "tax_ids": [self.tax_iva16.id],
                }
            ],
            foreign_rate=38,
        )
        _totals, foreign_totals = self.env['tfhka.document.service']._prepare_totals(invoice)
        self.assertTrue(foreign_totals, "La factura en USD debe generar TotalesOtraMoneda")
        self.assertEqual(foreign_totals["tipoCambio"], "38.0000")

    # Factura de cliente
    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    def test_04_generate_document_digital_success(self, mock_call):

        self.invoice = self._create_invoice(
            products=[
                {
                    "product_id": self.product.id,
                    "price_unit": 1,
                    "tax_ids": [self.tax_iva16.id],
                }
            ]
        )
        
        self.invoice.generate_document_digital()
        self.assertEqual(self.invoice.is_digitalized, True)
        _logger.info("Test passed: Document digital generated successfully.")

    # Nota de crédito
    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    def test_05_generate_document_digital_credit_note_success(self, mock_call):

        self.invoice = self._create_invoice(
            products=[
                {
                    "product_id": self.product.id,
                    "price_unit": 1,
                    "tax_ids": [self.tax_iva16.id],
                }
            ]
        )

        self.credit_note = self._create_invoice(
            products=[
                {
                    "product_id": self.product.id,
                    "price_unit": 1,
                    "tax_ids": [self.tax_iva16.id],
                }
            ],
            move_type="out_refund",
            reversed_entry_id=self.invoice,
        )

        response = self.invoice.generate_document_digital()
        _logger.info("Response from generate_document_digital: %s", response)

        self.assertEqual(self.invoice.is_digitalized, True)

    # Nota de debito
    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    def test_06_generate_document_digital_debit_note_success(self, mock_call):

        self.invoice = self._create_invoice(
            products=[
                {
                    "product_id": self.product.id,
                    "price_unit": 1,
                    "tax_ids": [self.tax_iva16.id],
                }
            ]
        )

        self.debit_note = self._create_invoice(
            products=[
                {
                    "product_id": self.product.id,
                    "price_unit": 1,
                    "tax_ids": [self.tax_iva16.id],
                }
            ],
            debit_origin_id=self.invoice,
        )
        self.debit_note.action_post()

        response = self.invoice.generate_document_digital()
        _logger.info("Response from generate_document_digital: %s", response)

        self.assertEqual(self.invoice.is_digitalized, True)

    # Validacion de secuencia entre la API y Odoo
    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    def test_07_generate_document_digital_sequence_error(self, mock_call):

        self.journal.sequence_id.number_next_actual = 3
        self.invoice = self._create_invoice(
            products=[
                {
                    "product_id": self.product.id,
                    "price_unit": 1,
                    "tax_ids": [self.tax_iva16.id],
                }
            ]
        )

        # Ahora la secuencia se ADOPTA de The Factory (ya no se lanza error):
        # el ultimo de The Factory es 1 -> se adopta 2 y se renombra la factura.
        self.invoice.generate_document_digital()
        self.assertTrue(self.invoice.is_digitalized)
        self.assertTrue(self.invoice.name.endswith("00000002"))
        _logger.info("Test passed: Sequence adopted from The Factory (renamed).")

    # Factura de cliente con serie
    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    def test_08_generate_document_digital_series_success(self, mock_call):

        control_number_series = self.env['ir.sequence'].create({
            'name': 'Número de Control para Series A',
            'prefix': '',
            'code': 'series.invoice.correlative',
            'padding': 5,
            "number_next_actual": 1,
        })
        serie_secuencial = self.env['ir.sequence'].create({
            'name': 'Secuencia Facturas de cliente serie A',
            'prefix': 'A-',
            'padding': 8,
            "number_next_actual": 2,
        })
        self.company.group_sales_invoicing_series = True
        self.journal.write({
            'series_correlative_sequence_id': control_number_series.id,
            'sequence_id': serie_secuencial.id,
        })

        self.invoice = self._create_invoice(
            products=[
                {
                    "product_id": self.product.id,
                    "price_unit": 1,
                    "tax_ids": [self.tax_iva16.id],
                }
            ]
        )

        self.invoice.generate_document_digital()
        self.assertEqual(self.invoice.is_digitalized, True)
        _logger.info("Test passed: Document digital generated successfully.")

    # Validacion de Series
    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    def test_09_generate_document_digital_series_prefix_error(self, mock_call):

        control_number_series = self.env['ir.sequence'].create({
            'name': 'Número de Control para Series A',
            'prefix': '',
            'code': 'series.invoice.correlative',
            'padding': 5,
            "number_next_actual": 1,
        })
        serie_secuencial = self.env['ir.sequence'].create({
            'name': 'Secuencia Facturas de cliente serie A',
            'prefix': '',
            'padding': 8,
            "number_next_actual": 2,
        })
        self.company.group_sales_invoicing_series = True
        self.journal.write({
            'series_correlative_sequence_id': control_number_series.id,
            'sequence_id': serie_secuencial.id,
        })

        self.invoice = self._create_invoice(
            products=[
                {
                    "product_id": self.product.id,
                    "price_unit": 1,
                    "tax_ids": [self.tax_iva16.id],
                }
            ]
        )

        with self.assertRaises(UserError) as e:
            self.invoice.generate_document_digital()
            _logger.error(e.exception)

        _logger.info("Test passed: Series prefix validation error raised as expected.")

    # API de TFHKA para consultar numeraciones con número de serie agotado
    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request')
    def test_10_query_numbering_numbering_sold_out_error(self, mock_call):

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

        self.invoice = self._create_invoice(
            products=[
                {
                    "product_id": self.product.id,
                    "price_unit": 1,
                    "tax_ids": [self.tax_iva16.id],
                }
            ]
        )

        series = ""

        with self.assertRaises(UserError) as e:
            self.env['tfhka.api.client'].query_numbering(self.invoice.company_id, series)
            _logger.error(e.exception)
        
        _logger.info("Test passed: Numbering sold out error raised as expected.")

    # Llamada a la API de TFHKA URL vacía
    def test_11_call_tfhka_api_URL_error(self):
        self.company.write(
            {
                "username_tfhka": "usuario_prueba",
                "password_tfhka": "clave_prueba",
                "url_tfhka": "",
                "token_auth_tfhka": "token_fake",
                "invoice_digital_tfhka": True,
                "sequence_validation_tfhka": True,
            }
        )

        self.invoice = self._create_invoice(
            products=[
                {
                    "product_id": self.product.id,
                    "price_unit": 1,
                    "tax_ids": [self.tax_iva16.id],
                }
            ]
        )

        endpoint_key = "emision"
        payload={
            "serie": "",
            "tipoDocumento": "",
            "prefix": ""
        }
        with self.assertRaises(UserError) as e:
            self.env['tfhka.api.client']._request(self.invoice.company_id, endpoint_key, payload)
            _logger.error(e.exception)

        _logger.info("Test passed: URL for TFHKA is empty, UserError raised as expected.")

    # Llamada a la API de TFHKA Token vacío
    def test_12_call_tfhka_api_token_error(self):
        self.company.write(
            {
                "username_tfhka": "usuario_prueba",
                "password_tfhka": "clave_prueba",
                "url_tfhka": "https://api.tfhka.com",
                "token_auth_tfhka": "",
                "invoice_digital_tfhka": True,
                "sequence_validation_tfhka": True,
            }
        )

        self.invoice = self._create_invoice(
            products=[
                {
                    "product_id": self.product.id,
                    "price_unit": 1,
                    "tax_ids": [self.tax_iva16.id],
                }
            ]
        )

        endpoint_key = "emision"
        payload={
            "serie": "",
            "tipoDocumento": "",
            "prefix": ""
        }
        with self.assertRaises(UserError) as e:
            self.env['tfhka.api.client']._request(self.invoice.company_id, endpoint_key, payload)
            _logger.error(e.exception)

        _logger.info("Test passed: Token for TFHKA is empty, UserError raised as expected.")

    # Llamada a la API de TFHKA con error 400
    @patch('requests.post')
    def test_13_call_tfhka_api_status_code_400_error(self, mock_call):
        mock_response = MagicMock()
        mock_response.status_code = 400
        mock_call.return_value = mock_response

        self.company.write(
            {
                "username_tfhka": "usuario_prueba",
                "password_tfhka": "clave_prueba",
                "url_tfhka": "https://api.tfhka.com",
                "token_auth_tfhka": "token_fake",
                "invoice_digital_tfhka": True,
                "sequence_validation_tfhka": True,
            }
        )

        self.invoice = self._create_invoice(
            products=[
                {
                    "product_id": self.product.id,
                    "price_unit": 1,
                    "tax_ids": [self.tax_iva16.id],
                }
            ]
        )

        endpoint_key = "emision"
        payload={
            "serie": "",
            "tipoDocumento": "",
            "prefix": ""
        }
        with self.assertRaises(UserError) as e:
            self.env['tfhka.api.client']._request(self.invoice.company_id, endpoint_key, payload)
            _logger.error(e.exception)

        _logger.info("Test passed: code 400 error, UserError raised as expected.")

    # Llamada a la API de TFHKA con error 200 pero con mensaje de error
    @patch('requests.post')
    def test_14_call_tfhka_api_status_code_200_error(self, mock_call):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "codigo": "400",
            "mensaje": "Error en la petición"
        }
        mock_call.return_value = mock_response

        self.company.write(
            {
                "username_tfhka": "usuario_prueba",
                "password_tfhka": "clave_prueba",
                "url_tfhka": "https://api.tfhka.com",
                "token_auth_tfhka": "token_fake",
                "invoice_digital_tfhka": True,
                "sequence_validation_tfhka": True,
            }
        )

        self.invoice = self._create_invoice(
            products=[
                {
                    "product_id": self.product.id,
                    "price_unit": 1,
                    "tax_ids": [self.tax_iva16.id],
                }
            ]
        )

        endpoint_key = "emision"
        payload={
            "serie": "",
            "tipoDocumento": "",
            "prefix": ""
        }
        with self.assertRaises(UserError) as e:
            self.env['tfhka.api.client']._request(self.invoice.company_id, endpoint_key, payload)
            _logger.error(e.exception)

        _logger.info("Test passed: code 200 error, UserError raised as expected.")

    # Modo pago-primero: el posteo nunca encola/digitaliza automaticamente,
    # y ya no bloquea en base al estado de una factura previa -- esa validacion
    # sincronica fue removida junto con el flujo sincronico: la cola (FIFO +
    # halt-on-error) es lo que ahora garantiza el orden.
    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    def test_15_wizard_payment_first_mode_never_auto_enqueues(self, mock_call):
        self.journal.digital_invoice = True
        self.company.digitalization_with_payment_tfhka = True

        self.invoice = self._create_invoice(
            products=[
                {
                    "product_id": self.product.id,
                    "price_unit": 1,
                    "tax_ids": [self.tax_iva16.id],
                }
            ],
            do_post=False,
        )

        self.env['move.action.post.alert.wizard'].create({
            'move_id': self.invoice.id
        }).action_confirm()
        self.assertEqual(self.invoice.state, "posted")
        self.assertEqual(self.invoice.tfhka_digitalization_state, "none")

        seq = self.env["ir.sequence"].sudo().search(
            [("code", "=", "invoice.correlative"), ("company_id", "=", self.company.id)], limit=1
        )
        if seq:
            seq.sudo().write({"number_next_actual": seq.number_next_actual + 1})

        invoice = self._create_invoice(
            products=[
                {
                    "product_id": self.product.id,
                    "price_unit": 1,
                    "tax_ids": [self.tax_iva16.id],
                }
            ],
            do_post=False,
        )

        self.env['move.action.post.alert.wizard'].create({
            'move_id': invoice.id
        }).action_confirm()

        self.assertEqual(invoice.state, "posted")
        self.assertEqual(invoice.tfhka_digitalization_state, "none")

    # Validacion de fecha
    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    def test_16_generate_document_digital_validation_expiration_date_error(self, mock_call):

        self.invoice = self._create_invoice(
            products=[
                {
                    "product_id": self.product.id,
                    "price_unit": 1,
                    "tax_ids": [self.tax_iva16.id],
                }
            ]
        )
        
        # El servicio compara contra _get_emission_datetime(), que va en la zona
        # del usuario; datetime.now() es UTC (Odoo fuerza TZ=UTC al arrancar).
        # Mezclar los dos relojes hacía que el test dejara de fallar entre las
        # 00:00 y las 04:00 UTC, cuando "ayer en UTC" y "hoy en Caracas" caen en
        # el mismo día.
        self.invoice.invoice_date_due = fields.Date.context_today(self.env.user) - timedelta(days=1)

        with self.assertRaises(UserError) as e:        
            self.invoice.generate_document_digital()
            _logger.info(e.exception)
        _logger.info("Test passed: Invalid expiration date validation")

    # # Factura con Sucursal
    # @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    # def test_17_generate_document_digital_subsidiary_succes(self, mock_call):
    #     self.company.write({"subsidiary": True})
    #     subsidiary = self._create_subsidiary()


    def test_19_get_buyer_missing_vat(self):
        partner = self.env['res.partner'].create({
            'name': 'Sin RIF',
            'country_id': self.env.ref('base.ve').id,
            'phone': '04141234567',
            'email': 'test@test.com',
            'street': 'Calle',
        })
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        invoice.partner_id = partner
        with self.assertRaises(UserError):
            self.env['tfhka.document.service']._get_fiscal_party(invoice)

    # # Validacion Sucursales
    # @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    # def test_18_generate_document_digital_validation_subsidiary_error(self, mock_call):
    #     self.company.write({"subsidiary": True})
    #     subsidiary = self._create_subsidiary()
    #     subsidiary.code = ""
    #     self.invoice = self._create_invoice(
    #         products=[
    #             {
    #                 "product_id": self.product.id,
    #                 "price_unit": 1,
    #                 "tax_ids": [self.tax_iva16.id],
    #             }
    #         ]
    #     )
    #     self.invoice.account_analytic_id = subsidiary.id

    def test_21_get_buyer_missing_phone(self):
        partner = self.env['res.partner'].create({
            'name': 'Sin Telefono',
            'vat': 'E12345679',
            'prefix_vat': 'E',
            'country_id': self.env.ref('base.ve').id,
            'email': 'test@test.com',
            'street': 'Calle',
        })
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        invoice.partner_id = partner
        with self.assertRaises(UserError):
            self.env['tfhka.document.service']._get_fiscal_party(invoice)

    def test_22_get_buyer_missing_email(self):
        partner = self.env['res.partner'].create({
            'name': 'Sin Email',
            'vat': 'G12345679',
            'prefix_vat': 'G',
            'country_id': self.env.ref('base.ve').id,
            'phone': '04141234567',
            'street': 'Calle',
        })
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        invoice.partner_id = partner
        with self.assertRaises(UserError):
            self.env['tfhka.document.service']._get_fiscal_party(invoice)

    def test_23_get_payment_type_credit(self):
        term = self.env['account.payment.term'].create({
            'name': '30 dias',
            'line_ids': [(0, 0, {'nb_days': 30, 'value': 'percent', 'value_amount': 100})],
        })
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        invoice.invoice_payment_term_id = term
        self.assertEqual(self.env['tfhka.document.service']._get_payment_type(invoice), "Crédito")

    def test_24_get_payment_type_immediate(self):
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        self.assertEqual(self.env['tfhka.document.service']._get_payment_type(invoice), "Inmediato")

    def test_25_call_tfhka_api_undefined_endpoint(self):
        self.company.write({
            "url_tfhka": "https://api.tfhka.com",
            "token_auth_tfhka": "token_fake",
            "invoice_digital_tfhka": True,
            "sequence_validation_tfhka": True,
        })
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        with self.assertRaises(UserError):
            self.env['tfhka.api.client']._request(invoice.company_id, "no_existe", {})

    @patch('requests.post')
    def test_26_call_tfhka_api_401_refresh_token(self, mock_post):
        self.company.write({
            "username_tfhka": "u",
            "password_tfhka": "p",
            "url_tfhka": "https://api.tfhka.com",
            "token_auth_tfhka": "old",
            "invoice_digital_tfhka": True,
            "sequence_validation_tfhka": True,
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
                    resp.json.return_value = {
                        "codigo": "200",
                        "mensaje": "OK",
                        "resultado": {"numeroControl": "00-00000001"}
                    }
            return resp
        mock_post.side_effect = side_effect
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        result = self.env['tfhka.api.client']._request(invoice.company_id, "emision", {})
        self.assertEqual(result["codigo"], "200")

    def test_27_get_base_url_raises(self):
        self.company.url_tfhka = ""
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        with self.assertRaises(UserError):
            self.env['tfhka.api.client']._base_url(invoice.company_id)

    def test_28_get_token_raises(self):
        self.company.token_auth_tfhka = ""
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        with self.assertRaises(ValidationError):
            self.env['tfhka.api.client']._token(invoice.company_id)

    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    def test_29_get_item_details_product_type(self, mock_call):
        prod = self.env['product.product'].create({
            'name': 'Producto Fisico',
            'type': 'consu',
            'list_price': 50,
        })
        invoice = self._create_invoice(
            products=[{"product_id": prod.id, "price_unit": 50, "tax_ids": [self.tax_iva16.id]}]
        )
        details = self.env['tfhka.document.service']._prepare_detail_lines(invoice)
        self.assertEqual(details[0]["indicadorBienoServicio"], "1")

    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    def test_31_compute_invisible_check(self, mock_call):
        # Diario digital para que el discriminante sea is_digitalized y no el
        # cortocircuito por diario no digital.
        self.journal.digital_invoice = True
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        invoice.generate_document_digital()
        invoice._compute_invisible_check()
        self.assertTrue(invoice.show_digital_invoice)
        self.assertTrue(invoice.show_digital_credit_note)

    def test_32_get_document_identification_debit_note(self):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        debit = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            debit_origin_id=inv,
        )
        ident = self.env['tfhka.document.service']._prepare_identification(debit, "03", "123", "")
        self.assertEqual(ident["numeroFacturaAfectada"], str(inv.sequence_number))

    def test_33_get_document_identification_credit_note(self):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        credit = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            move_type="out_refund",
            reversed_entry_id=inv,
        )
        ident = self.env['tfhka.document.service']._prepare_identification(credit, "02", "124", "")
        self.assertEqual(ident["numeroFacturaAfectada"], str(inv.sequence_number))

    def test_34_get_document_identification_no_invoice_date(self):
        inv = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.journal.id,
            "currency_id": self.currency_usd.id,
            "foreign_currency_id": self.currency_vef.id,
            "foreign_rate": 38,
            "foreign_inverse_rate": 38,
            "manually_set_rate": True,
            "invoice_line_ids": [(0, 0, {
                "product_id": self.product.id,
                "quantity": 1,
                "price_unit": 1,
                "account_id": self.acc_income.id,
                "tax_ids": [(6, 0, [self.tax_iva16.id])],
            })],
        })
        with self.assertRaises(UserError):
            self.env['tfhka.document.service']._prepare_identification(inv, "01", "125", "")

    def test_35_get_buyer_numeric_vat(self):
        partner = self.env['res.partner'].create({
            'name': 'Cliente Numérico',
            'vat': '12345678',
            'country_id': self.env.ref('base.ve').id,
            'phone': '04141234567',
            'email': 'test@test.com',
            'street': 'Calle',
        })
        invoice = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": partner.id,
            "journal_id": self.journal.id,
            "currency_id": self.currency_usd.id,
            "foreign_currency_id": self.currency_vef.id,
            "foreign_rate": 38,
            "foreign_inverse_rate": 38,
            "manually_set_rate": True,
            "invoice_line_ids": [(0, 0, {
                "product_id": self.product.id,
                "quantity": 1,
                "price_unit": 1,
                "account_id": self.acc_income.id,
                "tax_ids": [(6, 0, [self.tax_iva16.id])],
            })],
        })
        buyer = self.env['tfhka.document.service']._get_fiscal_party(invoice)
        self.assertTrue(buyer)
        self.assertEqual(buyer["numeroIdentificacion"], "12345678")

    def test_36_get_buyer_prefix_vat(self):
        partner = self.env['res.partner'].create({
            'name': 'Cliente Prefijo',
            'vat': 'V12345678',
            'prefix_vat': 'V',
            'country_id': self.env.ref('base.ve').id,
            'phone': '04141234567',
            'email': 'test@test.com',
            'street': 'Calle',
        })
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        invoice.partner_id = partner
        buyer = self.env['tfhka.document.service']._get_fiscal_party(invoice)
        self.assertEqual(buyer["tipoIdentificacion"], "V")

    def test_39_get_last_document_number_zero(self):
        with patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request') as mock_call:
            mock_call.return_value = 0
            invoice = self._create_invoice(
                products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
            )
            result = self.env['tfhka.api.client'].get_last_document_number(invoice.company_id, "01", "")
            self.assertEqual(result, 0)

    def test_40_get_payment_methods_with_payment(self):
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}]
        )
        pay = self._create_payment(amount=100)
        invoice._compute_tax_totals()
        # Forzar widget de pagos
        methods = self.env['tfhka.document.service']._prepare_payments(invoice)
        self.assertTrue(methods or methods is False)

    def test_41_compute_invisible_check_credit_note(self):
        # Complemento negativo de test_155: con la factura de origen SIN
        # digitalizar, el boton de NC digital sigue visible. Necesita diario
        # digital, si no el compute corta antes y la assertion no prueba nada.
        self.journal.digital_invoice = True
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        credit = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            move_type="out_refund",
            reversed_entry_id=inv,
        )
        credit._compute_invisible_check()
        self.assertTrue(credit.show_digital_credit_note)

    def test_42_compute_invisible_check_debit_note(self):
        # Complemento negativo de test_156: con la factura de origen SIN
        # digitalizar, el boton de ND digital sigue visible.
        self.journal.digital_invoice = True
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        debit = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            debit_origin_id=inv,
        )
        debit._compute_invisible_check()
        self.assertTrue(debit.show_digital_debit_note)

    def test_43_get_document_identification_due_date_equal(self):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        inv.invoice_date_due = inv.invoice_date
        ident = self.env['tfhka.document.service']._prepare_identification(inv, "01", "126", "")
        self.assertEqual(ident["fechaVencimiento"], ident["fechaEmision"])

    def test_44_get_document_identification_ref_with_comma(self):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            ref="Motivo, detalle adicional"
        )
        debit = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            debit_origin_id=inv,
            ref="Motivo, detalle adicional",
        )
        ident = self.env['tfhka.document.service']._prepare_identification(debit, "03", "127", "")
        self.assertEqual(ident["comentarioFacturaAfectada"], "detalle adicional")

    def test_45_generate_document_digital_no_document_type(self):
        inv = self.env["account.move"].create({
            "move_type": "out_refund",
            "partner_id": self.partner.id,
            "journal_id": self.journal.id,
            "currency_id": self.currency_usd.id,
            "foreign_currency_id": self.currency_vef.id,
            "foreign_rate": 38,
            "foreign_inverse_rate": 38,
            "manually_set_rate": True,
            "invoice_line_ids": [(0, 0, {
                "product_id": self.product.id,
                "quantity": 1,
                "price_unit": 1,
                "account_id": self.acc_income.id,
                "tax_ids": [(6, 0, [self.tax_iva16.id])],
            })],
        })
        res = inv.generate_document_digital()
        self.assertIsNone(res)

    def test_47_get_payment(self):
        pay = self._create_payment()
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        result = self.env['tfhka.document.service']._get_payment(pay.id)
        self.assertTrue(result)

    def test_48_build_payment_info_ves(self):
        pay = self._create_payment()
        # Forzar que el pago use moneda VEF
        pay.currency_id = self.env.ref("base.VEF")
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        info = self.env['tfhka.document.service']._build_payment_info(invoice, pay)
        self.assertEqual(info["moneda"], "VES")

    def test_49_get_item_details_with_discount(self):
        prod = self.env['product.product'].create({
            'name': 'Prod Descuento',
            'type': 'service',
            'list_price': 100,
        })
        invoice = self._create_invoice(
            products=[{"product_id": prod.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}]
        )
        invoice.invoice_line_ids[0].discount = 10
        details = self.env['tfhka.document.service']._prepare_detail_lines(invoice)
        self.assertTrue(float(details[0]["descuentoMonto"]) > 0)

    def test_50_compute_invisible_check_draft(self):
        # Diario digital a proposito: asi el unico motivo por el que los flags
        # quedan en True es que la factura esta en borrador.
        self.journal.digital_invoice = True
        inv = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.journal.id,
            "currency_id": self.currency_usd.id,
            "foreign_currency_id": self.currency_vef.id,
            "foreign_rate": 38,
            "foreign_inverse_rate": 38,
            "manually_set_rate": True,
            "invoice_line_ids": [(0, 0, {
                "product_id": self.product.id,
                "quantity": 1,
                "price_unit": 1,
                "account_id": self.acc_income.id,
                "tax_ids": [(6, 0, [self.tax_iva16.id])],
            })],
        })
        inv._compute_invisible_check()
        self.assertTrue(inv.show_digital_invoice)

    def test_51_compute_invisible_check_company_disabled(self):
        # Diario digital a proposito: asi el discriminante es el flag de
        # compania y no el cortocircuito por diario.
        self.journal.digital_invoice = True
        self.company.invoice_digital_tfhka = False
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        inv._compute_invisible_check()
        self.assertTrue(inv.show_digital_invoice)

    # test_52 y test_53 eran copias textuales de test_41 y test_42.
    # test_54 afirmaba lo contrario del comportamiento real: con la ND posteada
    # en diario digital y la factura de origen ya digitalizada,
    # show_digital_debit_note queda en False. Ese caso ya lo cubre test_156.

    def test_55_get_totals_too_many_payments(self):
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}]
        )
        invoice.show_payment_box = True
        with patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_document_service.TfhkaDocumentService._prepare_payments', return_value=[{"forma": "01"}] * 6):
            with self.assertRaises(UserError):
                self.env['tfhka.document.service']._prepare_totals(invoice)

    def test_56_get_totals_payment_without_forma(self):
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}]
        )
        invoice.show_payment_box = True
        with patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_document_service.TfhkaDocumentService._prepare_payments', return_value=[{"forma": ""}]):
            with self.assertRaises(ValidationError):
                self.env['tfhka.document.service']._prepare_totals(invoice)

    def test_57_get_payment_methods_with_widget(self):
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}]
        )
        pay = self._create_payment(amount=100)
        # Simular widget de pagos
        invoice.invoice_payments_widget = {"content": [{"account_payment_id": pay.id}]}
        methods = self.env['tfhka.document.service']._prepare_payments(invoice)
        self.assertTrue(methods)

    def test_58_get_payment_methods_exception(self):
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}]
        )
        invoice.invoice_payments_widget = None
        methods = self.env['tfhka.document.service']._prepare_payments(invoice)
        self.assertFalse(methods)

    def test_59_get_document_identification_debit_origin(self):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        debit = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            debit_origin_id=inv,
        )
        ident = self.env['tfhka.document.service']._prepare_identification(debit, "03", "128", "")
        self.assertEqual(ident["numeroFacturaAfectada"], str(inv.sequence_number))
        self.assertEqual(ident["fechaFacturaAfectada"], inv.invoice_date.strftime("%d/%m/%Y"))

    def test_60_get_document_identification_reversed(self):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        credit = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            move_type="out_refund",
            reversed_entry_id=inv,
        )
        ident = self.env['tfhka.document.service']._prepare_identification(credit, "02", "129", "")
        self.assertEqual(ident["numeroFacturaAfectada"], str(inv.sequence_number))
        self.assertEqual(ident["fechaFacturaAfectada"], inv.invoice_date.strftime("%d/%m/%Y"))

    def test_61_get_document_identification_no_due_date(self):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        inv.invoice_date_due = False
        ident = self.env['tfhka.document.service']._prepare_identification(inv, "01", "130", "")
        self.assertEqual(ident["fechaVencimiento"], ident["fechaEmision"])

    def test_62_generate_document_digital_company_disabled(self):
        self.company.write({"invoice_digital_tfhka": False})
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        res = inv.generate_document_digital()
        self.assertIsNone(res)

    def test_63_tfhka_get_document_type_and_series(self):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        doc_type, series = inv._tfhka_get_document_type_and_series()
        self.assertEqual(doc_type, "01")
        self.assertEqual(series, "")

    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request')
    def test_64_generate_document_data_sequence_update_error(self, mock_call):
        mock_call.return_value = {
            "codigo": "200",
            "resultado": {"numeroControl": "00-00000001"}
        }
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        from odoo.addons.account.models.account_journal import AccountJournal
        with patch.object(AccountJournal, 'write', side_effect=Exception("fail")):
            self.env['tfhka.document.service'].generate_document_data(inv, "123", "01", "")
        self.assertTrue(inv.is_digitalized)

    def test_130_payment_box_gate_off(self):
        # Sin "mostrar cuadro de pago" el bloque formasPago NO se adjunta.
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}]
        )
        invoice.show_payment_box = False
        totals, _foreign = self.env['tfhka.document.service']._prepare_totals(invoice)
        self.assertNotIn("formasPago", totals)

    def test_131_group_system_implies_tfhka_admin(self):
        # El guard custom de desinstalacion (ir_module_module.py,
        # _check_tfhka_uninstall_rights) se elimino por redundante: el core
        # ya exige is_admin() (implica group_erp_manager) en
        # button_uninstall/button_immediate_uninstall, y ir.model.access.csv
        # solo da acceso CRUD sobre ir.module.module a base.group_system --
        # por lo que en la practica solo un group_system puede completar la
        # desinstalacion. Este test protege la premisa de la que depende esa
        # conclusion: si el implied_ids de data/groups.xml llegara a
        # quitarse, el guard custom volveria a ser necesario.
        system_group = self.env.ref('base.group_system')
        admin_group = self.env.ref('l10n_ve_invoice_digital.group_l10n_ve_invoice_digital_admin')
        self.assertIn(admin_group, system_group.implied_ids)

    def test_65_is_eligible_for_tfhka_company_disabled(self):
        self.company.write({"invoice_digital_tfhka": False})
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        self.assertFalse(inv._is_eligible_for_tfhka())

    def test_66_tfhka_get_document_type_credit_note(self):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        credit = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            move_type="out_refund",
            reversed_entry_id=inv,
        )
        doc_type, series = credit._tfhka_get_document_type_and_series()
        self.assertEqual(doc_type, "02")
        self.assertEqual(series, "")

    def test_67_generate_document_digital_non_numeric_last_number(self):
        # El foco es el manejo de un ultimo numero no numerico; se desactiva la
        # validacion de secuencia para no mezclar ese chequeo con este caso.
        self.company.sequence_validation_tfhka = False
        with patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient.get_last_document_number', return_value="abc"):
            with patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient.query_numbering', return_value=None):
                with patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request') as mock_call:
                    mock_call.return_value = {
                        "codigo": "200",
                        "resultado": {"numeroControl": "00-00000001"}
                    }
                    inv = self._create_invoice(
                        products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
                    )
                    inv.generate_document_digital()
                    self.assertTrue(inv.is_digitalized)

    def test_68_get_seller_with_seller_id(self):
        if "seller_id" not in self.env["account.move"]._fields:
            self.skipTest("seller_id field not installed")
        user = self.env["res.users"].create({
            "name": "Vendedor Test",
            "login": "vendedor_test",
        })
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        inv.seller_id = user.partner_id
        seller = self.env['tfhka.document.service']._get_seller(inv)
        self.assertTrue(seller)
        self.assertEqual(seller["nombre"], "Vendedor Test")

    def test_69_get_totals_vef(self):
        vef = self.env.ref("base.VEF")
        self._force_company_currency(self.company, vef)
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            currency_id=vef.id,
            foreign_currency_id=self.currency_usd.id,
        )
        totals, foreign = self.env['tfhka.document.service']._prepare_totals(inv)
        self.assertIn("montoGravadoTotal", totals)
        # Sin bimoneda, no hay una segunda moneda real que reportar. Antes
        # salía un dict solo porque foreign_rate viene poblado por defecto
        # (bug corregido: ver criterio en _prepare_totals).
        self.assertFalse(foreign)

    def test_69b_get_totals_vef_multi_currency_triggers_foreign_totals(self):
        # Con bimoneda activa (multi_currency_invoice) sí debe adjuntarse
        # 'totalesOtraMoneda', incluso con foreign_rate en 0: la señal es el
        # flag, no la tasa.
        vef = self.env.ref("base.VEF")
        self._force_company_currency(self.company, vef)
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            currency_id=vef.id,
            foreign_currency_id=self.currency_usd.id,
            foreign_rate=0,
            foreign_inverse_rate=0,
        )
        inv.multi_currency_invoice = True
        totals, foreign = self.env['tfhka.document.service']._prepare_totals(inv)
        self.assertIn("montoGravadoTotal", totals)
        self.assertTrue(isinstance(foreign, dict))

    def test_70_get_tax_subtotals_vef(self):
        vef = self.env.ref("base.VEF")
        self._force_company_currency(self.company, vef)
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            currency_id=vef.id,
            foreign_currency_id=self.currency_usd.id,
        )
        result = self.env['tfhka.document.service']._prepare_tax_subtotals(inv, "VEF")
        self.assertTrue(isinstance(result, tuple))
        self.assertTrue(isinstance(result[0], list))

    def test_71_get_item_details_vef(self):
        vef = self.env.ref("base.VEF")
        self._force_company_currency(self.company, vef)
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            currency_id=vef.id,
            foreign_currency_id=self.currency_usd.id,
        )
        details = self.env['tfhka.document.service']._prepare_detail_lines(inv)
        self.assertTrue(len(details) > 0)
        self.assertEqual(details[0]["indicadorBienoServicio"], "2")

    def test_72_get_document_identification_no_affected_invoice(self):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        ident = self.env['tfhka.document.service']._prepare_identification(inv, "01", "131", "")
        self.assertEqual(ident["numeroFacturaAfectada"], "")
        self.assertEqual(ident["fechaFacturaAfectada"], "")
        self.assertEqual(ident["montoFacturaAfectada"], "")

    def test_73_compute_invisible_check_non_digital_journal(self):
        # Caso negativo explicito: con el diario NO digital los tres flags
        # quedan en True aunque la factura este posteada y sin digitalizar.
        # El caso complementario (diario digital) lo cubre test_154.
        self.journal.digital_invoice = False
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        inv._compute_invisible_check()
        self.assertTrue(inv.show_digital_invoice)

    def test_76_get_payment_methods_with_widget_no_content(self):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}]
        )
        inv.invoice_payments_widget = {"content": []}
        methods = self.env['tfhka.document.service']._prepare_payments(inv)
        self.assertFalse(methods)

    def test_77_get_buyer_missing_prefix_vat_numeric(self):
        partner = self.env['res.partner'].create({
            'name': 'Cliente Numérico Sin Prefijo',
            'vat': '12345679',
            'country_id': self.env.ref('base.ve').id,
            'phone': '04141234567',
            'email': 'test@test.com',
            'street': 'Calle',
        })
        inv = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": partner.id,
            "journal_id": self.journal.id,
            "currency_id": self.currency_usd.id,
            "foreign_currency_id": self.currency_vef.id,
            "foreign_rate": 38,
            "foreign_inverse_rate": 38,
            "manually_set_rate": True,
            "invoice_line_ids": [(0, 0, {
                "product_id": self.product.id,
                "quantity": 1,
                "price_unit": 1,
                "account_id": self.acc_income.id,
                "tax_ids": [(6, 0, [self.tax_iva16.id])],
            })],
        })
        buyer = self.env['tfhka.document.service']._get_fiscal_party(inv)
        # prefix_vat default in l10n_ve_contact is 'V'
        self.assertEqual(buyer["tipoIdentificacion"], "V")

    def test_79_tfhka_validate_mixed_invoicing_disabled(self):
        self.company.mix_invoicing_tfhka = False
        self.journal.digital_invoice = False
        inv = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.journal.id,
            "currency_id": self.currency_usd.id,
            "invoice_line_ids": [(0, 0, {
                "product_id": self.product.id,
                "quantity": 1,
                "price_unit": 1,
                "account_id": self.acc_income.id,
                "tax_ids": [(5, 0, 0)],
            })],
        })
        with self.assertRaises(ValidationError):
            inv._tfhka_validate_mixed_invoicing()

    def test_80_tfhka_get_document_type_and_series_no_prefix(self):
        self.company.group_sales_invoicing_series = True
        seq = self.env['ir.sequence'].create({
            'name': 'Serie Sin Prefix',
            'code': 'account.move',
            'padding': 4,
        })
        self.journal.write({
            'series_correlative_sequence_id': seq.id,
            'sequence_id': seq.id,
        })
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        with self.assertRaises(UserError):
            inv._tfhka_get_document_type_and_series()

    def test_83_call_tfhka_api_request_exception(self):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        with patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.requests.post') as mock_post:
            mock_post.side_effect = requests.exceptions.RequestException("Connection error")
            with self.assertRaises(UserError):
                self.env['tfhka.api.client']._request(inv.company_id, "emision", {})

    def test_87_get_tax_subtotals_vef_no_taxes(self):
        vef = self.env.ref("base.VEF")
        self._force_company_currency(self.company, vef)
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": []}],
            currency_id=vef.id,
            foreign_currency_id=self.currency_usd.id,
            post_context={"move_action_post_alert": True},
        )
        result = self.env['tfhka.document.service']._prepare_tax_subtotals(inv, "VEF")
        self.assertEqual(result, ([], []))

    def test_88_get_tax_subtotals_no_vef_no_taxes(self):
        inv = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.journal.id,
            "currency_id": self.currency_usd.id,
            "foreign_currency_id": self.currency_vef.id,
            "foreign_rate": 38,
            "foreign_inverse_rate": 38,
            "manually_set_rate": True,
            "invoice_line_ids": [(0, 0, {
                "product_id": self.product.id,
                "quantity": 1,
                "price_unit": 1,
                "account_id": self.acc_income.id,
                "tax_ids": [(5, 0, 0)],
            })],
        })
        inv.with_context(move_action_post_alert=True).action_post()
        result = self.env['tfhka.document.service']._prepare_tax_subtotals(inv, "USD")
        self.assertEqual(result, ([], []))

    def test_89_get_payment_type_empty(self):
        result = self.env['tfhka.document.service']._get_payment_type(self.env['account.move'].browse([]))
        self.assertIsNone(result)

    def test_91_get_buyer_no_partner(self):
        inv = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": False,
            "journal_id": self.journal.id,
            "currency_id": self.currency_usd.id,
            "invoice_line_ids": [(0, 0, {
                "product_id": self.product.id,
                "quantity": 1,
                "price_unit": 1,
                "account_id": self.acc_income.id,
                "tax_ids": [(5, 0, 0)],
            })],
        })
        result = self.env['tfhka.document.service']._get_fiscal_party(inv)
        self.assertIsNone(result)

    def test_92_get_payment_methods_invalid_payment(self):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}]
        )
        inv.invoice_payments_widget = {"content": [{"account_payment_id": 99999}]}
        methods = self.env['tfhka.document.service']._prepare_payments(inv)
        self.assertFalse(methods)

    def test_96_tfhka_validate_mixed_invoicing_enabled(self):
        self.company.mix_invoicing_tfhka = True
        self.journal.digital_invoice = False
        inv = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.journal.id,
            "currency_id": self.currency_usd.id,
            "invoice_line_ids": [(0, 0, {
                "product_id": self.product.id,
                "quantity": 1,
                "price_unit": 1,
                "account_id": self.acc_income.id,
                "tax_ids": [(5, 0, 0)],
            })],
        })
        inv._tfhka_validate_mixed_invoicing()

    def test_98_tfhka_get_document_type_credit_note_no_reversed(self):
        credit = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            move_type="out_refund",
        )
        doc_type, series = credit._tfhka_get_document_type_and_series()
        self.assertEqual(doc_type, "")
        self.assertEqual(series, "")

    def test_99_tfhka_get_document_type_and_series_with_prefix(self):
        self.company.group_sales_invoicing_series = True
        seq = self.env['ir.sequence'].create({
            'name': 'Serie Con Prefix',
            'code': 'account.move',
            'prefix': 'INV-',
            'padding': 4,
        })
        self.journal.write({
            'series_correlative_sequence_id': seq.id,
            'sequence_id': seq.id,
        })
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        doc_type, series = inv._tfhka_get_document_type_and_series()
        self.assertEqual(series, "INV")

    def test_100_get_buyer_empty_prefix_vat(self):
        partner = self.env['res.partner'].create({
            'name': 'Cliente Sin Prefijo',
            'vat': 'J12345679',
            'prefix_vat': '',
            'country_id': self.env.ref('base.ve').id,
            'phone': '04141234567',
            'email': 'test@test.com',
            'street': 'Calle',
        })
        inv = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": partner.id,
            "journal_id": self.journal.id,
            "currency_id": self.currency_usd.id,
            "invoice_line_ids": [(0, 0, {
                "product_id": self.product.id,
                "quantity": 1,
                "price_unit": 1,
                "account_id": self.acc_income.id,
                "tax_ids": [(5, 0, 0)],
            })],
        })
        buyer = self.env['tfhka.document.service']._get_fiscal_party(inv)
        self.assertEqual(buyer["tipoIdentificacion"], "J")





    def test_105_call_tfhka_api_request_exception(self):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        with patch('requests.post') as mock_post:
            mock_post.side_effect = requests.exceptions.RequestException("Connection error")
            with self.assertRaises(UserError):
                self.env['tfhka.api.client']._request(inv.company_id, "emision", {})




    def test_109_get_document_identification_empty_recordset(self):
        result = self.env['tfhka.document.service']._prepare_identification(self.env['account.move'].browse([]), "01", "1", "")
        self.assertIsNone(result)






    # test_115 era una copia textual de test_87.

    def test_120_is_eligible_for_tfhka_wrong_move_type(self):
        misc_journal = self.env['account.journal'].create({
            'name': 'Miscelaneos Elegibilidad',
            'code': 'MSCE',
            'type': 'general',
            'company_id': self.company.id,
            'digital_invoice': True,
        })
        entry = self.env['account.move'].create({
            'move_type': 'entry',
            'journal_id': misc_journal.id,
            'date': fields.Date.context_today(self.env.user),
        })
        self.assertFalse(entry._is_eligible_for_tfhka())

        self.journal.digital_invoice = True
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        self.assertTrue(inv._is_eligible_for_tfhka())

    def test_121_tfhka_validate_mixed_invoicing_non_out_move_type(self):
        self.company.mix_invoicing_tfhka = False
        misc_journal = self.env['account.journal'].create({
            'name': 'Miscelaneos Mixto',
            'code': 'MSCM',
            'type': 'general',
            'company_id': self.company.id,
            'digital_invoice': False,
        })
        entry = self.env['account.move'].create({
            'move_type': 'entry',
            'journal_id': misc_journal.id,
            'date': fields.Date.context_today(self.env.user),
        })
        entry._tfhka_validate_mixed_invoicing()

    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request')
    def test_122_query_numbering_skips_non_matching_series(self, mock_call):
        mock_call.return_value = {
            "numeraciones": [
                {"serie": "B", "hasta": "100", "correlativo": "1"},
                {"serie": "NO APLICA", "hasta": "100000", "correlativo": "1"},
            ],
            "codigo": "200",
        }
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        self.env['tfhka.api.client'].query_numbering(inv.company_id, series="")

    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request')
    def test_123_query_numbering_no_series_configured_raises(self, mock_call):
        mock_call.return_value = {"numeraciones": [], "codigo": "200"}
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        with self.assertRaises(UserError):
            self.env['tfhka.api.client'].query_numbering(inv.company_id, series="X")

    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.requests.post')
    def test_124_call_tfhka_api_codigo_203_ultimo_documento(self, mock_post):
        self.company.write({"url_tfhka": "https://api.tfhka.com", "token_auth_tfhka": "token_fake"})
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"codigo": "203", "validaciones": ["no existe numeracion"]}
        mock_post.return_value = mock_resp
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        result = self.env['tfhka.api.client']._request(inv.company_id, "ultimo_documento", {})
        self.assertEqual(result, 0)

    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.requests.post')
    def test_125_call_tfhka_api_connection_error(self, mock_post):
        self.company.write({"url_tfhka": "https://api.tfhka.com", "token_auth_tfhka": "token_fake"})
        mock_post.side_effect = requests.exceptions.ConnectionError("Connection error")
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        with self.assertRaises(UserError):
            self.env['tfhka.api.client']._request(inv.company_id, "emision", {})

    def test_140_multi_currency_auto_locks_with_usd_payment(self):
        # Con show_payment_box activo y un pago en USD conciliado, el
        # multi-moneda debe activarse solo y quedar bloqueado.
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}]
        )
        invoice.show_payment_box = True
        pay = self._create_payment(amount=100, currency=self.currency_usd)
        invoice.invoice_payments_widget = {"content": [{"account_payment_id": pay.id}]}
        invoice._compute_multi_currency_invoice_lock()
        self.assertTrue(invoice.multi_currency_invoice_lock)
        self.assertTrue(invoice.multi_currency_invoice)

    def test_141_multi_currency_not_locked_without_payment_box(self):
        # Sin show_payment_box, un pago en USD no debe forzar el multi-moneda.
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}]
        )
        invoice.show_payment_box = False
        pay = self._create_payment(amount=100, currency=self.currency_usd)
        invoice.invoice_payments_widget = {"content": [{"account_payment_id": pay.id}]}
        invoice._compute_multi_currency_invoice_lock()
        self.assertFalse(invoice.multi_currency_invoice_lock)
        self.assertFalse(invoice.multi_currency_invoice)

    def test_142_cannot_disable_multi_currency_when_locked(self):
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}]
        )
        invoice.show_payment_box = True
        pay = self._create_payment(amount=100, currency=self.currency_usd)
        invoice.invoice_payments_widget = {"content": [{"account_payment_id": pay.id}]}
        invoice._compute_multi_currency_invoice_lock()
        with self.assertRaises(ValidationError):
            invoice.multi_currency_invoice = False

    # ------------------------------------------------------------------
    # Cobertura adicional: account_move.py (write branches, fecha, compute)
    # ------------------------------------------------------------------

    def test_150_write_multi_currency_false_without_lock_no_raise(self):
        # Sin pago USD conciliado, desactivar multi_currency_invoice no debe fallar
        # (recorre el for sin entrar al raise: cubre 28->36 y 29->28).
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        invoice.show_payment_box = False
        invoice.write({'multi_currency_invoice': False})
        self.assertFalse(invoice.multi_currency_invoice)

    def test_151_validate_invoice_date_earlier_than_last_digitalized(self):
        # action_post() sin contexto queda interceptado por el wizard de
        # alerta de l10n_ve_accountant (devuelve la accion del wizard en vez
        # de contabilizar); hay que pasar move_action_post_alert=True para
        # que la factura llegue realmente a "posted".
        self.journal.digital_invoice = True
        inv1 = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            post_context={"move_action_post_alert": True},
        )
        inv1.is_digitalized = True
        inv2 = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.journal.id,
            "currency_id": self.currency_usd.id,
            "foreign_currency_id": self.currency_vef.id,
            "foreign_rate": 38,
            "foreign_inverse_rate": 38,
            "manually_set_rate": True,
            "invoice_date": fields.Date.context_today(self.env.user) - timedelta(days=3),
            "invoice_line_ids": [(0, 0, {
                "product_id": self.product.id,
                "quantity": 1,
                "price_unit": 1,
                "account_id": self.acc_income.id,
                "tax_ids": [(6, 0, [self.tax_iva16.id])],
            })],
        })
        with self.assertRaises(ValidationError):
            inv2.with_context(move_action_post_alert=True).action_post()

    def test_152_multi_currency_enabled_compute(self):
        self.company.multi_currency_invoice_tfhka = True
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        inv._compute_multi_currency_enabled()
        self.assertTrue(inv.multi_currency_enabled)

    def test_153_has_usd_reconciled_payment_no_content(self):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        inv.invoice_payments_widget = False
        self.assertFalse(inv._has_usd_reconciled_payment())

    def test_154_compute_invisible_check_digital_journal_plain_invoice(self):
        # action_post() sin contexto queda interceptado por el wizard de
        # alerta de l10n_ve_accountant; hace falta move_action_post_alert=True
        # para que la factura llegue a "posted".
        self.journal.digital_invoice = True
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            post_context={"move_action_post_alert": True},
        )
        inv._compute_invisible_check()
        self.assertFalse(inv.show_digital_invoice)
        self.assertTrue(inv.show_digital_debit_note)
        self.assertTrue(inv.show_digital_credit_note)

    def test_155_compute_invisible_check_digital_journal_credit_note(self):
        self.journal.digital_invoice = True
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            post_context={"move_action_post_alert": True},
        )
        inv.is_digitalized = True
        credit = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            move_type="out_refund",
            reversed_entry_id=inv,
            post_context={"move_action_post_alert": True},
        )
        credit._compute_invisible_check()
        self.assertFalse(credit.show_digital_credit_note)

    def test_156_compute_invisible_check_digital_journal_debit_note(self):
        self.journal.digital_invoice = True
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            post_context={"move_action_post_alert": True},
        )
        inv.is_digitalized = True
        debit = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            debit_origin_id=inv,
            post_context={"move_action_post_alert": True},
        )
        debit._compute_invisible_check()
        self.assertFalse(debit.show_digital_debit_note)

    # ------------------------------------------------------------------
    # Cobertura adicional: tfhka_client.py
    # ------------------------------------------------------------------

    @patch('requests.post')
    def test_161_call_tfhka_api_401_still_failing_after_retry(self, mock_post):
        self.company.write({
            "username_tfhka": "u",
            "password_tfhka": "p",
            "url_tfhka": "https://api.tfhka.com",
            "token_auth_tfhka": "old",
            "invoice_digital_tfhka": True,
            "sequence_validation_tfhka": True,
        })

        def side_effect(url, *args, **kwargs):
            resp = MagicMock()
            if "/Autenticacion" in url:
                resp.status_code = 200
                resp.json.return_value = {
                    "codigo": 200,
                    "mensaje": "OK",
                    "token": "still_bad",
                    "expiracion": "2025-12-31T23:59:59",
                }
            else:
                resp.status_code = 401
                resp.text = "Unauthorized"
            return resp

        mock_post.side_effect = side_effect
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        with self.assertRaises(UserError):
            self.env['tfhka.api.client']._request(invoice.company_id, "emision", {})

    def test_162_query_numbering_falsy_response(self):
        with patch(
            'odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request',
            return_value=None,
        ):
            invoice = self._create_invoice(
                products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
            )
            result = self.env['tfhka.api.client'].query_numbering(invoice.company_id, "")
            self.assertIsNone(result)

    # ------------------------------------------------------------------
    # Cobertura adicional: tfhka_document_service.py
    # ------------------------------------------------------------------

    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    def test_163_send_document_credit_note_document_type_and_sequence_sync(self, mock_call):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        self.journal.refund_sequence_id.number_next_actual = 9
        credit = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            move_type="out_refund",
            reversed_entry_id=inv,
        )
        credit.generate_document_digital()
        self.assertTrue(credit.is_digitalized)
        self.assertTrue(credit.name.endswith("00000002"))

    def test_164_send_document_last_number_non_numeric_fallback(self):
        with patch(
            'odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient.get_last_document_number',
            return_value="abc",
        ):
            with patch(
                'odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient.query_numbering',
                return_value=None,
            ):
                with patch(
                    'odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request'
                ) as mock_call:
                    mock_call.return_value = {
                        "codigo": "200",
                        "resultado": {"numeroControl": "00-00000001"},
                    }
                    inv = self._create_invoice(
                        products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
                    )
                    inv.generate_document_digital()
                    self.assertTrue(inv.is_digitalized)

    @patch(
        'odoo.addons.l10n_ve_invoice_digital.services.tfhka_document_service.TfhkaDocumentService'
        '._prepare_additional_information',
        return_value=[{"campo": "x", "valor": "y"}],
    )
    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request')
    def test_165_generate_document_data_additional_info(self, mock_call, mock_extra):
        mock_call.return_value = {"codigo": "200", "resultado": {"numeroControl": "00-00000001"}}
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        self.env['tfhka.document.service'].generate_document_data(inv, "140", "01", "")
        self.assertTrue(inv.is_digitalized)

    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request')
    def test_166_generate_document_data_with_seller(self, mock_call):
        mock_call.return_value = {"codigo": "200", "resultado": {"numeroControl": "00-00000001"}}
        if "seller_id" not in self.env["account.move"]._fields:
            self.skipTest("seller_id field not installed")
        user = self.env["res.users"].create({"name": "Vendedor Test 2", "login": "vendedor_test_2"})
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        inv.seller_id = user.partner_id
        self.env['tfhka.document.service'].generate_document_data(inv, "141", "01", "")
        self.assertTrue(inv.is_digitalized)

    def test_167_generate_document_data_falsy_response_no_register(self):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        with patch(
            'odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient.emit',
            return_value=None,
        ):
            result = self.env['tfhka.document.service'].generate_document_data(inv, "142", "01", "")
        self.assertIsNone(result)
        self.assertFalse(inv.is_digitalized)

    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request')
    def test_168_generate_document_data_no_foreign_totals(self, mock_call):
        mock_call.return_value = {"codigo": "200", "resultado": {"numeroControl": "00-00000001"}}
        self._force_company_currency(self.company, self.currency_vef)
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            currency_id=self.currency_vef.id,
            foreign_currency_id=self.currency_usd.id,
            foreign_rate=0,
            foreign_inverse_rate=0,
        )
        self.env['tfhka.document.service'].generate_document_data(inv, "143", "01", "")
        self.assertTrue(inv.is_digitalized)
        payload = mock_call.call_args[0][2]
        self.assertNotIn("totalesOtraMoneda", payload["documentoElectronico"]["encabezado"])

    def test_169_prepare_identification_series_and_vef_amounts(self):
        self._force_company_currency(self.company, self.currency_vef)
        control_seq = self.env['ir.sequence'].create({
            'name': 'Control Serie VEF',
            'code': 'series.invoice.correlative',
            'padding': 5,
        })
        serie_seq = self.env['ir.sequence'].create({
            'name': 'Secuencia Serie VEF',
            'prefix': 'B-',
            'padding': 8,
            'number_next_actual': 2,
        })
        self.company.group_sales_invoicing_series = True
        self.journal.write({
            'series_correlative_sequence_id': control_seq.id,
            'sequence_id': serie_seq.id,
        })
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            currency_id=self.currency_vef.id,
            foreign_currency_id=self.currency_usd.id,
        )
        debit = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            debit_origin_id=inv,
            currency_id=self.currency_vef.id,
            foreign_currency_id=self.currency_usd.id,
        )
        credit = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            move_type="out_refund",
            reversed_entry_id=inv,
            currency_id=self.currency_vef.id,
            foreign_currency_id=self.currency_usd.id,
        )
        ident_debit = self.env['tfhka.document.service']._prepare_identification(debit, "03", "144", "B")
        self.assertTrue(ident_debit["serieFacturaAfectada"])
        self.assertEqual(ident_debit["montoFacturaAfectada"], str(round(inv.amount_total, 2)))

        ident_credit = self.env['tfhka.document.service']._prepare_identification(credit, "02", "145", "B")
        self.assertTrue(ident_credit["serieFacturaAfectada"])
        self.assertEqual(ident_credit["montoFacturaAfectada"], str(round(inv.amount_total, 2)))

    def test_170_prepare_identification_credit_note_ref_with_comma(self):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            ref="Motivo, detalle credito",
        )
        credit = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            move_type="out_refund",
            reversed_entry_id=inv,
            ref="Motivo, detalle credito",
        )
        ident = self.env['tfhka.document.service']._prepare_identification(credit, "02", "146", "")
        self.assertEqual(ident["comentarioFacturaAfectada"], "detalle credito")

    def test_171_prepare_identification_multi_currency_usd(self):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        inv.multi_currency_invoice = True
        inv.line_currency = 'USD'
        ident = self.env['tfhka.document.service']._prepare_identification(inv, "01", "147", "")
        self.assertEqual(ident["moneda"], "USD")

    def test_172_prepare_identification_company_currency_vef_moneda_code(self):
        self._force_company_currency(self.company, self.currency_vef)
        self.currency_vef.code_tfhka = "VES"
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            currency_id=self.currency_vef.id,
            foreign_currency_id=self.currency_usd.id,
        )
        ident = self.env['tfhka.document.service']._prepare_identification(inv, "01", "148", "")
        self.assertEqual(ident["moneda"], "VES")

    def test_173_prepare_tax_subtotals_empty_recordset(self):
        result = self.env['tfhka.document.service']._prepare_tax_subtotals(
            self.env['account.move'].browse([]), "USD"
        )
        self.assertIsNone(result)

    def test_174_prepare_tax_subtotals_local_branch_subtotal_group(self):
        # Doble de prueba (duck-typing): _prepare_tax_subtotals solo necesita
        # que cada elemento exponga `.tax_totals` y `.company_id` (esta
        # ultima para el redondeo con currency.round(), Fix 4), asi que se
        # aisla la logica de armado del payload de la capa ORM.
        fake = type("FakeTaxRecord", (), {
            "company_id": self.company,
            "tax_totals": {
                "groups_by_subtotal": {"Subtotal": [
                    {"tax_group_name": "IVA 16%", "tax_group_base_amount": 100.0, "tax_group_amount": 16.0},
                ]},
            },
        })()
        local, foreign = self.env['tfhka.document.service']._prepare_tax_subtotals([fake], "VEF")
        self.assertEqual(local[0]["codigoTotalImp"], "G")
        self.assertEqual(local[0]["baseImponibleImp"], "100.00")
        self.assertEqual(foreign, [])

    def test_175_prepare_tax_subtotals_multi_currency_branch_with_igtf(self):
        fake = type("FakeTaxRecord", (), {
            "company_id": self.company,
            "tax_totals": {
                "groups_by_subtotal": {"Subtotal": [
                    {"tax_group_name": "IVA 16%", "tax_group_base_amount": 100.0, "tax_group_amount": 16.0},
                ]},
                "groups_by_foreign_subtotal": {"Subtotal": [
                    {"tax_group_name": "IVA 8%", "tax_group_base_amount": 50.0, "tax_group_amount": 4.0},
                ]},
                "igtf": {
                    "apply_igtf": True,
                    "name": "3.0 %",
                    "igtf_base_amount": 100.0,
                    "igtf_amount": 3.0,
                    "foreign_igtf_base_amount": 200.0,
                    "foreign_igtf_amount": 6.0,
                },
            },
        })()
        local, foreign = self.env['tfhka.document.service']._prepare_tax_subtotals([fake], "VEF", multi_currency=True)
        self.assertTrue(any(t["codigoTotalImp"] == "IGTF" for t in local))
        self.assertTrue(any(t["codigoTotalImp"] == "IGTF" for t in foreign))

    def test_176_prepare_tax_subtotals_foreign_branch_with_igtf(self):
        fake = type("FakeTaxRecord", (), {
            "company_id": self.company,
            "tax_totals": {
                "groups_by_foreign_subtotal": {"Subtotal": [
                    {"tax_group_name": "IVA 16%", "tax_group_base_amount": 100.0, "tax_group_amount": 16.0},
                ]},
                "groups_by_subtotal": {"Subtotal": [
                    {"tax_group_name": "IVA 8%", "tax_group_base_amount": 50.0, "tax_group_amount": 4.0},
                ]},
                "igtf": {
                    "apply_igtf": True,
                    "name": "3.0 %",
                    "igtf_base_amount": 100.0,
                    "igtf_amount": 3.0,
                    "foreign_igtf_base_amount": 200.0,
                    "foreign_igtf_amount": 6.0,
                },
            },
        })()
        local, foreign = self.env['tfhka.document.service']._prepare_tax_subtotals([fake], "USD", multi_currency=False)
        self.assertTrue(any(t["codigoTotalImp"] == "IGTF" for t in local))
        self.assertTrue(any(t["codigoTotalImp"] == "IGTF" for t in foreign))

    def test_177_prepare_detail_lines_unsupported_tax_rate_raises(self):
        tax_group = self.env['account.tax.group'].create({'name': 'IVA Rara'})
        weird_tax = self.env['account.tax'].create({
            'name': 'IVA 5%',
            'amount': 5,
            'amount_type': 'percent',
            'type_tax_use': 'sale',
            'tax_group_id': tax_group.id,
        })
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [weird_tax.id]}]
        )
        with self.assertRaises(UserError):
            self.env['tfhka.document.service']._prepare_detail_lines(inv)

    def test_178_get_seller_empty_recordset(self):
        result = self.env['tfhka.document.service']._get_seller(self.env['account.move'].browse([]))
        self.assertIsNone(result)

    def test_179_build_payment_info_multi_currency_ves_payment(self):
        pay = self._create_payment()
        pay.currency_id = self.currency_vef
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        invoice.multi_currency_invoice = True
        invoice.line_currency = 'USD'
        info = self.env['tfhka.document.service']._build_payment_info(invoice, pay)
        self.assertEqual(info["moneda"], self.company.currency_id.code_tfhka)
        self.assertNotIn("tipoCambio", info)

    def test_180_build_payment_info_company_currency_vef(self):
        self._force_company_currency(self.company, self.currency_vef)
        self.currency_vef.code_tfhka = "VES"
        pay = self._create_payment()
        pay.currency_id = self.currency_vef
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            currency_id=self.currency_vef.id,
            foreign_currency_id=self.currency_usd.id,
        )
        info = self.env['tfhka.document.service']._build_payment_info(invoice, pay)
        self.assertEqual(info["moneda"], "VES")

    def test_181_prepare_totals_payment_box_no_payments_skips_formas_pago(self):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}]
        )
        inv.show_payment_box = True
        inv.invoice_payments_widget = None
        totals, _foreign = self.env['tfhka.document.service']._prepare_totals(inv)
        self.assertNotIn("formasPago", totals)

    def test_182_prepare_totals_payment_box_valid_payment_success(self):
        import random
        import string
        existing = self.env["payment.method.tfhka"].search([]).mapped("code")
        while True:
            code = ''.join(random.choices(string.ascii_uppercase + string.digits, k=2))
            if code not in existing:
                break
        payment_method_tfhka = self.env['payment.method.tfhka'].create({
            'code': code,
            'description': 'Efectivo Divisas',
        })
        self.bank_journal_usd.payment_method_code = payment_method_tfhka
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}]
        )
        inv.show_payment_box = True
        pay = self._create_payment(amount=100)
        inv.invoice_payments_widget = {"content": [{"account_payment_id": pay.id}]}
        totals, _foreign = self.env['tfhka.document.service']._prepare_totals(inv)
        self.assertIn("formasPago", totals)
        self.assertEqual(totals["formasPago"][0]["forma"], code)

    # ------------------------------------------------------------------
    # FacturaGuia: referencia a la guia de despacho de origen en el payload
    # ------------------------------------------------------------------

    def test_183_get_factura_guia_with_guide_number(self):
        if "guide_number" not in self.env["account.move"]._fields:
            self.skipTest("guide_number field not installed")
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        inv.guide_number = "00-00012345"
        factura_guia = self.env['tfhka.document.service']._get_dispatch_guide_reference(inv)
        self.assertEqual(factura_guia, {"TipoDocumento": "04", "NumeroDocumento": "00-00012345"})

    def test_184_get_factura_guia_without_guide_number(self):
        if "guide_number" not in self.env["account.move"]._fields:
            self.skipTest("guide_number field not installed")
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        self.assertFalse(self.env['tfhka.document.service']._get_dispatch_guide_reference(inv))

    def test_185_get_factura_guia_empty_recordset(self):
        result = self.env['tfhka.document.service']._get_dispatch_guide_reference(self.env['account.move'].browse([]))
        self.assertFalse(result)

    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    def test_186_generate_document_data_includes_factura_guia(self, mock_call):
        if "guide_number" not in self.env["account.move"]._fields:
            self.skipTest("guide_number field not installed")
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            do_post=False,
        )
        inv.guide_number = "00-00099999"
        inv.action_post()
        with patch(
            'odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient.emit',
        ) as mock_emit:
            mock_emit.return_value = {"resultado": {"numeroControl": "00-00000001"}}
            inv.generate_document_digital()
        payload = mock_emit.call_args[0][1]
        self.assertEqual(
            payload["documentoElectronico"]["FacturaGuia"],
            {"TipoDocumento": "04", "NumeroDocumento": "00-00099999"},
        )

    # ------------------------------------------------------------------
    # journal_digital_invoice: related field usado para ocultar en la vista
    # is_digitalized/show_payment_box/multi_currency_invoice cuando el
    # diario no es de facturacion digital.
    # ------------------------------------------------------------------

    def test_187_journal_digital_invoice_reflects_journal_flag(self):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            do_post=False,
        )
        self.journal.digital_invoice = True
        self.assertTrue(inv.journal_digital_invoice)
        self.journal.digital_invoice = False
        self.assertFalse(inv.journal_digital_invoice)

    # ------------------------------------------------------------------
    # Payload fiscal: el armado NO puede depender del idioma.
    #
    # Odoo arma la clave de groups_by_subtotal con
    # `tax_group.preceding_subtotal or _("Untaxed Amount")`, o sea un string
    # traducible ("Subtotal" en es_419, "Untaxed Amount" en ingles). Y el
    # nombre del grupo de impuestos tambien es traducible y renombrable por el
    # cliente. Indexar cualquiera de los dos por un literal hacia que el bloque
    # de impuestos viajara vacio a TFHKA, sin ningun error.
    # ------------------------------------------------------------------

    def _vef_invoice(self, products):
        """Factura posteada bajo compañía en VEF (moneda base del documento)."""
        vef = self.env.ref("base.VEF")
        self._force_company_currency(self.company, vef)
        return self._create_invoice(
            products=products,
            currency_id=vef.id,
            foreign_currency_id=self.currency_usd.id,
            post_context={"move_action_post_alert": True},
        )

    def test_188_tax_subtotals_not_empty_with_real_invoice(self):
        """El bloque de impuestos debe llegar armado con una factura real.

        Este es el test que detecta el bug de fondo: con la clave 'Subtotal'
        hardcodeada, en una base en ingles esto daba [] y totalIVA "0".
        """
        inv = self._vef_invoice(
            [{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}]
        )
        totals, _foreign = self.env['tfhka.document.service']._prepare_totals(inv)

        self.assertTrue(
            totals["impuestosSubtotal"],
            "impuestosSubtotal vacio: se perdieron los impuestos del documento fiscal",
        )
        self.assertEqual(len(totals["impuestosSubtotal"]), 1)
        subtotal = totals["impuestosSubtotal"][0]
        self.assertEqual(subtotal["codigoTotalImp"], "G")
        self.assertEqual(subtotal["alicuotaImp"], "16.0")
        self.assertEqual(subtotal["baseImponibleImp"], "100.00")
        self.assertEqual(subtotal["valorTotalImp"], "16.00")
        self.assertEqual(totals["totalIVA"], "16.00")

    def test_189_tax_subtotals_independent_of_subtotal_title(self):
        """Mismo payload con el titulo del subtotal en español y en ingles."""
        service = self.env['tfhka.document.service']

        def fake(title):
            return type("FakeMove", (), {
                "company_id": self.company,
                "tax_totals": {"groups_by_subtotal": {title: [{
                    "tax_group_name": "VAT 16%",
                    "tax_group_id": self.tax_group.id,
                    "tax_group_base_amount": 100.0,
                    "tax_group_amount": 16.0,
                }]}},
            })()

        es, _f1 = service._prepare_tax_subtotals([fake("Subtotal")], "VEF")
        en, _f2 = service._prepare_tax_subtotals([fake("Untaxed Amount")], "VEF")

        self.assertEqual(es, en)
        self.assertEqual(len(en), 1)
        self.assertEqual(en[0]["codigoTotalImp"], "G")
        self.assertEqual(en[0]["alicuotaImp"], "16.0")

    def test_190_tax_code_independent_of_group_name(self):
        """Renombrar el grupo de impuestos no puede cambiar el payload."""
        inv = self._vef_invoice(
            [{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}]
        )
        self.tax_group.name = "Cualquier Cosa 123"
        inv.invalidate_recordset()

        totals, _foreign = self.env['tfhka.document.service']._prepare_totals(inv)
        self.assertEqual(totals["impuestosSubtotal"][0]["codigoTotalImp"], "G")
        self.assertEqual(totals["impuestosSubtotal"][0]["alicuotaImp"], "16.0")

    def test_191_exempt_amount_with_english_group_name(self):
        """El monto exento se resuelve por alicuota, no por nombre del grupo."""
        inv = self._vef_invoice([
            {"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]},
            {"product_id": self.product.id, "price_unit": 50, "tax_ids": [self.tax_iva0.id]},
        ])
        totals, _foreign = self.env['tfhka.document.service']._prepare_totals(inv)

        self.assertEqual(totals["montoExentoTotal"], "50.00")
        self.assertEqual(totals["montoGravadoTotal"], "100.00")
        self.assertTrue(
            any(t["codigoTotalImp"] == "E" for t in totals["impuestosSubtotal"]),
            "falta la linea exenta en impuestosSubtotal",
        )

    def test_191b_exempt_amount_sums_all_exempt_groups(self):
        """montoExentoTotal debe sumar TODOS los grupos exentos, no solo el
        primero que encuentre (bug corregido: antes usaba next() y se
        quedaba con un solo grupo exento).

        Dos grupos fiscales distintos con alicuota 0 ("Exenta" e "IVA 0%"):
        el monto exento total debe sumar ambas bases, y montoGravadoTotal
        debe quedar con el resto del subtotal.
        """
        tax_group_exenta = self.env['account.tax.group'].create({'name': 'Exenta'})
        tax_exenta = self.env['account.tax'].create({
            'name': 'Exenta',
            'amount': 0,
            'amount_type': 'percent',
            'type_tax_use': 'sale',
            'tax_group_id': tax_group_exenta.id,
        })
        inv = self._vef_invoice([
            {"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]},
            {"product_id": self.product.id, "price_unit": 50, "tax_ids": [self.tax_iva0.id]},
            {"product_id": self.product.id, "price_unit": 30, "tax_ids": [tax_exenta.id]},
        ])
        totals, _foreign = self.env['tfhka.document.service']._prepare_totals(inv)

        self.assertEqual(totals["montoExentoTotal"], "80.00")
        self.assertEqual(totals["montoGravadoTotal"], "100.00")

    def test_192_unsupported_rate_raises_user_error(self):
        """Una alicuota fuera de {0, 8, 16, 31} debe dar UserError, no KeyError."""
        tax_group_12 = self.env['account.tax.group'].create({'name': 'IVA 12%'})
        tax_12 = self.env['account.tax'].create({
            'name': 'IVA 12%',
            'amount': 12,
            'amount_type': 'percent',
            'type_tax_use': 'sale',
            'tax_group_id': tax_group_12.id,
        })
        inv = self._vef_invoice(
            [{"product_id": self.product.id, "price_unit": 100, "tax_ids": [tax_12.id]}]
        )
        with self.assertRaises(UserError):
            self.env['tfhka.document.service']._prepare_tax_subtotals(inv, "VEF")

    def test_193_igtf_rate_read_from_company(self):
        """La alicuota del IGTF sale de la compañía, no del nombre "3.0 %"."""
        self.company.igtf_percentage = 2.0
        service = self.env['tfhka.document.service']

        fake = type("FakeMove", (), {
            "company_id": self.company,
            "tax_totals": {
                "groups_by_subtotal": {"Untaxed Amount": []},
                "groups_by_foreign_subtotal": {"Untaxed Amount": []},
                "igtf": {
                    "apply_igtf": True,
                    "name": "2.0 %",
                    "igtf_base_amount": 100.0,
                    "igtf_amount": 2.0,
                    "foreign_igtf_base_amount": 200.0,
                    "foreign_igtf_amount": 4.0,
                },
            },
        })()

        local, _foreign = service._prepare_tax_subtotals([fake], "USD", multi_currency=True)
        igtf_line = next(t for t in local if t["codigoTotalImp"] == "IGTF")
        self.assertEqual(igtf_line["alicuotaImp"], "2.0")

    # ------------------------------------------------------------------
    # _check_tfhka_payment_required(): modo de pago contado/credito
    # (port de binaural_unidigital._check_unidigital_payment_required)
    # ------------------------------------------------------------------

    def test_194_check_tfhka_payment_required_cash_blocks_unpaid(self):
        self.company.digitalization_with_payment_tfhka = True
        self.company.payment_mode_tfhka = "cash"
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        with self.assertRaises(ValidationError):
            invoice._check_tfhka_payment_required()

        # Las notas de credito quedan fuera de esta validacion: deben poder
        # digitalizarse aunque la factura asociada no este pagada.
        credit_note = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            move_type="out_refund",
            reversed_entry_id=invoice,
        )
        credit_note._check_tfhka_payment_required()

    def test_195_check_tfhka_payment_required_cash_allows_paid(self):
        self.company.digitalization_with_payment_tfhka = True
        self.company.payment_mode_tfhka = "cash"
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        invoice.payment_state = "paid"
        invoice._check_tfhka_payment_required()

    def test_196_check_tfhka_payment_required_cash_allows_in_payment(self):
        self.company.digitalization_with_payment_tfhka = True
        self.company.payment_mode_tfhka = "cash"
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        invoice.payment_state = "in_payment"
        invoice._check_tfhka_payment_required()

    def test_197_check_tfhka_payment_required_cash_allows_reversed(self):
        self.company.digitalization_with_payment_tfhka = True
        self.company.payment_mode_tfhka = "cash"
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        invoice.payment_state = "reversed"
        invoice._check_tfhka_payment_required()

    def test_198_check_tfhka_payment_required_credit_mode_ignores_payment(self):
        self.company.digitalization_with_payment_tfhka = True
        self.company.payment_mode_tfhka = "credit"
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        invoice._check_tfhka_payment_required()

    def test_199_check_tfhka_payment_required_noop_without_payment_first_mode(self):
        self.company.digitalization_with_payment_tfhka = False
        self.company.payment_mode_tfhka = "cash"
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        invoice._check_tfhka_payment_required()

    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    def test_200_action_generate_digital_cash_blocks_unpaid(self, mock_call):
        # The payment guard now lives at the enqueue boundary
        # (action_tfhka_generate_digital), not inside generate_document_digital
        # itself -- that call is deferred to the queue's cron, which has no
        # context to stop an unpaid invoice from being submitted.
        self.company.digitalization_with_payment_tfhka = True
        self.company.payment_mode_tfhka = "cash"
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        with self.assertRaises(ValidationError):
            invoice.action_tfhka_generate_digital()
        mock_call.assert_not_called()
        self.assertFalse(invoice.is_digitalized)
        self.assertEqual(invoice.tfhka_digitalization_state, "none")

    # ------------------------------------------------------------------
    # tfhka.document.service._prepare_totals(): IGTF en totales/subtotales
    # de impuestos, con y sin multi-moneda (restaurados de #1444, borrados
    # al resolver el conflicto de merge contra 17.0).
    # ------------------------------------------------------------------

    def _fake_move_with_igtf(self, igtf, multi_currency=False):
        groups = {"Subtotal": [
            {"tax_group_name": "IVA 16%", "tax_group_base_amount": 1000.0, "tax_group_amount": 160.0},
        ]}
        foreign_groups = {"Subtotal": [
            {"tax_group_name": "IVA 16%", "tax_group_base_amount": 25.0, "tax_group_amount": 4.0},
        ]}
        return type("FakeMove", (), {
            "__iter__": lambda self: iter([self]),
            "company_id": self.company,
            "multi_currency_invoice": multi_currency,
            "show_payment_box": False,
            "foreign_rate": 40.0,
            "invoice_line_ids": self.env["account.move.line"],
            "tax_totals": {
                "subtotal": 1000.0,
                "amount_untaxed": 1000.0,
                "amount_total": 1160.0,
                "amount_total_igtf": 1160.0 + igtf["igtf_amount"],
                "foreign_subtotal": 25.0,
                "foreign_amount_untaxed": 25.0,
                "foreign_amount_total": 29.0,
                "foreign_amount_total_igtf": 29.0 + igtf["foreign_igtf_amount"],
                "groups_by_subtotal": groups,
                "groups_by_foreign_subtotal": foreign_groups,
                "igtf": dict(igtf, apply_igtf=True, name="3.0 %"),
            },
        })()

    def test_201_prepare_totals_igtf_ves_company_in_bolivares(self):
        self._force_company_currency(self.company, self.currency_vef)
        fake = self._fake_move_with_igtf({
            "igtf_base_amount": 400.0,
            "igtf_amount": 12.0,
            "foreign_igtf_base_amount": 10.0,
            "foreign_igtf_amount": 0.3,
        })

        totals, foreign_totals = self.env["tfhka.document.service"]._prepare_totals(fake)

        self.assertEqual(totals["totalIGTF"], "12.00")
        self.assertEqual(totals["totalIGTF_VES"], "12.00")
        self.assertFalse(foreign_totals)
        igtf_line = next(
            (t for t in totals["impuestosSubtotal"] if t["codigoTotalImp"] == "IGTF"), None
        )
        self.assertTrue(igtf_line, "el IGTF debe viajar en impuestosSubtotal sin multimoneda")
        self.assertEqual(igtf_line["baseImponibleImp"], "400.00")
        self.assertEqual(igtf_line["valorTotalImp"], "12.00")

    def test_202_prepare_totals_igtf_ves_company_multi_currency(self):
        self._force_company_currency(self.company, self.currency_vef)
        fake = self._fake_move_with_igtf({
            "igtf_base_amount": 400.0,
            "igtf_amount": 12.0,
            "foreign_igtf_base_amount": 10.0,
            "foreign_igtf_amount": 0.3,
        }, multi_currency=True)

        totals, foreign_totals = self.env["tfhka.document.service"]._prepare_totals(fake)

        self.assertEqual(totals["totalIGTF"], "12.00")
        self.assertEqual(totals["totalIGTF_VES"], "12.00")
        self.assertEqual(foreign_totals["totalIGTF"], "0.30")
        self.assertEqual(foreign_totals["totalIGTF_VES"], "12.00")

    def test_203_prepare_totals_igtf_usd_company(self):
        fake = self._fake_move_with_igtf({
            "igtf_base_amount": 10.0,
            "igtf_amount": 0.3,
            "foreign_igtf_base_amount": 400.0,
            "foreign_igtf_amount": 12.0,
        })
        fake.tax_totals.update({
            "subtotal": 25.0,
            "amount_untaxed": 25.0,
            "amount_total": 29.0,
            "amount_total_igtf": 29.3,
            "foreign_subtotal": 1000.0,
            "foreign_amount_untaxed": 1000.0,
            "foreign_amount_total": 1160.0,
            "foreign_amount_total_igtf": 1172.0,
            "groups_by_subtotal": fake.tax_totals["groups_by_foreign_subtotal"],
            "groups_by_foreign_subtotal": fake.tax_totals["groups_by_subtotal"],
        })

        totals, foreign_totals = self.env["tfhka.document.service"]._prepare_totals(fake)

        self.assertEqual(totals["totalIGTF"], "12.00")
        self.assertEqual(totals["totalIGTF_VES"], "12.00")
        self.assertEqual(foreign_totals["totalIGTF"], "0.30")
        self.assertEqual(foreign_totals["totalIGTF_VES"], "12.00")

    # ------------------------------------------------------------------
    # action_tfhka_generate_digital(): el documento anterior en la
    # numeracion del diario debe estar 'queued' o 'success' antes de poder
    # mandar este a digitalizar.
    # ------------------------------------------------------------------

    def test_205_action_generate_digital_blocks_when_previous_not_queued(self):
        self.company.digitalization_with_payment_tfhka = True
        self.company.payment_mode_tfhka = "credit"
        inv1 = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        inv2 = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        # inv1 nunca se mando a digitalizar: sigue en 'none'.
        with self.assertRaises(ValidationError) as e:
            inv2.action_tfhka_generate_digital()
        self.assertIn(inv1.name, str(e.exception))
        self.assertEqual(inv2.tfhka_digitalization_state, "none")

    def test_206_action_generate_digital_allows_when_previous_queued(self):
        self.company.digitalization_with_payment_tfhka = True
        self.company.payment_mode_tfhka = "credit"
        inv1 = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        inv1.action_tfhka_generate_digital()
        self.assertEqual(inv1.tfhka_digitalization_state, "queued")

        inv2 = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        inv2.action_tfhka_generate_digital()
        self.assertEqual(inv2.tfhka_digitalization_state, "queued")

    def test_207_action_generate_digital_allows_when_previous_success(self):
        self.company.digitalization_with_payment_tfhka = True
        self.company.payment_mode_tfhka = "credit"
        inv1 = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        inv1.write({"tfhka_digitalization_state": "success", "is_digitalized": True})

        inv2 = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        inv2.action_tfhka_generate_digital()
        self.assertEqual(inv2.tfhka_digitalization_state, "queued")

    def test_208_action_generate_digital_blocks_when_previous_errored(self):
        self.company.digitalization_with_payment_tfhka = True
        self.company.payment_mode_tfhka = "credit"
        inv1 = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        inv1.write({"tfhka_digitalization_state": "error", "tfhka_digitalization_error": "boom"})

        inv2 = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        with self.assertRaises(ValidationError):
            inv2.action_tfhka_generate_digital()
        self.assertEqual(inv2.tfhka_digitalization_state, "none")

    def test_209_action_generate_digital_allows_when_previous_processing(self):
        # Fix bloqueante: 'processing' es un estado transitorio sano (el cron
        # esta enviando el documento anterior en este mismo instante), no un
        # fallo -- no debe bloquear el encolado del siguiente documento.
        self.company.digitalization_with_payment_tfhka = True
        self.company.payment_mode_tfhka = "credit"
        inv1 = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        inv1.write({"tfhka_digitalization_state": "processing"})

        inv2 = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        inv2.action_tfhka_generate_digital()
        self.assertEqual(inv2.tfhka_digitalization_state, "queued")

    def test_210_validate_previous_document_queued_also_blocks_in_normal_mode(self):
        # Fix bloqueante (segunda ronda de revision): un guard que
        # desactivaba esta validacion fuera de modo "digitalizacion con
        # pago" fue revertido -- el posteo normal no siempre pasa por el
        # wizard que auto-encola (p.ej. l10n_ve_donation postea una
        # reversion con action_post() directo), así que un documento puede
        # quedar en 'none' indefinidamente sin otro guard antes de este
        # boton manual. La validacion debe correr sin importar el modo.
        self.company.digitalization_with_payment_tfhka = False
        inv1 = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        inv1.write({"tfhka_digitalization_state": "error", "tfhka_digitalization_error": "boom"})

        inv2 = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        with self.assertRaises(ValidationError):
            inv2._tfhka_validate_previous_document_queued()

    def test_211_is_eligible_for_digitalization_excludes_undeterminable_document_type(self):
        # Fix bloqueante: una NC sin reversed_entry_id no tiene tipo de
        # documento TFHKA determinable (ver test_98). Si se encola igual,
        # falla en el cron y, por el lock de _tfhka_cron_process_queue,
        # bloquea la cola de toda la compania para siempre -- nada la saca
        # de 'error' salvo un reintento exitoso, imposible para este caso.
        self.journal.digital_invoice = True
        credit = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            move_type="out_refund",
        )
        self.assertFalse(credit._tfhka_is_eligible_for_digitalization())

    def test_212_enqueue_eligible_for_digitalization_skips_undeterminable_document_type(self):
        # Mismo fix, camino automatico (post del wizard): el filtro de
        # elegibilidad debe excluir la NC sin tipo determinable y dejar
        # pasar la factura normal del mismo lote.
        self.journal.digital_invoice = True
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        credit = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            move_type="out_refund",
        )
        (invoice | credit)._tfhka_enqueue_eligible_for_digitalization()
        self.assertEqual(invoice.tfhka_digitalization_state, "queued")
        self.assertEqual(credit.tfhka_digitalization_state, "none")

    def test_213_action_generate_digital_blocks_undeterminable_document_type(self):
        # Mismo fix, camino manual (modo "digitalizacion con pago"): el
        # boton no debe encolar un documento sin tipo TFHKA determinable --
        # debe fallar de inmediato, antes de tocar tfhka_digitalization_state.
        self.company.digitalization_with_payment_tfhka = True
        self.company.payment_mode_tfhka = "credit"
        credit = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            move_type="out_refund",
        )
        with self.assertRaises(ValidationError):
            credit.action_tfhka_generate_digital()
        self.assertEqual(credit.tfhka_digitalization_state, "none")

    # ------------------------------------------------------------------
    # Cobertura adicional: fixes de revision de codigo (nroItems, moneda
    # del bloque "otra moneda", redondeo monetario)
    # ------------------------------------------------------------------

    def test_214_nro_items_excludes_sections_and_notes(self):
        """nroItems debe contar solo lineas de producto, igual criterio que
        detallesItems/_prepare_detail_lines (display_type == 'product').

        Antes contaba TODAS las lineas de invoice_line_ids, incluidas
        secciones y notas, asi que nroItems no coincidia con la cantidad
        real de items del detalle.
        """
        inv = self._create_invoice(
            products=[
                {"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]},
                {"product_id": self.product.id, "price_unit": 50, "tax_ids": [self.tax_iva16.id]},
            ],
            do_post=False,
        )
        inv.write({
            "invoice_line_ids": [
                Command.create({"display_type": "line_section", "name": "Seccion 1"}),
                Command.create({"display_type": "line_note", "name": "Nota"}),
            ],
        })
        service = self.env['tfhka.document.service']
        totals, _foreign = service._prepare_totals(inv)
        details = service._prepare_detail_lines(inv)

        self.assertEqual(len(details), 2)
        self.assertEqual(totals["nroItems"], "2")
        self.assertEqual(totals["nroItems"], str(len(details)))

    def test_215_foreign_totals_moneda_is_company_base_currency_when_non_ves(self):
        """En compañias con moneda base distinta de VES, 'totalesOtraMoneda'
        debe quedar etiquetado con el codigo de la moneda BASE real de la
        compañia (la que efectivamente contienen sus montos, leidos de los
        campos NO 'foreign_*' de tax_totals), no con el mismo codigo que
        termina usando el bloque local.

        Bug corregido: antes 'foreign_currency_code' quedaba apuntando al
        mismo codigo que 'currency' (el de currency_foreign_id), asi que
        ambos bloques del payload salian etiquetados con el mismo codigo de
        moneda pero con cifras distintas.
        """
        self.currency_usd.code_tfhka = "USD"
        self.currency_vef.code_tfhka = "VES"
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}],
        )
        _totals, foreign_totals = self.env['tfhka.document.service']._prepare_totals(invoice)
        self.assertTrue(foreign_totals, "Compañia en USD debe generar totalesOtraMoneda")
        self.assertEqual(foreign_totals["moneda"], "USD")

    def test_216_prepare_totals_uses_currency_round_not_native_round(self):
        """Los montos del payload deben venir con el redondeo de Odoo
        (currency.round(), medio hacia arriba) y siempre con 2 decimales,
        no con round() nativo de Python (medio al par) ni strings sin
        ceros de relleno como "100.0".
        """
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}],
        )
        totals, foreign_totals = self.env['tfhka.document.service']._prepare_totals(invoice)
        for key in ("montoGravadoTotal", "subtotal", "montoTotalConIVA", "totalIVA", "totalDescuento"):
            self.assertRegex(
                totals[key], r"^-?\d+\.\d{2}$",
                f"{key} debe tener siempre 2 decimales: {totals[key]!r}",
            )
        for key in ("montoGravadoTotal", "subtotal", "montoTotalConIVA", "totalIVA", "totalDescuento"):
            self.assertRegex(
                foreign_totals[key], r"^-?\d+\.\d{2}$",
                f"{key} (otra moneda) debe tener siempre 2 decimales: {foreign_totals[key]!r}",
            )

    def test_217_build_payment_info_monto_uses_currency_round(self):
        """El monto del cuadro de pago usa currency.round(), con 2 decimales
        siempre (antes: round() nativo + str(), p.ej. "100.0")."""
        pay = self._create_payment(amount=100)
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}]
        )
        info = self.env['tfhka.document.service']._build_payment_info(invoice, pay)
        self.assertEqual(info["monto"], "100.00")

    # ------------------------------------------------------------------
    # _tfhka_check_sequence_gap(): hallazgo adicional de la ronda 3 de
    # revision, portado de v19. En modo "digitalizacion con pago" el
    # numero enviado a TFHKA es el sequence_number local (no el name), asi
    # que un hueco ahi se reporta fuera de orden si no se bloquea aqui.
    # ------------------------------------------------------------------

    def test_218_action_generate_digital_blocks_sequence_gap_in_payment_mode(self):
        self.company.digitalization_with_payment_tfhka = True
        self.company.payment_mode_tfhka = "credit"
        inv1 = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        inv1.action_tfhka_generate_digital()
        self.assertEqual(inv1.tfhka_digitalization_state, "queued")

        inv2 = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        # Simula el hueco: un numero de secuencia local saltado (p.ej. una
        # factura cancelada que ya lo consumio), sin tocar 'name'.
        inv2.sequence_number = inv1.sequence_number + 2

        with self.assertRaises(ValidationError):
            inv2.action_tfhka_generate_digital()
        self.assertEqual(inv2.tfhka_digitalization_state, "none")

    def test_219_check_sequence_gap_noop_in_normal_mode(self):
        # En modo normal el numero reportado a TFHKA no es sequence_number
        # (ver tfhka.document.service), asi que un hueco local no debe
        # bloquear nada en ese modo.
        self.company.digitalization_with_payment_tfhka = False
        inv1 = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        inv2 = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        inv2.sequence_number = inv1.sequence_number + 2
        inv2._tfhka_check_sequence_gap()

    def test_220_check_sequence_gap_allows_prefix_reset(self):
        # Hallazgo bloqueante de la ronda 4: con use_date_range el
        # sequence_number local se reinicia a 1 en cada cambio de prefijo
        # (p.ej. el reset anual 'INV/2025/9999' -> 'INV/2026/0001'), asi que
        # comparar sequence_number sin exigir el mismo sequence_prefix
        # bloqueaba por error la primera factura de cada periodo.
        self.company.digitalization_with_payment_tfhka = True
        self.company.payment_mode_tfhka = "credit"
        inv1 = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        inv1.action_tfhka_generate_digital()
        self.assertEqual(inv1.tfhka_digitalization_state, "queued")

        inv2 = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        # Simula el reset: nuevo prefijo (ej. cambio de anio) con
        # sequence_number reiniciado a 1, muy lejos del consecutivo del
        # prefijo anterior -- esto no debe tratarse como un hueco.
        inv2.name = "INV/2099/00000001"
        inv2.sequence_prefix = "INV/2099/"
        inv2.sequence_number = 1

        inv2.action_tfhka_generate_digital()
        self.assertEqual(inv2.tfhka_digitalization_state, "queued")

    # ------------------------------------------------------------------
    # tfhka_additional_info -> infoAdicional / Orden Info adicional (ta_84817)
    # ------------------------------------------------------------------

    def test_221_prepare_additional_information_empty_by_default(self):
        """Sin texto en tfhka_additional_info, infoAdicional no se envia (Escenario 3, ta-84817)."""
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}],
        )
        self.assertEqual(
            self.env["tfhka.document.service"]._prepare_additional_information(invoice),
            [],
        )

    def test_222_prepare_additional_information_strips_whitespace_only(self):
        """Texto compuesto solo por espacios equivale a vacio: no se envia (Escenario 3, ta-84817)."""
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}],
        )
        invoice.tfhka_additional_info = "   \n\t  "
        self.assertEqual(
            self.env["tfhka.document.service"]._prepare_additional_information(invoice),
            [],
        )

    def test_223_prepare_additional_information_with_text(self):
        """tfhka_additional_info se envia bajo campo PDF y clave 'Orden Info adicional' (Escenario 2, ta-84817)."""
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}],
        )
        invoice.tfhka_additional_info = "Entrega en horario matutino"
        additional_information = self.env["tfhka.document.service"]._prepare_additional_information(invoice)
        self.assertEqual(
            additional_information,
            [{"campo": "PDF", "valor": str({"Orden Info adicional": "Entrega en horario matutino"})}],
        )

    def test_224_prepare_additional_information_with_quotes(self):
        """Comillas simples y dobles en el texto no rompen el diccionario serializado."""
        import ast

        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}],
        )
        text = "Orden '5500087263' - \"Entrega urgente\""
        invoice.tfhka_additional_info = text
        additional_information = self.env["tfhka.document.service"]._prepare_additional_information(invoice)
        self.assertEqual(len(additional_information), 1)
        self.assertEqual(additional_information[0]["campo"], "PDF")
        self.assertEqual(
            ast.literal_eval(additional_information[0]["valor"]),
            {"Orden Info adicional": text},
        )

    def test_225_generate_document_data_uses_latest_additional_info(self):
        """Integracion: al editar tfhka_additional_info antes de digitalizar se envia el ultimo valor (Escenario 4, ta-84817)."""
        with patch(
            "odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient.emit"
        ) as mock_emit:
            mock_emit.return_value = {"codigo": "200", "resultado": {"numeroControl": "00-00000001"}}
            invoice = self._create_invoice(
                products=[{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}],
                do_post=False,
            )
            invoice.tfhka_additional_info = "Valor inicial"
            invoice.tfhka_additional_info = "Pedido urgente actualizado"
            self.env["tfhka.document.service"].generate_document_data(invoice, "150", "01", "")
            payload = mock_emit.call_args.args[1]
            self.assertEqual(
                payload["documentoElectronico"]["infoAdicional"],
                [{"campo": "PDF", "valor": str({"Orden Info adicional": "Pedido urgente actualizado"})}],
            )

    def test_226_generate_document_data_omits_info_adicional_when_empty(self):
        """Integracion: sin tfhka_additional_info, el payload no incluye infoAdicional vacio (Escenario 3, ta-84817)."""
        with patch(
            "odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient.emit"
        ) as mock_emit:
            mock_emit.return_value = {"codigo": "200", "resultado": {"numeroControl": "00-00000001"}}
            invoice = self._create_invoice(
                products=[{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}],
                do_post=False,
            )
            self.env["tfhka.document.service"].generate_document_data(invoice, "151", "01", "")
            payload = mock_emit.call_args.args[1]
            self.assertNotIn("infoAdicional", payload["documentoElectronico"])


