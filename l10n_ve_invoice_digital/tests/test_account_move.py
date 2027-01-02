from odoo.exceptions import UserError, ValidationError, AccessError
from odoo.addons.l10n_ve_invoice_digital.services.tfhka_client import TfhkaBusinessError
from odoo.addons.l10n_ve_invoice_digital.services.tfhka_service_base import TfhkaDataError
from odoo import fields, Command
from odoo.tests import TransactionCase, tagged
from odoo.tools.misc import file_path
from odoo.addons.l10n_ve_invoice.tests.common import ForeignRateTransactionCase
from types import SimpleNamespace
from unittest.mock import patch, MagicMock
from datetime import datetime, timedelta
import logging
import runpy
import tracemalloc
import requests

from .common import seed_daily_rates

_logger = logging.getLogger(__name__)

@tagged("post_install", "-at_install", "l10n_ve_invoice_digital", "invoice_digital") 
class TestAccountMoveApiCalls(ForeignRateTransactionCase):

    def setUp(self):
        super().setUp()
        self.env.transaction.invalidate_ormcache()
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
        # la factura: action_post rechaza las monedas inactivas. Los tests de
        # este archivo fijan el rate a mano (manually_set_rate) para no
        # depender del valor de la tasa, pero account_move.create() de
        # l10n_ve_accountant igual exige que exista una fila en
        # res.currency.rate para hoy (ver seed_today_vef_rate) -- el valor no
        # importa, solo que la fila exista.
        self.currency_vef.active = True

        self.company.write(
            {
                "currency_id": self.currency_usd.id,
                "foreign_currency_id": self.currency_vef.id,
                "invoice_digital_tfhka": True,
                "country_id": self.env.ref('base.ve').id,
            }
        )
        seed_daily_rates(self.env, self.company)
        self.env.user.company_id = self.company.id

        # ───────────────────────────────────────────────────── helpers
        def acc(code, ttype, name, recon=False):
            # O19: account.account pasó a ser multi-compañía; company_id (M2o)
            # se sustituyó por company_ids (M2m).
            a = Account.search(
                [("code", "=", code), ("company_ids", "in", self.company.id)], limit=1
            )
            if not a:
                a = Account.create(
                    {
                        "name": name,
                        "code": code,
                        "account_type": ttype,
                        "reconcile": recon,
                        "company_ids": [Command.link(self.company.id)],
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
            or Journal.with_context(install_mode=True, chart_template_load=True).create(
                {
                    "name": "Banco USD",
                    "code": "BNKUS",
                    "type": "bank",
                    "currency_id": self.currency_usd.id,
                    "company_id": self.company.id,
                }
            )
        )
        bank_account = acc("1102", "asset_cash", "Banco USD")
        for line in (
            self.bank_journal_usd.inbound_payment_method_line_ids
            | self.bank_journal_usd.outbound_payment_method_line_ids
        ).filtered(lambda l: not l.payment_account_id):
            line.payment_account_id = bank_account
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
            'is_company': True,
            'country_id': self.env.ref('base.ve').id,
            'phone': '04141234567',
            'email': 'cliente@prueba.com',
            'street': 'Calle Falsa 123',
        })

        # Crear impuesto IVA 16%
        tax_country = self.env.ref('base.ve')
        self.company.account_fiscal_country_id = tax_country

        tax_group = self.env['account.tax.group'].create({
            'name': 'IVA 16%',
            'company_id': self.company.id,
            'country_id': tax_country.id,
        })

        self.tax_iva16 = self.env['account.tax'].create({
            'name': 'IVA 16%',
            'tax_group_id': tax_group.id,
            'country_id': tax_country.id,
            'company_id': self.company.id,
            'amount': 16,
            'amount_type': 'percent',
            'type_tax_use': 'sale',
        })
        self.tax_iva16_purchase = self.env['account.tax'].create({
            'name': 'IVA 16% compras',
            'tax_group_id': tax_group.id,
            'country_id': tax_country.id,
            'company_id': self.company.id,
            'amount': 16,
            'amount_type': 'percent',
            'type_tax_use': 'purchase',
        })

        # Crear el producto
        self.product = self.env['product.product'].create({
            'name': 'Producto Prueba',
            'type': 'service',
            'list_price': 100,
            'barcode': '123456789',
            'taxes_id': [Command.set([self.tax_iva16.id])],
            'supplier_taxes_id': [Command.set([self.tax_iva16_purchase.id])],
        })

    def _next_correlative(self):
        """Numero de control unico dentro del test."""
        self._correlative_seq = getattr(self, "_correlative_seq", 0) + 1
        return self._correlative_seq

    def _create_invoice(
            self, 
            products, 
            move_type="out_invoice", 
            reversed_entry_id=None, 
            debit_origin_id=None, 
            ref = "Test Invoice",
            foreign_rate=38,
            foreign_inverse_rate=38,
            correlative=1,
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
                    "account_id": self.acc_income.id,
                    "tax_ids": product.get("tax_ids", []),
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
            "invoice_date_display": fields.Date.context_today(self.env.user),
            "journal_id": self.journal.id,
            "correlative": self._next_correlative() if correlative == 1 else correlative,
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
            if post_context:
                invoice.with_context(**post_context).action_post()
            else:
                invoice.action_post()
        return invoice

    def _force_company_currency(self, company, currency, foreign=None):
        """Fuerza currency_id evitando el guard de account.company.write()
        ("no se puede cambiar la moneda si ya existen asientos"). Solo se
        usa para aislar la lógica de _prepare_totals/_prepare_tax_subtotals
        bajo compañía VEF; el UPDATE ocurre dentro de la transacción del
        test y se revierte con el rollback normal de TransactionCase.

        También realinea la moneda de las tarifas (product.pricelist)
        existentes: la tarifa por defecto del partner se crea en USD (moneda
        de la compañía en el setUp) y sobrevive al cambio de moneda de la
        compañía, así que sin este ajuste toda factura creada después queda
        con una tarifa "en divisa" espuria (USD) que el servicio detecta como
        moneda extranjera real y termina buscando una tasa de cambio que
        estos tests no siembran.
        """
        self.env.cr.execute(
            "UPDATE res_company SET currency_id = %s WHERE id = %s",
            (currency.id, company.id),
        )
        self.env.transaction.invalidate_ormcache("stable")
        company.invalidate_recordset(["currency_id"])
        self.env.cr.execute("UPDATE product_pricelist SET currency_id = %s", (currency.id,))
        self.env["product.pricelist"].search([]).invalidate_recordset(["currency_id"])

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
            "date": fields.Date.today(),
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
        # Compañía en VES para que la factura (en USD, moneda por defecto de
        # _create_invoice) sea realmente una divisa distinta de la moneda
        # base; y la moneda extranjera de la compañía se apunta a USD para
        # que _resolve_foreign_rate use el foreign_rate=38 de la factura en
        # vez de buscar una tasa en la tabla res.currency.rate (no sembrada
        # en este test).
        self._force_company_currency(self.company, self.currency_vef)
        self.company.foreign_currency_id = self.currency_usd.id
        invoice = self._create_invoice(
            products=[
                {
                    "product_id": self.product.id,
                    "price_unit": 100,
                    "tax_ids": [self.tax_iva16.id],
                }
            ],
            foreign_rate=38,
            currency_id=self.currency_usd.id,
            foreign_currency_id=self.currency_usd.id,
        )
        # Ticket 15323: totalesOtraMoneda ahora requiere multi_currency_invoice
        # explícito (antes bastaba con que la factura estuviera "en divisa").
        # Igual que test_171/test_179, hace falta una tarifa realmente en USD:
        # _force_company_currency realinea a VEF la moneda de todas las
        # tarifas existentes.
        usd_pricelist = self.env['product.pricelist'].create({
            'name': 'Tarifa USD test (tipo_cambio_4_decimals)',
            'currency_id': self.currency_usd.id,
        })
        invoice.pricelist_id = usd_pricelist.id
        invoice.multi_currency_invoice = True
        invoice.line_currency_id = self.currency_vef.id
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

    # TFHKA no siempre envuelve un error de negocio en HTTP 200 -- algunas
    # validaciones (ej. un campo que excede su longitud) llegan con un status
    # HTTP distinto de 200 pero el mismo cuerpo {"codigo", "mensaje",
    # "validaciones"}. Sin esto, el .tfhka_code se perdía y la cola nunca
    # podía clasificar el fallo como 'data_error' aunque el código fuera 203/205.
    @patch('requests.post')
    def test_13b_call_tfhka_api_status_code_400_with_business_code_in_body(self, mock_call):
        mock_response = MagicMock()
        mock_response.status_code = 400
        mock_response.text = '{"codigo":"203","mensaje":"Documento no procesado","validaciones":["campo excede la longitud"]}'
        mock_response.json.return_value = {
            "codigo": "203",
            "mensaje": "Documento no procesado",
            "validaciones": ["campo excede la longitud"],
        }
        mock_call.return_value = mock_response

        self.company.write(
            {
                "username_tfhka": "usuario_prueba",
                "password_tfhka": "clave_prueba",
                "url_tfhka": "https://api.tfhka.com",
                "token_auth_tfhka": "token_fake",
                "invoice_digital_tfhka": True,
            }
        )

        with self.assertRaises(TfhkaBusinessError) as exc:
            self.env['tfhka.api.client']._request(
                self.company, "emision", {"serie": "", "tipoDocumento": "", "prefix": ""}
            )

        self.assertEqual(exc.exception.tfhka_code, "203")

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
        
        # context_today, not the UTC today(): _prepare_identification compares
        # invoice_date_due against the emission date in the user's local tz
        # ("America/Caracas", UTC-4, per setUp). A UTC today can already be
        # tomorrow while Caracas' calendar day hasn't rolled over yet, which
        # would make "yesterday" here equal (not less than) the local
        # emission date and this test's UserError never fire.
        self.invoice.invoice_date_due = fields.Date.context_today(self) - timedelta(days=1)

        # El _logger.info iba DENTRO del with y detras de la llamada: si esta
        # levantaba, nunca se ejecutaba, y si no levantaba reventaba con
        # AttributeError sobre e.exception (que solo existe al salir del with),
        # enmascarando el fallo real. ValidationError hereda de UserError.
        with self.assertRaises(UserError) as e:
            self.invoice.generate_document_digital()
        _logger.info("Test passed: Invalid expiration date validation: %s", e.exception)

    # HD-15696: fechaEmision/horaEmision deben salir de invoice_date_display,
    # no del momento real en que corre la digitalización.
    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    def test_hd15696_emission_date_from_invoice_not_now(self, mock_call):
        self.invoice = self._create_invoice(
            products=[
                {
                    "product_id": self.product.id,
                    "price_unit": 1,
                    "tax_ids": [self.tax_iva16.id],
                }
            ]
        )

        # Backdateada (pero dentro de los 45 días) para distinguirla sin
        # ambigüedad de la fecha real en la que corre este test.
        backdated = fields.Date.context_today(self) - timedelta(days=5)
        self.invoice.invoice_date_display = backdated

        self.invoice.generate_document_digital()

        payload = mock_call.call_args.args[2]
        identification = payload["documentoElectronico"]["encabezado"]["identificacionDocumento"]
        self.assertEqual(
            identification["fechaEmision"],
            backdated.strftime("%d/%m/%Y"),
            "fechaEmision debe salir de invoice_date_display, no de 'ahora'.",
        )
        _logger.info("Test passed: fechaEmision anclada a la factura, no al reloj.")

    # HD-15696: no se digitaliza una factura con más de 45 días de antigüedad.
    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    def test_hd15696_rejects_invoice_older_than_45_days(self, mock_call):
        self.invoice = self._create_invoice(
            products=[
                {
                    "product_id": self.product.id,
                    "price_unit": 1,
                    "tax_ids": [self.tax_iva16.id],
                }
            ]
        )
        self.invoice.invoice_date_display = fields.Date.context_today(self) - timedelta(days=46)

        with self.assertRaises(UserError) as e:
            self.invoice.generate_document_digital()
        _logger.info("Test passed: invoice older than 45 days rejected: %s", e.exception)

    # HD-15696: el límite es "más de 45 días", 45 exactos sigue permitido.
    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    def test_hd15696_allows_invoice_exactly_45_days_old(self, mock_call):
        self.invoice = self._create_invoice(
            products=[
                {
                    "product_id": self.product.id,
                    "price_unit": 1,
                    "tax_ids": [self.tax_iva16.id],
                }
            ]
        )
        self.invoice.invoice_date_display = fields.Date.context_today(self) - timedelta(days=45)

        self.invoice.generate_document_digital()
        _logger.info("Test passed: invoice exactly 45 days old still digitalizes.")

    # HD-15459: no se puede cancelar ni reabrir a borrador una factura en
    # vuelo o ya digitalizada con TFHKA.
    def test_hd15459_button_cancel_blocked_while_in_flight_or_digitalized(self):
        for state in ("queued", "processing", "success"):
            with self.subTest(state=state):
                invoice = self._create_invoice(
                    products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
                )
                invoice.tfhka_digitalization_state = state
                with self.assertRaises(UserError):
                    invoice.button_cancel()

    def test_hd15459_button_draft_blocked_while_in_flight_or_digitalized(self):
        for state in ("queued", "processing", "success"):
            with self.subTest(state=state):
                invoice = self._create_invoice(
                    products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
                )
                invoice.tfhka_digitalization_state = state
                with self.assertRaises(UserError):
                    invoice.button_draft()

    def test_hd15459_button_cancel_allowed_after_error_or_unqueued(self):
        for state in ("none", "error", "data_error"):
            with self.subTest(state=state):
                invoice = self._create_invoice(
                    products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
                )
                invoice.tfhka_digitalization_state = state
                invoice.button_cancel()
                self.assertEqual(invoice.state, "cancel")

    def test_hd15459_button_draft_allowed_after_error_or_unqueued(self):
        for state in ("none", "error", "data_error"):
            with self.subTest(state=state):
                invoice = self._create_invoice(
                    products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
                )
                # Odoo core's own button_draft() only accepts 'posted'/'cancel'
                # as the starting state -- force it here instead of trusting
                # _create_invoice()'s action_post() to land there, since an
                # unrelated quirk of this fixture (outside HD-15459's scope)
                # can leave it in 'draft' already.
                invoice.state = "posted"
                invoice.tfhka_digitalization_state = state
                invoice.button_draft()
                self.assertEqual(invoice.state, "draft")

    def test_hd15459_button_cancel_raises_user_error_not_other_exception(self):
        """The guard must surface as UserError (a clean dialog for the user),
        not let some other exception type leak through."""
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        invoice.tfhka_digitalization_state = "success"
        with self.assertRaises(UserError) as exc:
            invoice.button_cancel()
        self.assertIn(invoice.display_name, str(exc.exception))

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
            'is_company': True,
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
        # O19: la fecha fiscal es invoice_date_display y trae default,
        # asi que hay que limpiarla explicitamente para probar la guarda.
        inv.invoice_date_display = False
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
        # fechaEmision se calcula como "ahora" en la zona del usuario
        # (America/Caracas), que puede ir un dia por detras de la fecha UTC
        # del servidor. El vencimiento debe fijarse en esa misma fecha.
        service = self.env['tfhka.document.service']
        inv.invoice_date_due = service._get_emission_datetime(inv).date()
        ident = service._prepare_identification(inv, "01", "126", "")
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

    def test_49b_get_item_details_with_discount_fixed(self):
        # discount_type='amount' es lo que permite escribir discount_fixed
        # (_enforce_discount_exclusivity fuerza discount_fixed a 0 en modo
        # 'percent') y lo que hace que _uses_discount_fixed() -- de la que
        # depende _prepare_detail_lines -- lo reconozca (ver test_49c para
        # el caso en que la compañía cambia a 'percent' después).
        self.company.discount_type = 'amount'
        prod = self.env['product.product'].create({
            'name': 'Prod Descuento Fijo',
            'type': 'service',
            'list_price': 100,
        })
        invoice = self._create_invoice(
            products=[{"product_id": prod.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}]
        )
        invoice.invoice_line_ids[0].discount_fixed = 20
        details = self.env['tfhka.document.service']._prepare_detail_lines(invoice)
        self.assertEqual(details[0]["descuentoMonto"], "20.0")
        self.assertEqual(details[0]["precioUnitarioDescuento"], "80.0")
        self.assertEqual(details[0]["precioAntesDescuento"], "100.0")
        # precioItem sale de price_subtotal, que Odoo ya calcula neto del
        # descuento fijo -- debe cuadrar con lo anterior.
        self.assertEqual(details[0]["precioItem"], "80.0")

    def test_49c_get_item_details_discount_fixed_requires_company_in_amount_mode(self):
        # Spec (openspec/specs/l10n_ve_invoice/spec.md, "Modo porcentaje
        # activo"): discount_type es una config GLOBAL de la compañía, no
        # por línea/documento -- con discount_type='percent', discount_fixed
        # no tiene ningun efecto aunque la línea tenga un valor distinto de
        # cero cargado de cuando la compañía estaba en modo 'amount'.
        self.company.discount_type = 'amount'
        prod = self.env['product.product'].create({
            'name': 'Prod Descuento Fijo 2',
            'type': 'service',
            'list_price': 100,
        })
        invoice = self._create_invoice(
            products=[{"product_id": prod.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}]
        )
        invoice.invoice_line_ids[0].discount_fixed = 20
        # Cambiar el modo de la compañía DESPUÉS de cargar el descuento fijo
        # en la línea: _uses_discount_fixed() vuelve a ser False (depende del
        # discount_type VIGENTE), asi que _prepare_detail_lines ya no debe
        # reportar ese descuento fijo.
        self.company.discount_type = 'percent'
        details = self.env['tfhka.document.service']._prepare_detail_lines(invoice)
        self.assertEqual(details[0]["descuentoMonto"], "0.0")

    def test_50_compute_invisible_check_draft(self):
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
        self.company.invoice_digital_tfhka = False
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        inv._compute_invisible_check()
        self.assertTrue(inv.show_digital_invoice)

    def test_52_compute_invisible_check_reversed_not_digitized(self):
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

    def test_53_compute_invisible_check_debit_not_digitized(self):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        debit = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            debit_origin_id=inv,
        )
        debit._compute_invisible_check()
        self.assertTrue(debit.show_digital_debit_note)

    def test_54_compute_invisible_check_debit_note_posted(self):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        inv.is_digitalized = True
        debit = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            debit_origin_id=inv,
        )
        debit._compute_invisible_check()
        self.assertTrue(debit.show_digital_debit_note)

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
            with self.assertRaises(TfhkaDataError):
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

    def test_63_get_document_type_and_series(self):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        svc = self.env['tfhka.document.service']
        doc_type, series = svc._get_document_type(inv), svc._get_series(inv)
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

    def test_131_uninstall_requires_tfhka_admin(self):
        # Un usuario sin el grupo TFHKA Admin no puede desinstalar el modulo.
        module = self.env['ir.module.module'].search(
            [('name', '=', 'l10n_ve_invoice_digital')], limit=1
        )
        user = self.env['res.users'].create({
            'name': 'No Admin TFHKA',
            'login': 'no_admin_tfhka',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id])],
        })
        with self.assertRaises(AccessError):
            module.with_user(user)._check_tfhka_uninstall_rights()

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
        svc = self.env['tfhka.document.service']
        doc_type, series = svc._get_document_type(credit), svc._get_series(credit)
        self.assertEqual(doc_type, "02")
        self.assertEqual(series, "")

    def test_67_generate_document_digital_non_numeric_last_number(self):
        # El foco es el manejo de un ultimo numero no numerico.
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
        user = self.env["res.users"].create({
            "name": "Vendedor Test",
            "login": "vendedor_test",
        })
        inv = self._fake_optional_field_record(seller_id=user.partner_id)
        seller = self.env['tfhka.document.service']._get_seller(inv)
        self.assertTrue(seller)
        self.assertEqual(seller["nombre"], "Vendedor Test")
        self.assertEqual(seller["codigo"], str(user.partner_id.id))

    def test_69_get_totals_vef(self):
        vef = self.env.ref("base.VEF")
        self._force_company_currency(self.company, vef)
        # foreign_currency_id = VEF (== moneda de la compañía), a propósito:
        # _get_currency_context solo reporta totalesOtraMoneda vía el
        # fallback de "toda factura VE trae su foreign_currency_id" cuando
        # esa moneda difiere de la base (ver el comentario de ese fallback
        # en tfhka_document_service). Con ambas en VEF no hay divisa que
        # reportar, que es justo el escenario mono-moneda que este test
        # quiere cubrir.
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            currency_id=vef.id,
            foreign_currency_id=vef.id,
        )
        totals, foreign = self.env['tfhka.document.service']._prepare_totals(inv)
        self.assertIn("montoGravadoTotal", totals)
        # Sin multi_currency_invoice no hay bloque totalesOtraMoneda: el
        # segundo valor viene False, no un dict vacio (ver
        # _should_report_foreign_totals). Antes SIEMPRE era dict porque bastaba
        # con que la factura tuviera foreign_rate.
        self.assertFalse(foreign)

    # ------------------------------------------------------------------
    # _get_currency_context / _should_report_foreign_totals: without
    # multi_currency_invoice the document is always digitalized in the
    # base currency, and totalesOtraMoneda only shows up with the flag
    # enabled (ticket #15323).
    # ------------------------------------------------------------------

    def test_get_currency_context_no_multi_currency_collapses_to_base(self):
        """Defect B: without multi_currency_invoice, even though the
        invoice is literally in USD, the document is digitalized in the
        base currency (VEF) with no other-currency block."""
        vef = self.env.ref("base.VEF")
        self._force_company_currency(self.company, vef)
        # _resolve_foreign_rate still needs a rate to convert the invoice's
        # USD amounts into VEF (document_currency), even though alt_currency
        # ends up empty: without this, it falls through to a res.currency.rate
        # lookup that isn't seeded in this test and raises TfhkaDataError.
        self.company.foreign_currency_id = self.currency_usd.id
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 10, "tax_ids": [self.tax_iva16.id]}],
            currency_id=self.currency_usd.id,
        )
        inv.multi_currency_invoice = False
        ctx = self.env['tfhka.document.service']._get_currency_context(inv)
        self.assertEqual(ctx["document_currency"], vef)
        self.assertFalse(ctx["alt_currency"])

    def test_get_currency_context_multi_currency_vef_still_reports_alt_currency(self):
        """The multi-currency case with VEF as the primary currency still
        shows totalesOtraMoneda in USD -- that's the payload the ticket
        itself labels coherent, not a defect to suppress."""
        vef = self.env.ref("base.VEF")
        self._force_company_currency(self.company, vef)
        # multi_currency_available requires the company's foreign currency
        # to differ from the base one; _force_company_currency only touches
        # currency_id, so foreign_currency_id needs realigning too (it was
        # left at VEF, same as the new base, from the original USD-based
        # setUp).
        self.company.foreign_currency_id = self.currency_usd.id
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 10, "tax_ids": [self.tax_iva16.id]}],
            currency_id=self.currency_usd.id,
        )
        # multi_currency_available requires the PRICELIST currency to differ
        # from the base one, not just company.foreign_currency_id:
        # _force_company_currency realigns every existing pricelist's
        # currency to the new base (VEF) too, so a fresh USD pricelist is
        # needed here -- same pattern as test_171/test_179.
        usd_pricelist = self.env['product.pricelist'].create({
            'name': 'Tarifa USD test (multi_currency_vef_alt_currency)',
            'currency_id': self.currency_usd.id,
        })
        inv.pricelist_id = usd_pricelist.id
        inv.multi_currency_invoice = True
        inv.line_currency_id = vef.id
        ctx = self.env['tfhka.document.service']._get_currency_context(inv)
        self.assertEqual(ctx["document_currency"], vef)
        self.assertEqual(ctx["alt_currency"], self.currency_usd)

    def test_get_currency_context_no_multi_currency_no_real_foreign_currency(self):
        """Without multi_currency_invoice and with no real foreign currency
        associated (an already single-currency invoice): still no
        totalesOtraMoneda -- no regression of the case covered by
        test_168."""
        vef = self.env.ref("base.VEF")
        self._force_company_currency(self.company, vef)
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 10, "tax_ids": [self.tax_iva16.id]}],
            currency_id=vef.id,
            foreign_currency_id=vef.id,
        )
        inv.multi_currency_invoice = False
        ctx = self.env['tfhka.document.service']._get_currency_context(inv)
        self.assertFalse(ctx["alt_currency"])

    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request')
    def test_generate_document_data_no_multi_currency_is_ves_only(self, mock_call):
        """End-to-end (the ticket's expected Scenario 3): without
        multi_currency_invoice, the full payload declares VES in the
        header and carries no totalesOtraMoneda."""
        mock_call.return_value = {"codigo": "200", "resultado": {"numeroControl": "00-00000001"}}
        vef = self.env.ref("base.VEF")
        self._force_company_currency(self.company, vef)
        # Same reason as test_get_currency_context_no_multi_currency_collapses_to_base:
        # a rate is still needed to convert the USD invoice into VEF.
        self.company.foreign_currency_id = self.currency_usd.id
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 10, "tax_ids": [self.tax_iva16.id]}],
            currency_id=self.currency_usd.id,
        )
        inv.multi_currency_invoice = False
        self.env['tfhka.document.service'].generate_document_data(inv, "144", "01", "")
        emision_call = next(c for c in mock_call.call_args_list if c.args[1] == "emision")
        payload = emision_call.args[2]
        encabezado = payload["documentoElectronico"]["encabezado"]
        self.assertEqual(encabezado["identificacionDocumento"]["moneda"], vef.code_tfhka)
        self.assertNotIn("totalesOtraMoneda", encabezado)

    def test_70_get_tax_subtotals_vef(self):
        vef = self.env.ref("base.VEF")
        self._force_company_currency(self.company, vef)
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            currency_id=vef.id,
            foreign_currency_id=self.currency_usd.id,
        )
        service = self.env['tfhka.document.service']
        ctx = service._get_currency_context(inv)
        result = service._prepare_tax_subtotals(inv, ctx["document_currency"], ctx)
        self.assertTrue(isinstance(result, list))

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
        # binaural_third_party_invoice_digital (a separate, optional module)
        # overrides indicadorBienoServicio on every line, unconditionally,
        # once installed: it's always based on product.is_third_party_product,
        # not product.type. This test lives in the base module and must pass
        # whether or not that addon happens to be installed alongside it, so
        # the expectation is derived from the actual installed state instead
        # of hardcoding either case: self.product is a service but isn't a
        # third-party product, so with the addon it's "1", without it "2".
        third_party_addon_installed = bool(
            self.env["ir.module.module"].search([
                ("name", "=", "binaural_third_party_invoice_digital"),
                ("state", "=", "installed"),
            ])
        )
        expected = "1" if third_party_addon_installed else "2"
        self.assertEqual(details[0]["indicadorBienoServicio"], expected)

    def test_72_get_document_identification_no_affected_invoice(self):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        ident = self.env['tfhka.document.service']._prepare_identification(inv, "01", "131", "")
        self.assertEqual(ident["numeroFacturaAfectada"], "")
        self.assertEqual(ident["fechaFacturaAfectada"], "")
        self.assertEqual(ident["montoFacturaAfectada"], "")

    def test_73_compute_invisible_check_posted_not_digitized(self):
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

    def test_80_get_series_no_prefix(self):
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
            self.env['tfhka.document.service']._get_series(inv)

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
            # O19: l10n_ve_invoice.action_post exige impuesto en cada linea,
            # asi que una factura sin impuestos no se puede confirmar. El
            # calculo de tax_totals no requiere estar confirmada.
            do_post=False,
        )
        service = self.env['tfhka.document.service']
        ctx = service._get_currency_context(inv)
        result = service._prepare_tax_subtotals(inv, ctx["document_currency"], ctx)
        self.assertEqual(result, [])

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
        # Sin impuestos no se puede confirmar en O19 (l10n_ve_invoice);
        # tax_totals se calcula igual en borrador.
        service = self.env['tfhka.document.service']
        ctx = service._get_currency_context(inv)
        result = service._prepare_tax_subtotals(inv, inv.foreign_currency_id, ctx)
        self.assertEqual(result, [])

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
        svc = self.env['tfhka.document.service']
        doc_type, series = svc._get_document_type(credit), svc._get_series(credit)
        self.assertEqual(doc_type, "")
        self.assertEqual(series, "")

    def test_99_get_series_with_prefix(self):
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
        svc = self.env['tfhka.document.service']
        doc_type, series = svc._get_document_type(inv), svc._get_series(inv)
        self.assertEqual(series, "INV")

    def test_100_get_buyer_empty_prefix_vat(self):
        partner = self.env['res.partner'].create({
            'name': 'Cliente Sin Prefijo',
            'vat': 'J12345679',
            'prefix_vat': False,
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





    # ------------------------------------------------------------------
    # _parse_partner_identification: tipo y número del RIF (tarea 90428,
    # HT-10). Una importación o la API pueden dejar la letra en ``vat``
    # mientras ``prefix_vat`` queda en «V» por defecto: el tercero con RIF J
    # viajaba como V.
    # ------------------------------------------------------------------

    def _identification_partner(self, vat, prefix_vat):
        return self.env['res.partner'].create({
            'name': 'Contacto RIF %s' % vat,
            'vat': vat,
            'prefix_vat': prefix_vat,
            'country_id': self.env.ref('base.ve').id,
        })

    def test_104a_identification_letter_matching_prefix_is_stripped(self):
        partner = self._identification_partner('J-50123457-0', 'J')
        result = self.env['tfhka.document.service']._parse_partner_identification(partner)
        self.assertEqual(result, ('J', '501234570'))

    def test_104b_identification_letter_conflicting_prefix_is_rejected(self):
        # El caso del staging: RIF J guardado en vat y prefijo V por defecto.
        partner = self._identification_partner('J501234570', 'V')
        with self.assertRaises(TfhkaDataError) as caught:
            self.env['tfhka.document.service']._parse_partner_identification(partner)
        message = caught.exception.args[0]
        self.assertIn(partner.display_name, message)
        self.assertIn('starts with J', message)
        self.assertIn('prefix is V', message)

    def test_104c_identification_number_must_be_digits(self):
        partner = self._identification_partner('5012A4570', 'J')
        with self.assertRaises(TfhkaDataError) as caught:
            self.env['tfhka.document.service']._parse_partner_identification(partner)
        self.assertIn('only digits', caught.exception.args[0])

    def test_104d_identification_digits_only_uses_prefix(self):
        partner = self._identification_partner('501234570', 'G')
        result = self.env['tfhka.document.service']._parse_partner_identification(partner)
        self.assertEqual(result, ('G', '501234570'))

    def test_104e_identification_passport_keeps_letters(self):
        # El pasaporte (P) es alfanumérico: no se le quita ni se valida la letra.
        partner = self._identification_partner('AB123456', 'P')
        result = self.env['tfhka.document.service']._parse_partner_identification(partner)
        self.assertEqual(result, ('P', 'AB123456'))

    def test_104g_identification_passport_keeps_leading_p(self):
        # P1234567 y 1234567 son pasaportes distintos.
        partner = self._identification_partner('P1234567', 'P')
        result = self.env['tfhka.document.service']._parse_partner_identification(partner)
        self.assertEqual(result, ('P', 'P1234567'))

    def test_104h_identification_foreign_partner_is_not_validated(self):
        # La letra y los dígitos son reglas del RIF: a un extranjero no se le
        # exigen, y viaja como antes (prefijo y número sin la letra inicial).
        partner = self._identification_partner('B12345678', 'V')
        partner.country_id = self.env.ref('base.es')
        service = self.env['tfhka.document.service']
        self.assertEqual(service._parse_partner_identification(partner), ('V', '12345678'))
        partner.vat = 'B12-34X'
        self.assertEqual(service._parse_partner_identification(partner), ('V', '1234X'))

    def test_104i_identification_partner_without_country_is_validated(self):
        partner = self._identification_partner('B12345678', 'V')
        partner.country_id = False
        with self.assertRaises(TfhkaDataError):
            self.env['tfhka.document.service']._parse_partner_identification(partner)

    def test_104f_buyer_with_conflicting_rif_blocks_digitalization(self):
        partner = self._identification_partner('J501234570', 'V')
        partner.write({'phone': '04141234567', 'email': 'rif@test.com', 'street': 'Calle'})
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        invoice.partner_id = partner
        with self.assertRaises(TfhkaDataError):
            self.env['tfhka.document.service']._get_fiscal_party(invoice)

    def test_105_call_tfhka_api_request_exception(self):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        with patch('requests.post') as mock_post:
            mock_post.side_effect = requests.exceptions.RequestException("Connection error")
            with self.assertRaises(UserError):
                self.env['tfhka.api.client']._request(inv.company_id, "emision", {})




    def test_109_get_document_identification_empty_recordset(self):
        # A diferencia de _prepare_tax_subtotals (ver test_173), acá el
        # propio método salta el cómputo de _get_currency_context cuando el
        # recordset viene vacío (ver el comentario al inicio de
        # _prepare_identification) precisamente para no reventar en
        # ensure_one(); el for interno tampoco itera, así que el resultado
        # es None en silencio, no una excepción.
        result = self.env['tfhka.document.service']._prepare_identification(
            self.env['account.move'].browse([]), "01", "1", ""
        )
        self.assertIsNone(result)






    def test_115_get_tax_subtotals_vef_no_taxes(self):
        vef = self.env.ref("base.VEF")
        self._force_company_currency(self.company, vef)
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": []}],
            currency_id=vef.id,
            foreign_currency_id=self.currency_usd.id,
            # O19: l10n_ve_invoice.action_post exige impuesto en cada linea,
            # asi que una factura sin impuestos no se puede confirmar. El
            # calculo de tax_totals no requiere estar confirmada.
            do_post=False,
        )
        service = self.env['tfhka.document.service']
        ctx = service._get_currency_context(inv)
        result = service._prepare_tax_subtotals(inv, ctx["document_currency"], ctx)
        self.assertEqual(result, [])

    def test_120_is_eligible_for_tfhka_wrong_move_type(self):
        misc_journal = self.env['account.journal'].create({
            'name': 'Miscelaneos Elegibilidad',
            'code': 'MSCE',
            'type': 'general',
            'company_id': self.company.id,
            'digital_invoice': True,
            'digital_invoice_provider': 'tfhka',
        })
        entry = self.env['account.move'].create({
            'move_type': 'entry',
            'journal_id': misc_journal.id,
            'date': fields.Date.today(),
        })
        self.assertFalse(entry._is_eligible_for_tfhka())

        self.journal.write({"digital_invoice": True, "digital_invoice_provider": "tfhka"})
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
            'date': fields.Date.today(),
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
        self.journal.write({"digital_invoice": True, "digital_invoice_provider": "tfhka"})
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
            # O19: la validacion de orden de emision compara
            # invoice_date_display (la fecha fiscal), no invoice_date.
            "invoice_date": fields.Date.today() - timedelta(days=3),
            "invoice_date_display": fields.Date.today() - timedelta(days=3),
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
        self.journal.write({"digital_invoice": True, "digital_invoice_provider": "tfhka"})
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            post_context={"move_action_post_alert": True},
        )
        inv._compute_invisible_check()
        self.assertFalse(inv.show_digital_invoice)
        self.assertTrue(inv.show_digital_debit_note)
        self.assertTrue(inv.show_digital_credit_note)

    def test_155_compute_invisible_check_digital_journal_credit_note(self):
        self.journal.write({"digital_invoice": True, "digital_invoice_provider": "tfhka"})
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
        self.journal.write({"digital_invoice": True, "digital_invoice_provider": "tfhka"})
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
    # Cobertura adicional: ir_module_module.py (guard de desinstalación)
    # ------------------------------------------------------------------

    def test_157_check_uninstall_rights_empty_recordset(self):
        # Recordset vacío: el for no itera, sale directo (12->exit).
        self.env['ir.module.module'].browse([])._check_tfhka_uninstall_rights()

    def test_158_check_uninstall_rights_other_modules_no_raise(self):
        # Módulos que no son el nuestro: la condición del if da False y el
        # for sigue de largo (13->12) sin lanzar AccessError.
        modules = self.env['ir.module.module'].search([('name', 'in', ['base', 'web'])])
        self.assertTrue(len(modules) >= 1)
        modules._check_tfhka_uninstall_rights()

    def test_159_button_uninstall_as_admin(self):
        from odoo.addons.base.models.ir_module import IrModuleModule as Module
        module = self.env['ir.module.module'].search(
            [('name', '=', 'l10n_ve_invoice_digital')], limit=1
        )
        admin_group = self.env.ref('l10n_ve_invoice_digital.group_l10n_ve_invoice_digital_admin')
        admin_user = self.env['res.users'].create({
            'name': 'TFHKA Admin Uninstall',
            'login': 'tfhka_admin_uninstall',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id, admin_group.id])],
        })
        with patch.object(Module, 'button_uninstall', return_value=True) as mock_super:
            module.with_user(admin_user).button_uninstall()
            mock_super.assert_called_once()

    def test_160_button_immediate_uninstall_as_admin(self):
        from odoo.addons.base.models.ir_module import IrModuleModule as Module
        module = self.env['ir.module.module'].search(
            [('name', '=', 'l10n_ve_invoice_digital')], limit=1
        )
        admin_group = self.env.ref('l10n_ve_invoice_digital.group_l10n_ve_invoice_digital_admin')
        admin_user = self.env['res.users'].create({
            'name': 'TFHKA Admin Immediate Uninstall',
            'login': 'tfhka_admin_immediate_uninstall',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id, admin_group.id])],
        })
        with patch.object(Module, 'button_immediate_uninstall', return_value=True) as mock_super:
            module.with_user(admin_user).button_immediate_uninstall()
            mock_super.assert_called_once()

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

    # ------------------------------------------------------------------
    # Tarea 90428: en modo «digitalizar con pago» el documento envía su
    # correlativo local, salvo que tenga un número reservado
    # (tfhka_batch_document_number: un lote, o la factura hija de terceros,
    # que reserva el siguiente al de su padre). El número aceptado queda en
    # tfhka_document_number y la factura no se renombra.
    # ------------------------------------------------------------------

    def _send_document_capturing_number(self, inv, last_number):
        service = 'odoo.addons.l10n_ve_invoice_digital.services.tfhka_document_service.TfhkaDocumentService'
        client = 'odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient'
        with patch(f'{client}.query_numbering', return_value=None), \
                patch(f'{client}.get_last_document_number', return_value=last_number), \
                patch(f'{service}.generate_document_data') as generate:
            self.env['tfhka.document.service'].send_document(inv)
        return generate.call_args.args[1]

    def test_163a_payment_mode_sends_local_sequence(self):
        self.company.digitalization_with_payment_tfhka = True
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        number = self._send_document_capturing_number(inv, 180003645)
        self.assertEqual(number, str(inv.sequence_number))

    def test_163b_payment_mode_reserved_number_wins(self):
        self.company.digitalization_with_payment_tfhka = True
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        inv.tfhka_batch_document_number = 3143
        number = self._send_document_capturing_number(inv, 180003645)
        self.assertEqual(number, "3143")

    def test_163c_payment_mode_success_keeps_name_and_stores_printer_number(self):
        self.company.digitalization_with_payment_tfhka = True
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        name = inv.name
        with patch(
            'odoo.addons.l10n_ve_invoice_digital.services.tfhka_document_service.TfhkaDocumentService._send_digitalization_email'
        ):
            self.env['tfhka.document.service']._register_success(
                inv, {"resultado": {"numeroControl": "00-00002898"}}, "3138"
            )
        self.assertEqual(inv.tfhka_document_number, "3138")
        self.assertEqual(inv._get_tfhka_document_number(), "3138")
        self.assertEqual(inv.name, name, "The local sequence must not be renamed in payment mode.")

    def test_163d_tfhka_document_number_falls_back_to_sequence(self):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        self.assertEqual(inv._get_tfhka_document_number(), str(inv.sequence_number))

    def test_163f_tfhka_document_number_is_cleared_with_is_digitalized(self):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        inv.write({"is_digitalized": True, "tfhka_document_number": "3138"})
        self.assertEqual(inv.tfhka_document_number, "3138")
        inv.is_digitalized = False
        self.assertFalse(inv.tfhka_document_number)
        self.assertEqual(inv._get_tfhka_document_number(), str(inv.sequence_number))

    def test_163g_migration_backfills_document_number(self):
        products = [{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        reserved, normal, pending, stored = (self._create_invoice(products=products) for _i in range(4))
        (reserved | normal | stored).write({"is_digitalized": True, "tfhka_document_number": False})
        reserved.tfhka_batch_document_number = 3143
        stored.tfhka_document_number = "77"
        self.env.flush_all()
        path = file_path(
            "l10n_ve_invoice_digital/migrations/20.0.1.0.4/post-tfhka_backfill_document_number.py"
        )
        runpy.run_path(path)["migrate"](self.env.cr, "20.0.1.0.1")
        self.env.invalidate_all()
        self.assertEqual(reserved.tfhka_document_number, "3143")
        self.assertEqual(normal.tfhka_document_number, str(normal.sequence_number))
        self.assertFalse(pending.tfhka_document_number)
        self.assertEqual(stored.tfhka_document_number, "77")

    def test_163e_credit_note_references_printer_number(self):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        inv.tfhka_document_number = "3138"
        credit = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            move_type="out_refund",
            reversed_entry_id=inv,
            do_post=False,
        )
        service = self.env['tfhka.document.service']
        ctx = service._get_currency_context(credit)
        ident = service._prepare_identification(credit, "02", "1", "", ctx)
        self.assertEqual(ident["numeroFacturaAfectada"], "3138")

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

    def test_165_send_document_adopts_odoo_sequence_when_factory_has_no_last_number(self):
        # Ticket #15552/#15590: UltimoDocumento devolviendo 0 (serie sin
        # documentos previos en la imprenta) se interpretaba como "el
        # siguiente numero es 1", pisando el correlativo que Odoo ya le
        # habia asignado a la factura.
        with patch(
            'odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient.get_last_document_number',
            return_value=0,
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
                    self.journal.sequence_id.number_next_actual = 251
                    inv = self._create_invoice(
                        products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
                    )
                    self.assertEqual(inv.sequence_number, 251)
                    inv.generate_document_digital()
                    self.assertTrue(inv.is_digitalized)

                    payload = mock_call.call_args.args[2]
                    document_number = payload["documentoElectronico"]["encabezado"][
                        "identificacionDocumento"
                    ]["numeroDocumento"]
                    self.assertEqual(document_number, "251")
                    # No se adopta el numero de The Factory (0+1=1): se
                    # conserva el correlativo de Odoo sin renombrar la factura.
                    self.assertTrue(inv.name.endswith("00000251"))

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
        # seller_id lo aporta binaural_seller, que no esta en depends. Lo que le
        # toca verificar a ESTE modulo no es el campo sino el cableado: que un
        # vendedor resuelto acabe en encabezado.vendedor. Se sustituye el helper
        # y se afirma sobre el payload, en vez de omitir el test.
        user = self.env["res.users"].create({"name": "Vendedor Test 2", "login": "vendedor_test_2"})
        seller = {"codigo": str(user.partner_id.id), "nombre": "Vendedor Test 2", "numCajero": ""}
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}]
        )
        with patch(
            'odoo.addons.l10n_ve_invoice_digital.services.tfhka_document_service.'
            'TfhkaDocumentService._get_seller',
            return_value=seller,
        ):
            self.env['tfhka.document.service'].generate_document_data(inv, "141", "01", "")
        self.assertTrue(inv.is_digitalized)
        emision_call = next(c for c in mock_call.call_args_list if c.args[1] == "emision")
        payload = emision_call.args[2]
        self.assertEqual(payload["documentoElectronico"]["encabezado"]["vendedor"], seller)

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
        emision_call = next(c for c in mock_call.call_args_list if c.args[1] == "emision")
        payload = emision_call.args[2]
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
        # Tarea 90430: la factura afectada no tiene IGTF cobrado, así que
        # montoFacturaAfectada es su total (en la moneda de la compañía), no
        # el total con el IGTF sugerido que l10n_ve_igtf publica igual en
        # foreign_amount_total_igtf (3 % más).
        self.assertFalse(((inv.tax_totals or {}).get("igtf") or {}).get("apply_igtf"))
        expected_affected = str(round(abs(inv.amount_total_signed), 2))

        ident_debit = self.env['tfhka.document.service']._prepare_identification(debit, "03", "144", "B")
        self.assertTrue(ident_debit["serieFacturaAfectada"])
        self.assertEqual(ident_debit["montoFacturaAfectada"], expected_affected)

        ident_credit = self.env['tfhka.document.service']._prepare_identification(credit, "02", "145", "B")
        self.assertTrue(ident_credit["serieFacturaAfectada"])
        self.assertEqual(ident_credit["montoFacturaAfectada"], expected_affected)

    def _fake_affected_document(self, tax_totals, currency, amount_total, amount_total_signed):
        return SimpleNamespace(
            tax_totals=tax_totals,
            currency_id=currency,
            company_id=SimpleNamespace(currency_id=self.company.currency_id),
            amount_total=amount_total,
            amount_total_signed=amount_total_signed,
        )

    def _affected_tax_totals(self, apply_igtf):
        # Lo que publica l10n_ve_igtf: el total con IGTF existe siempre; sin
        # IGTF cobrado (apply_igtf False) lleva un IGTF sugerido del 3 %.
        return {
            "igtf": {"apply_igtf": apply_igtf},
            "amount_total_igtf": 11374.50,
            "foreign_amount_total_igtf": 11374.50,
        }

    def test_169b_affected_amount_without_igtf_is_invoice_total(self):
        # Tarea 90430 (HT-04): NC y ND de una factura de 11.043,20 sin IGTF
        # mandaban 11.374,50 (11.043,20 x 1,03).
        service = self.env['tfhka.document.service']
        company_currency = self.company.currency_id
        other_currency = self.currency_usd if company_currency != self.currency_usd else self.currency_vef

        same = self._fake_affected_document(
            self._affected_tax_totals(False), company_currency, 11043.20, 11043.20
        )
        self.assertEqual(
            service._get_affected_document_amount(same, {"document_currency": company_currency}),
            "11043.2",
        )

        foreign = self._fake_affected_document(
            self._affected_tax_totals(False), other_currency, 11043.20, 11043.20
        )
        self.assertEqual(
            service._get_affected_document_amount(foreign, {"document_currency": other_currency}),
            "11043.2",
        )

    def test_169c_affected_amount_with_igtf_keeps_igtf_total(self):
        # Con IGTF cobrado se mantiene el total con IGTF: es lo que pagó el
        # cliente.
        service = self.env['tfhka.document.service']
        company_currency = self.company.currency_id
        other_currency = self.currency_usd if company_currency != self.currency_usd else self.currency_vef

        same = self._fake_affected_document(
            self._affected_tax_totals(True), company_currency, 11043.20, 11043.20
        )
        self.assertEqual(
            service._get_affected_document_amount(same, {"document_currency": company_currency}),
            "11374.5",
        )

        foreign = self._fake_affected_document(
            self._affected_tax_totals(True), other_currency, 11043.20, 11043.20
        )
        self.assertEqual(
            service._get_affected_document_amount(foreign, {"document_currency": other_currency}),
            "11374.5",
        )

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
        # multi_currency_invoice solo es valido si la tarifa NO esta en la
        # moneda base (lo exige un constraint del modelo). Con la compañia en
        # USD, como la deja setUp, activarlo revienta; el caso real es la
        # compañia venezolana en VEF facturando en divisa.
        self._force_company_currency(self.company, self.currency_vef)
        self.currency_vef.code_tfhka = "VES"
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            currency_id=self.currency_usd.id,
            foreign_currency_id=self.currency_usd.id,
        )
        # multi_currency_available exige que la tarifa difiera de la moneda
        # de la compañía (VEF, forzada arriba); se le asigna una tarifa en
        # USD explícitamente para habilitar el flag. No alcanza con la
        # tarifa por defecto del partner: _force_company_currency realinea
        # a VEF la moneda de TODAS las tarifas existentes (para que otros
        # tests no hereden una tarifa "en divisa" espuria), así que haría
        # falta una tarifa nueva, creada después, en una moneda distinta.
        usd_pricelist = self.env['product.pricelist'].create({
            'name': 'Tarifa USD test (171)',
            'currency_id': self.currency_usd.id,
        })
        inv.pricelist_id = usd_pricelist.id
        inv.multi_currency_invoice = True
        inv.line_currency_id = self.currency_usd.id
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

    def _fake_tax_record(
        self, tax_totals, igtf_percentage=3.0,
        currency_id=None, foreign_currency_id=None, company_currency_id=None,
    ):
        """Doble de prueba para aislar el armado del payload de la capa ORM.

        ``_prepare_tax_subtotals``/``_build_amounts`` necesitan ``ensure_one()``,
        ``tax_totals`` y ``company_id.igtf_percentage`` (este último para
        recalcular el IGTF en divisa, que ``l10n_ve_igtf`` no expone de forma
        fiable). Desde que esos métodos reciben la moneda a leer como
        parámetro explícito (en vez de un booleano ``foreign``) también hace
        falta exponer monedas reales para que ``currency == invoice.currency_id``
        /``invoice.foreign_currency_id``/``company_id.currency_id`` puedan
        compararse -- de ahí los tres parámetros de moneda, con defaults que
        cubren el caso "documento y compañía en VES, divisa en USD" salvo
        que el test necesite otra combinación (p. ej. IGTF, que exige
        distinguir compañía vs. documento para no leer el dato corrupto que
        publica ``l10n_ve_igtf`` en la clave equivocada). Compañía y divisa
        NO pueden coincidir por default: ``_get_tax_totals_keys``/
        ``_get_igtf_block`` comparan ``company_id.currency_id`` antes que
        ``foreign_currency_id``, así que si ambas fueran USD cualquier
        llamada pidiendo la divisa caería siempre en la rama de compañía.
        """
        currency_id = currency_id or self.currency_vef
        foreign_currency_id = foreign_currency_id or self.currency_usd
        company_currency_id = company_currency_id or self.currency_vef
        company = type("FakeCompany", (), {
            "igtf_percentage": igtf_percentage,
            "currency_id": company_currency_id,
        })()
        return type("FakeTaxRecord", (), {
            "tax_totals": tax_totals,
            "currency_id": currency_id,
            "foreign_currency_id": foreign_currency_id,
            "company_id": company,
            "ensure_one": lambda self: None,
        })()

    def _fake_amounts_record(
        self, tax_totals, lines=(), igtf_percentage=3.0,
        currency_id=None, foreign_currency_id=None, company_currency_id=None,
    ):
        """Doble de prueba para ``_build_amounts``.

        Además de ``tax_totals`` y la compañía, necesita ``invoice_line_ids``
        con ``_get_discount_lines()``/``mapped()`` para recalcular el
        descuento GLOBAL a partir de las líneas reconocidas como tales (ver
        ``_get_discount_amount``) -- ya no del % por línea. Cada ``line`` de
        ``lines`` es un dict de atributos; para representar una línea de
        descuento global se le pasa ``display_type="discount"`` explícito.
        """
        record = self._fake_tax_record(
            tax_totals, igtf_percentage, currency_id, foreign_currency_id, company_currency_id
        )
        fake_lines = [
            type("FakeLine", (), {"display_type": "product", **line})()
            for line in lines
        ]

        class FakeLines(list):
            def filtered(self, func):
                return FakeLines(item for item in self if func(item))

            def mapped(self, attr):
                return [getattr(item, attr) for item in self]

            def _get_discount_lines(self):
                return FakeLines(
                    item for item in self if getattr(item, "display_type", None) == "discount"
                )

        record.invoice_line_ids = FakeLines(fake_lines)
        return record

    def _fake_optional_field_record(self, **field_values):
        """Doble de prueba para métodos que hacen ``for record in invoice``
        y comprueban ``"campo" in record._fields`` antes de leerlo -- el
        patrón usado para campos opcionales que aporta otro módulo (p. ej.
        ``seller_id`` o ``guide_number``, de ``l10n_ve_stock_account``) y
        que no siempre está instalado.

        Cada kwarg se expone como campo declarado (presente en
        ``_fields``) con el valor dado, incluido ``False``, para poder
        simular "el campo existe pero está vacío" sin depender de que el
        módulo real esté instalado.
        """
        record = type("FakeOptionalFieldRecord", (), {
            "_fields": set(field_values.keys()),
            **field_values,
        })()
        return [record]

    def _amounts_tax_totals(self):
        return {
            "subtotals": [{"tax_groups": [
                {
                    "group_name": "IVA 16%",
                    "base_amount_currency": 100.0,
                    "tax_amount_currency": 16.0,
                    "base_amount_foreign_currency": 5.0,
                    "tax_amount_foreign_currency": 0.8,
                },
                {
                    "group_name": "Exento",
                    "base_amount_currency": 40.0,
                    "tax_amount_currency": 0.0,
                    "base_amount_foreign_currency": 2.0,
                    "tax_amount_foreign_currency": 0.0,
                },
            ]}],
            "total_amount_currency": 156.0,
            "total_amount_foreign_currency": 7.8,
        }

    def test_182_build_amounts_splits_taxed_and_exempt_base(self):
        record = self._fake_amounts_record(self._amounts_tax_totals())
        amounts = self.env['tfhka.document.service']._build_amounts(
            record, record.currency_id, {"rate": 1.0}
        )
        self.assertEqual(amounts["montoGravadoTotal"], "100.0")
        self.assertEqual(amounts["montoExentoTotal"], "40.0")
        # gravado + exento debe cuadrar siempre con el subtotal reportado.
        self.assertEqual(amounts["subtotal"], "140.0")
        self.assertEqual(amounts["totalIVA"], "16.0")
        self.assertEqual(amounts["montoTotalConIVA"], "156.0")

    def test_182b_build_amounts_absorbs_negative_bucket_from_discount_group(self):
        # Caso real: la línea de descuento global cae en "Exento" (0%),
        # distinto del IVA 16% de las líneas reales, y no hay ningún otro
        # monto exento que la compense -- montoExentoTotal queda negativo y
        # TFHKA lo rechaza (código 203, "no cumple con el formato correcto").
        # El sobrante se traslada al otro bucket para no alterar el neto.
        tax_totals = {
            "subtotals": [{"tax_groups": [
                {"group_name": "IVA 16%", "base_amount_currency": 1000.0, "tax_amount_currency": 160.0},
                {"group_name": "Exento", "base_amount_currency": -300.0, "tax_amount_currency": 0.0},
            ]}],
            "total_amount_currency": 860.0,
        }
        record = self._fake_amounts_record(tax_totals)
        amounts = self.env['tfhka.document.service']._build_amounts(
            record, record.currency_id, {"rate": 1.0}
        )
        self.assertEqual(amounts["montoExentoTotal"], "0.0")
        self.assertEqual(amounts["montoGravadoTotal"], "700.0")
        # El neto (subtotal) no cambia: sigue reflejando el descuento.
        self.assertEqual(amounts["subtotal"], "700.0")

    def test_183_build_amounts_recomputes_discount_from_lines(self):
        # Sin línea de descuento global: no se reportan esas claves.
        record = self._fake_amounts_record(self._amounts_tax_totals(), lines=())
        amounts = self.env['tfhka.document.service']._build_amounts(
            record, record.currency_id, {"rate": 1.0}
        )
        self.assertNotIn("totalDescuento", amounts)
        self.assertNotIn("subtotalAntesDescuento", amounts)

        # Con una línea de descuento global (display_type="discount", el
        # criterio de _get_discount_lines()) de -10: el descuento se suma de
        # vuelta al subtotal.
        record = self._fake_amounts_record(
            self._amounts_tax_totals(),
            lines=[{"display_type": "discount", "price_subtotal": -10.0}],
        )
        amounts = self.env['tfhka.document.service']._build_amounts(
            record, record.currency_id, {"rate": 1.0}
        )
        self.assertEqual(amounts["totalDescuento"], "10.0")
        self.assertEqual(amounts["subtotalAntesDescuento"], "150.0")

    def test_184_build_amounts_foreign_uses_foreign_keys_and_recomputed_igtf(self):
        tax_totals = self._amounts_tax_totals()
        tax_totals["igtf"] = {
            "apply_igtf": True,
            "name": "3.0 %",
            "igtf_base_amount": 156.0,
            "igtf_amount": 4.68,
            "foreign_igtf_base_amount": 7.8,
            # Valor corrupto que l10n_ve_igtf publica; debe ignorarse.
            "foreign_igtf_amount": 999.0,
        }
        record = self._fake_amounts_record(tax_totals, lines=())
        # Compañía == moneda de la factura (default), distinta de la alterna:
        # _get_igtf_block convierte igtf_base_amount/igtf_amount con la tasa
        # en vez de leer el foreign_igtf_amount corrupto (999.0).
        amounts = self.env['tfhka.document.service']._build_amounts(
            record, record.foreign_currency_id, {"rate": 20}
        )
        self.assertEqual(amounts["montoGravadoTotal"], "5.0")
        self.assertEqual(amounts["montoExentoTotal"], "2.0")
        self.assertEqual(amounts["montoTotalConIVA"], "7.8")
        # totalAPagar = total + IGTF recalculado (156/20=7.8 de base, 4.68/20
        # =0.234->0.23 de IGTF; 7.8+0.23=8.03).
        self.assertEqual(amounts["totalAPagar"], "8.03")

    def test_173_prepare_tax_subtotals_empty_recordset(self):
        # La firma nueva exige un único registro: con un recordset vacío
        # ensure_one() debe fallar en vez de devolver None silenciosamente.
        # currency/ctx no se llegan a usar -- el crash ocurre antes, en
        # ensure_one() -- así que cualquier valor sirve.
        with self.assertRaises(ValueError):
            self.env['tfhka.document.service']._prepare_tax_subtotals(
                self.env['account.move'].browse([]), self.currency_usd, {"rate": 1.0}
            )

    def test_174_prepare_tax_subtotals_local_branch_subtotal_group(self):
        fake = self._fake_tax_record({
            "subtotals": [{"tax_groups": [
                {
                    "group_name": "IVA 16%",
                    "base_amount_currency": 100.0,
                    "tax_amount_currency": 16.0,
                    "base_amount_foreign_currency": 2.0,
                    "tax_amount_foreign_currency": 0.32,
                },
            ]}],
        })
        result = self.env['tfhka.document.service']._prepare_tax_subtotals(
            fake, fake.currency_id, {"rate": 1.0}
        )
        self.assertEqual(result[0]["codigoTotalImp"], "G")
        self.assertEqual(result[0]["baseImponibleImp"], "100.0")
        self.assertEqual(result[0]["valorTotalImp"], "16.0")

    def test_175_prepare_tax_subtotals_foreign_currency_amounts(self):
        # La misma lista de grupos, leída por las claves de la moneda alterna.
        fake = self._fake_tax_record({
            "subtotals": [{"tax_groups": [
                {
                    "group_name": "IVA 16%",
                    "base_amount_currency": 100.0,
                    "tax_amount_currency": 16.0,
                    "base_amount_foreign_currency": 2.0,
                    "tax_amount_foreign_currency": 0.32,
                },
            ]}],
        })
        result = self.env['tfhka.document.service']._prepare_tax_subtotals(
            fake, fake.foreign_currency_id, {"rate": 1.0}
        )
        self.assertEqual(result[0]["baseImponibleImp"], "2.0")
        self.assertEqual(result[0]["valorTotalImp"], "0.32")

    def test_176_prepare_tax_subtotals_includes_igtf_in_both_currencies(self):
        # El IGTF de cada bloque se expresa en la moneda de ESE bloque.
        # El bloque en moneda de la compañia (VEF, que aqui coincide con la del
        # documento) sale de las claves foreign_igtf_*, que es donde
        # l10n_ve_igtf publica los importes en moneda de la compañia pese al
        # nombre. El bloque en divisa se reexpresa con la tasa: 116 / 40 = 2.9
        # de base y 3.48 / 40 = 0.087 -> 0.09 de IGTF.
        tax_totals = {
            "subtotals": [{"tax_groups": [
                {
                    "group_name": "IVA 16%",
                    "base_amount_currency": 100.0,
                    "tax_amount_currency": 16.0,
                    "base_amount_foreign_currency": 2.5,
                    "tax_amount_foreign_currency": 0.4,
                },
            ]}],
            "total_amount_currency": 116.0,
            "total_amount_foreign_currency": 2.9,
            "igtf": {
                "apply_igtf": True,
                "name": "3.0 %",
                "igtf_base_amount": 116.0,
                "igtf_amount": 3.48,
                # Moneda de la compañia (VEF): mismo importe, porque en este
                # fixture la compañia y el documento comparten moneda.
                "foreign_igtf_base_amount": 116.0,
                "foreign_igtf_amount": 3.48,
            },
        }
        service = self.env['tfhka.document.service']
        local_fake = self._fake_tax_record(tax_totals)

        # Local: se pide en la moneda de la factura, distinta de la moneda de
        # la compañía en este doble -- así _get_igtf_block lee igtf_base_amount
        # /igtf_amount directos (116.0/3.48), sin pasar por la conversión.
        local_fake = self._fake_tax_record(tax_totals, company_currency_id=self.currency_usd)
        local = service._prepare_tax_subtotals(
            local_fake, local_fake.currency_id, {"rate": 1.0}, include_igtf=True
        )
        local_igtf = next(t for t in local if t["codigoTotalImp"] == "IGTF")
        self.assertEqual(local_igtf["baseImponibleImp"], "116.0")
        self.assertEqual(local_igtf["valorTotalImp"], "3.48")

        # Foreign: se pide en la moneda alterna; aquí la compañía SÍ coincide
        # con la moneda de la factura, así que _get_igtf_block convierte
        # igtf_base_amount/igtf_amount con la tasa (116/40=2.9, 3.48/40=0.087
        # -> 0.09), en vez de leer los foreign_igtf_* corruptos.
        foreign_fake = self._fake_tax_record(tax_totals, company_currency_id=self.currency_vef)
        foreign = service._prepare_tax_subtotals(
            foreign_fake, foreign_fake.foreign_currency_id, {"rate": 40}, include_igtf=True
        )
        foreign_igtf = next(t for t in foreign if t["codigoTotalImp"] == "IGTF")
        self.assertEqual(foreign_igtf["baseImponibleImp"], "2.9")
        self.assertEqual(foreign_igtf["valorTotalImp"], "0.09")

    def test_176b_prepare_tax_subtotals_unknown_group_raises(self):
        fake = self._fake_tax_record({
            "subtotals": [{"tax_groups": [
                {"group_name": "IVA 5%", "base_amount_currency": 100.0, "tax_amount_currency": 5.0},
            ]}],
        })
        with self.assertRaises(UserError):
            self.env['tfhka.document.service']._prepare_tax_subtotals(
                fake, fake.currency_id, {"rate": 1.0}
            )

    def test_176c_prepare_tax_subtotals_skips_negative_group(self):
        # Un grupo de impuesto negativo solo puede venir de una línea de
        # descuento global con un impuesto propio, distinto del de las
        # líneas reales (caso real: producto en IVA 16%, línea de descuento
        # en IVA 31%). Ese descuento ya se reporta a nivel de documento, así
        # que el grupo se omite en vez de mandarle a TFHKA una base/valor
        # negativo (rechazado con código 203).
        fake = self._fake_tax_record({
            "subtotals": [{"tax_groups": [
                {"group_name": "IVA 16%", "base_amount_currency": 100.0, "tax_amount_currency": 16.0},
                {"group_name": "IVA 31%", "base_amount_currency": -20.0, "tax_amount_currency": -6.2},
            ]}],
        })
        result = self.env['tfhka.document.service']._prepare_tax_subtotals(
            fake, fake.currency_id, {"rate": 1.0}
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["codigoTotalImp"], "G")
        self.assertEqual(result[0]["baseImponibleImp"], "100.0")
        self.assertEqual(result[0]["valorTotalImp"], "16.0")

    def _create_sale_tax(self, group_name, rate):
        tax_group = self.env['account.tax.group'].create({
            'name': group_name,
            'company_id': self.company.id,
            'country_id': self.env.ref('base.ve').id,
        })
        return self.env['account.tax'].create({
            'name': f"{group_name} venta",
            'tax_group_id': tax_group.id,
            'country_id': self.env.ref('base.ve').id,
            'company_id': self.company.id,
            'amount': rate,
            'amount_type': 'percent',
            'type_tax_use': 'sale',
        })

    def test_176d_tax_groups_mapped_by_rate_not_by_name(self):
        # Tarea 90429: con el plan venezolano en inglés los grupos se llaman
        # «VAT 0%» y «VAT 8%», y el envío fallaba con «The tax group VAT 0%
        # has no TFHKA equivalent configured». El código y la alícuota salen
        # de la alícuota de los impuestos del grupo, no de su nombre.
        vat0 = self._create_sale_tax("VAT 0%", 0)
        vat8 = self._create_sale_tax("VAT 8%", 8)
        inv = self._create_invoice(
            products=[
                {"product_id": self.product.id, "price_unit": 100, "tax_ids": [vat8.id]},
                {"product_id": self.product.id, "price_unit": 40, "tax_ids": [vat0.id]},
            ],
            do_post=False,
        )
        service = self.env['tfhka.document.service']
        ctx = service._get_currency_context(inv)

        result = service._prepare_tax_subtotals(inv, inv.currency_id, ctx)
        by_code = {item["codigoTotalImp"]: item for item in result}
        self.assertEqual(set(by_code), {"E", "R"})
        self.assertEqual(by_code["R"]["alicuotaImp"], "8.0")
        self.assertEqual(by_code["R"]["baseImponibleImp"], "100.0")
        self.assertEqual(by_code["R"]["valorTotalImp"], "8.0")
        self.assertEqual(by_code["E"]["alicuotaImp"], "0.0")
        self.assertEqual(by_code["E"]["baseImponibleImp"], "40.0")

        # El grupo al 0 % cuenta como exento en los totales aunque no se
        # llame «Exento» ni «IVA 0%».
        amounts = service._build_amounts(inv, inv.currency_id, ctx)
        self.assertEqual(amounts["montoExentoTotal"], "40.0")
        self.assertEqual(amounts["montoGravadoTotal"], "100.0")

    def test_176e_tax_group_rate_from_taxes_wins_over_name(self):
        # Un grupo renombrado por el cliente se resuelve por sus impuestos;
        # el nombre solo cuenta cuando el grupo no trae sus impuestos.
        service = self.env['tfhka.document.service']
        renamed = {"group_name": "Impuesto general", "involved_tax_ids": self.tax_iva16.ids}
        self.assertEqual(service._get_tax_group_tfhka_code(renamed), "G")
        self.assertFalse(service._is_exempt_tax_group(renamed))

        misleading = {"group_name": "Exento", "involved_tax_ids": self.tax_iva16.ids}
        self.assertEqual(service._get_tax_group_tfhka_code(misleading), "G")

        without_taxes = {"group_name": "IVA 0%"}
        self.assertEqual(service._get_tax_group_tfhka_code(without_taxes), "E")
        self.assertTrue(service._is_exempt_tax_group(without_taxes))

    def test_176f_tax_group_with_mixed_rates_falls_back_to_name(self):
        # Dos alícuotas en un mismo grupo no dan una alícuota única: se usa el
        # nombre como respaldo y, si tampoco se reconoce, el envío se detiene.
        vat8 = self._create_sale_tax("VAT 8%", 8)
        service = self.env['tfhka.document.service']
        mixed_ids = (self.tax_iva16 | vat8).ids

        self.assertEqual(
            service._get_tax_group_tfhka_code({"group_name": "IVA 16%", "involved_tax_ids": mixed_ids}),
            "G",
        )
        self.assertIsNone(
            service._get_tax_group_tfhka_code({"group_name": "Mixto", "involved_tax_ids": mixed_ids})
        )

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

    def test_177b_prepare_detail_lines_excludes_recognized_discount_line(self):
        # La línea de descuento global (ver _get_discount_amount) es
        # display_type == 'product' con precio negativo -- se excluye de
        # detallesItems para no duplicarla ni mandarle a TFHKA un ítem con
        # monto negativo (código 203). _get_discount_lines() se parchea acá
        # porque su reconocimiento real depende de mecanismos (asistente de
        # descuento global, sale_discount_product_id, POS, loyalty) fuera
        # del alcance de este test unitario.
        discount_product = self.env['product.product'].create({
            'name': 'Descuento Global',
            'type': 'service',
        })
        is_discount_line = lambda line: line.product_id == discount_product
        with patch(
            "odoo.addons.account.models.account_move_line.AccountMoveLine._get_discount_lines",
            lambda lines: lines.filtered(is_discount_line),
        ):
            invoice = self._create_invoice(
                products=[
                    {"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]},
                    {"product_id": discount_product.id, "price_unit": -20, "tax_ids": [self.tax_iva16.id]},
                ],
            )
            details = self.env['tfhka.document.service']._prepare_detail_lines(invoice)
            totals, _foreign = self.env['tfhka.document.service']._prepare_totals(invoice)

        self.assertEqual(len(details), 1)
        self.assertEqual(details[0]["descripcion"], self.product.name)
        # nroItems debe cuadrar con detallesItems: tampoco cuenta la línea de
        # descuento.
        self.assertEqual(totals["nroItems"], "1")
        # El descuento se reporta a nivel de documento, no como ítem.
        self.assertEqual(totals["totalDescuento"], "20.0")

    def test_178_get_seller_empty_recordset(self):
        result = self.env['tfhka.document.service']._get_seller(self.env['account.move'].browse([]))
        self.assertIsNone(result)

    def test_179_build_payment_info_multi_currency_ves_payment(self):
        # Igual que test_171: el flag multi-moneda exige compañia en VEF y
        # documento en divisa.
        self._force_company_currency(self.company, self.currency_vef)
        self.currency_vef.code_tfhka = "VES"
        pay = self._create_payment()
        pay.currency_id = self.currency_vef
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            currency_id=self.currency_usd.id,
            foreign_currency_id=self.currency_usd.id,
        )
        # Misma necesidad que test_171: una tarifa en USD distinta de la
        # moneda de la compañía (VEF, forzada arriba) para habilitar
        # multi_currency_invoice.
        usd_pricelist = self.env['product.pricelist'].create({
            'name': 'Tarifa USD test (179)',
            'currency_id': self.currency_usd.id,
        })
        invoice.pricelist_id = usd_pricelist.id
        invoice.multi_currency_invoice = True
        invoice.line_currency_id = self.currency_usd.id
        info = self.env['tfhka.document.service']._build_payment_info(invoice, pay)
        # El pago se hizo en VES, así que "moneda" es el código de ESA
        # moneda, no el de la compañía (que aquí también es VEF, pero por
        # coincidencia -- lo que importa es la moneda del pago).
        self.assertEqual(info["moneda"], self.currency_vef.code_tfhka)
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
        # Con el cuadro de pago y un pago en divisa conciliado,
        # _compute_multi_currency_invoice_lock fuerza multi_currency_invoice.
        # Eso exige que exista una segunda moneda real: con la compañia en USD
        # (como la deja setUp) el propio pago en USD seria la moneda base y
        # _get_currency_context aborta. El caso real es la compañia en VEF.
        self._force_company_currency(self.company, self.currency_vef)
        self.currency_vef.code_tfhka = "VES"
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
        # El pago conciliado en USD activa multi_currency_invoice
        # automáticamente (_apply_payment_driven_multi_currency); con la
        # compañía en su USD por defecto eso no representa ninguna divisa
        # real, así que se fuerza a VES (y su moneda extranjera a USD, para
        # que _resolve_foreign_rate use foreign_rate en vez de buscar una
        # tasa en res.currency.rate).
        self._force_company_currency(self.company, self.currency_vef)
        self.company.foreign_currency_id = self.currency_usd.id
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}]
        )
        inv.show_payment_box = True
        pay = self._create_payment(amount=100)
        inv.invoice_payments_widget = {"content": [{"account_payment_id": pay.id}]}
        # El pago solo está simulado en el widget: no hay nada conciliado que
        # cuadrar. Ese control se prueba en test_190b y siguientes.
        service = self.env['tfhka.document.service']
        with patch.object(type(service), "_check_payment_forms_total") as check_total:
            totals, _foreign = service._prepare_totals(inv)
        check_total.assert_called_once()
        self.assertIn("formasPago", totals)
        self.assertEqual(totals["formasPago"][0]["forma"], code)

    # ------------------------------------------------------------------
    # formasPago: asiento manual (account.move) como forma de pago
    # ------------------------------------------------------------------

    def _create_manual_entry(self, amount=100.0, journal=None):
        """Asiento contable manual balanceado (move_type='entry'), como el
        que alguien usaría para registrar un pago sin pasar por
        account.payment."""
        journal = journal or self.cross_journal
        entry = self.env['account.move'].create({
            'move_type': 'entry',
            'journal_id': journal.id,
            'line_ids': [
                Command.create({
                    'account_id': self.acc_receivable.id,
                    'debit': 0.0,
                    'credit': amount,
                }),
                Command.create({
                    'account_id': self.acc_income.id,
                    'debit': amount,
                    'credit': 0.0,
                }),
            ],
        })
        entry.action_post()
        return entry

    def test_182b_prepare_payments_with_manual_entry(self):
        payment_method_tfhka = self.env['payment.method.tfhka'].create({
            'code': 'MZ',
            'description': 'Neteo Manual',
        })
        self.cross_journal.payment_method_code = payment_method_tfhka
        entry = self._create_manual_entry(amount=50.0)
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}]
        )
        invoice.invoice_payments_widget = {"content": [{
            "account_payment_id": False,
            "move_id": entry.id,
            "amount": 50.0,
            "currency_id": self.currency_usd.id,
        }]}
        methods = self.env['tfhka.document.service']._prepare_payments(invoice)
        self.assertEqual(len(methods), 1)
        self.assertEqual(methods[0]["forma"], "MZ")
        self.assertEqual(methods[0]["descripcion"], "Neteo Manual")
        self.assertEqual(methods[0]["monto"], "50.0")

    def test_182c_prepare_payments_excludes_other_invoice_netting(self):
        # La contraparte conciliada es OTRA factura (netting entre
        # documentos fiscales), no un asiento manual -- no debe reportarse
        # como forma de pago.
        other_invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 50, "tax_ids": [self.tax_iva16.id]}]
        )
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}]
        )
        invoice.invoice_payments_widget = {"content": [{
            "account_payment_id": False,
            "move_id": other_invoice.id,
            "amount": 50.0,
            "currency_id": self.currency_usd.id,
        }]}
        methods = self.env['tfhka.document.service']._prepare_payments(invoice)
        self.assertEqual(methods, [])

    # ------------------------------------------------------------------
    # Tarea 90605 (HT-06): pagos sin asiento y suma de formasPago
    # ------------------------------------------------------------------

    def _posted_invoice(self, price=100):
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": price, "tax_ids": [self.tax_iva16.id]}],
            post_context={"move_action_post_alert": True},
        )
        self.assertEqual(invoice.state, "posted")
        return invoice

    def _reconcile_with_entry(self, invoice, amount):
        """Cobro real: asiento que acredita la cuenta por cobrar del cliente,
        conciliado con la factura."""
        entry = self.env["account.move"].create({
            "move_type": "entry",
            "journal_id": self.cross_journal.id,
            "line_ids": [
                Command.create({
                    "account_id": invoice.line_ids.filtered(
                        lambda line: line.account_type == "asset_receivable"
                    ).account_id.id,
                    "partner_id": invoice.partner_id.id,
                    "credit": amount,
                }),
                Command.create({"account_id": self.acc_income.id, "debit": amount}),
            ],
        })
        entry.action_post()
        (entry.line_ids + invoice.line_ids).filtered(
            lambda line: line.account_type == "asset_receivable"
        ).reconcile()
        return entry

    def test_190a_payment_without_entry_blocks_payment_forms(self):
        """Pago como PAY00020 en el staging: su método de pago no tiene
        cuenta, así que al confirmarlo Odoo 20 no genera asiento y queda
        ligado a la factura solo por matched_payment_ids."""
        manual_in = self.env.ref("account.account_payment_method_manual_in")
        cash_journal = self.env["account.journal"].create({
            "name": "Efectivo Bs. sin cuenta",
            "type": "cash",
            "code": "EFT90",
            "company_id": self.company.id,
        })
        no_account_line = self.env["account.payment.method.line"].create({
            "name": "Efectivo sin cuenta",
            "journal_id": cash_journal.id,
            "payment_method_id": manual_in.id,
            "payment_type": "inbound",
        })
        no_account_line.payment_account_id = False
        invoice = self._posted_invoice()
        # Sin la contabilidad de Enterprise (como en esta base de pruebas),
        # account.payment.create le pone siempre una cuenta de respaldo; con
        # ella (como en el staging) no. Se simula esa condición con el mismo
        # indicador que mira Odoo.
        with patch.object(
            type(self.env["account.move"]), "_get_invoice_in_payment_state", return_value="in_payment"
        ):
            payment = self.env["account.payment"].create({
                "payment_type": "inbound",
                "partner_type": "customer",
                "partner_id": self.partner.id,
                "amount": 40,
                "journal_id": cash_journal.id,
                "payment_method_line_id": no_account_line.id,
                "date": fields.Date.today(),
                "invoice_ids": [Command.link(invoice.id)],
            })
            payment.action_post()
        self.assertEqual(payment.state, "paid")
        self.assertFalse(payment.move_id, "Without a payment account Odoo 20 creates no journal entry.")
        self.assertIn(payment, invoice.matched_payment_ids)

        with self.assertRaises(TfhkaDataError) as error:
            self.env["tfhka.document.service"]._prepare_payments(invoice)
        self.assertIn(payment.name or payment.display_name, str(error.exception))
        self.assertIn(cash_journal.display_name, str(error.exception))

        # Un pago cancelado sin asiento no cuenta.
        payment.action_cancel()
        self.env["tfhka.document.service"]._prepare_payments(invoice)

    def test_190b_payment_forms_total_matches_paid_amount(self):
        invoice = self._posted_invoice()
        self._reconcile_with_entry(invoice, 116.0)
        service = self.env["tfhka.document.service"]
        service._check_payment_forms_total(invoice, [{"monto": "60.0"}, {"monto": "56.0"}], 0.0)
        # Pago parcial: lo pagado es lo conciliado, no el total de la factura.
        partial = self._posted_invoice()
        self._reconcile_with_entry(partial, 50.0)
        service._check_payment_forms_total(partial, [{"monto": "50.0"}], 0.0)

    def test_190c_payment_forms_total_missing_payment_blocks(self):
        invoice = self._posted_invoice()
        self._reconcile_with_entry(invoice, 116.0)
        with self.assertRaises(TfhkaDataError) as error:
            self.env["tfhka.document.service"]._check_payment_forms_total(
                invoice, [{"monto": "40.0"}, {"monto": "36.0"}], 0.0
            )
        self.assertIn(invoice.display_name, str(error.exception))

    def test_190d_payment_forms_total_counts_igtf_and_foreign_rate(self):
        """El IGTF viaja dentro del pago en divisa; la forma en divisa se
        convierte con su tipoCambio (redondeado a 4 decimales)."""
        invoice = self._posted_invoice()
        self._reconcile_with_entry(invoice, 116.0)
        service = self.env["tfhka.document.service"]
        service._check_payment_forms_total(invoice, [{"monto": "119.48"}], 3.48)
        service._check_payment_forms_total(
            invoice, [{"monto": "56.0"}, {"monto": "1.5", "tipoCambio": "40.0000"}], 0.0
        )
        with self.assertRaises(TfhkaDataError):
            service._check_payment_forms_total(invoice, [{"monto": "116.0"}], 3.48)

    def test_190e_payment_forms_total_ignores_credit_note_netting(self):
        invoice = self._posted_invoice()
        refund = self._create_invoice(
            move_type="out_refund",
            products=[{"product_id": self.product.id, "price_unit": 50, "tax_ids": [self.tax_iva16.id]}],
            post_context={"move_action_post_alert": True},
        )
        self.assertEqual(refund.state, "posted")
        (invoice.line_ids + refund.line_ids).filtered(
            lambda line: line.account_type == "asset_receivable"
        ).reconcile()
        self._reconcile_with_entry(invoice, 58.0)
        # 116 = 58 de la nota de crédito (no es forma de pago) + 58 cobrados.
        self.env["tfhka.document.service"]._check_payment_forms_total(invoice, [{"monto": "58.0"}], 0.0)

    def test_190f_prepare_totals_blocks_unreported_payment(self):
        invoice = self._posted_invoice()
        self._reconcile_with_entry(invoice, 116.0)
        invoice.show_payment_box = True
        with patch(
            "odoo.addons.l10n_ve_invoice_digital.services.tfhka_document_service.TfhkaDocumentService._prepare_payments",
            return_value=False,
        ):
            with self.assertRaises(TfhkaDataError):
                self.env["tfhka.document.service"]._prepare_totals(invoice)

    def test_190g_prepare_payments_no_longer_swallows_errors(self):
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}]
        )
        pay = self._create_payment(amount=100)
        invoice.invoice_payments_widget = {"content": [{"account_payment_id": pay.id}]}
        with patch(
            "odoo.addons.l10n_ve_invoice_digital.services.tfhka_document_service.TfhkaDocumentService._build_payment_info",
            side_effect=ValueError("boom"),
        ):
            with self.assertRaises(TfhkaDataError) as error:
                self.env["tfhka.document.service"]._prepare_payments(invoice)
        self.assertIn("boom", str(error.exception))

    def test_182d_prepare_payments_excludes_exchange_difference(self):
        # La conciliación multi-moneda genera automáticamente un asiento de
        # diferencia de cambio (move_type='entry' también) -- el propio
        # widget lo marca con is_exchange, y debe excluirse sin importar
        # que sea un asiento manual válido en otros aspectos.
        entry = self._create_manual_entry(amount=1.0)
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}]
        )
        invoice.invoice_payments_widget = {"content": [{
            "account_payment_id": False,
            "move_id": entry.id,
            "amount": 1.0,
            "currency_id": self.currency_usd.id,
            "is_exchange": True,
        }]}
        methods = self.env['tfhka.document.service']._prepare_payments(invoice)
        self.assertEqual(methods, [])

    def test_182f_prepare_payments_advance_cross_uses_original_payment_journal(self):
        # Tarea 90427 (HT-07): el anticipo aplicado con «Agregar» se concilia
        # a través de un asiento de cruce del diario de anticipos, sin
        # account.payment y sin código de forma de pago. La forma de pago es
        # la del diario por donde entró el anticipo (Banesco, 02), y el monto
        # es lo aplicado a esta factura, no el anticipo completo.
        banesco = self.env['payment.method.tfhka'].search([('code', '=', '02')], limit=1)
        self.assertTrue(banesco, "la forma de pago 02 viene en los datos del módulo")
        self.bank_journal_usd.payment_method_code = banesco
        self.assertFalse(self.cross_journal.payment_method_code)
        advance = self._create_payment(amount=100)

        cross = self._create_manual_entry(amount=60.0, journal=self.cross_journal)
        cross.write({
            'origin_payment_advanced_payment_id': advance.id,
            'is_advance_move': True,
        })
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}]
        )
        invoice.invoice_payments_widget = {"content": [{
            "account_payment_id": False,
            "move_id": cross.id,
            "amount": 60.0,
            "currency_id": self.currency_usd.id,
        }]}

        methods = self.env['tfhka.document.service']._prepare_payments(invoice)
        self.assertEqual(len(methods), 1)
        self.assertEqual(methods[0]["forma"], "02")
        self.assertEqual(methods[0]["descripcion"], banesco.description)
        self.assertEqual(methods[0]["monto"], "60.0")

    def test_182h_prepare_payments_reconciled_advance_cross(self):
        # Igual que 182f, pero con la conciliación real: el widget de pagos lo
        # arma Odoo desde el parcial entre la CxC de la factura y la del cruce.
        banesco = self.env['payment.method.tfhka'].search([('code', '=', '02')], limit=1)
        self.assertTrue(banesco, "la forma de pago 02 viene en los datos del módulo")
        self.bank_journal_usd.payment_method_code = banesco
        advance = self._create_payment(amount=100)
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}],
            currency_id=self.company.currency_id.id,
            post_context={"move_action_post_alert": True},
        )
        self.assertEqual(invoice.state, "posted")
        invoice_line = invoice.line_ids.filtered(lambda l: l.account_type == "asset_receivable")
        # Cruce como el de l10n_ve_igtf: CxC del cliente contra la cuenta del
        # anticipo, en el diario de anticipos y ligado al pago de anticipo.
        cross = self.env['account.move'].create({
            'move_type': 'entry',
            'journal_id': self.cross_journal.id,
            'ref': 'CRUCE DE ANTICIPO',
            'is_advance_move': True,
            'origin_payment_advanced_payment_id': advance.id,
            'line_ids': [
                Command.create({
                    'account_id': invoice_line.account_id.id,
                    'partner_id': invoice.partner_id.id,
                    'debit': 0.0,
                    'credit': 50.0,
                }),
                Command.create({
                    'account_id': self.acc_income.id,
                    'partner_id': invoice.partner_id.id,
                    'debit': 50.0,
                    'credit': 0.0,
                }),
            ],
        })
        cross.action_post()
        cross_line = cross.line_ids.filtered(lambda l: l.account_id == invoice_line.account_id)
        (invoice_line + cross_line).reconcile()
        invoice.invalidate_recordset()

        content = (invoice.invoice_payments_widget or {}).get("content", [])
        self.assertEqual(len(content), 1)
        self.assertFalse(content[0].get("account_payment_id"))

        methods = self.env['tfhka.document.service']._prepare_payments(invoice)
        self.assertEqual(len(methods), 1)
        self.assertEqual(methods[0]["forma"], "02")
        self.assertEqual(methods[0]["monto"], "50.0")

    def test_182g_prepare_payments_manual_entry_keeps_its_journal(self):
        # Un asiento manual que no viene de un anticipo sigue tomando la
        # forma de pago de su propio diario: sin código, la forma queda
        # vacía y la validación de formasPago lo detiene como antes.
        entry = self._create_manual_entry(amount=50.0, journal=self.cross_journal)
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}]
        )
        invoice.invoice_payments_widget = {"content": [{
            "account_payment_id": False,
            "move_id": entry.id,
            "amount": 50.0,
            "currency_id": self.currency_usd.id,
        }]}
        methods = self.env['tfhka.document.service']._prepare_payments(invoice)
        self.assertEqual(len(methods), 1)
        self.assertEqual(methods[0]["forma"], "")

    def test_182e_build_payment_info_from_move_foreign_currency(self):
        self._force_company_currency(self.company, self.currency_vef)
        self.currency_vef.code_tfhka = "VES"
        payment_method_tfhka = self.env['payment.method.tfhka'].create({
            'code': 'MZ',
            'description': 'Neteo Manual',
        })
        self.cross_journal.payment_method_code = payment_method_tfhka
        entry = self._create_manual_entry(amount=50.0, journal=self.cross_journal)
        entry.foreign_rate = 38.0
        invoice = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 100, "tax_ids": [self.tax_iva16.id]}]
        )
        info = self.env['tfhka.document.service']._build_payment_info_from_move(
            invoice, entry, {"amount": 50.0, "currency_id": self.currency_usd.id}
        )
        self.assertEqual(info["moneda"], "USD")
        self.assertEqual(info["tipoCambio"], "38.0000")

    # ------------------------------------------------------------------
    # FacturaGuia: referencia a la guia de despacho de origen en el payload
    # ------------------------------------------------------------------

    def test_183_get_factura_guia_with_guide_number(self):
        inv = self._fake_optional_field_record(guide_number="00-00012345")
        factura_guia = self.env['tfhka.document.service']._get_dispatch_guide_reference(inv)
        self.assertEqual(factura_guia, {"TipoDocumento": "04", "NumeroDocumento": "00-00012345"})

    def test_184_get_factura_guia_without_guide_number(self):
        # Campo presente pero sin valor: misma situacion que una factura que no
        # proviene de una guia de despacho.
        inv = self._fake_optional_field_record(guide_number=False)
        self.assertFalse(self.env['tfhka.document.service']._get_dispatch_guide_reference(inv))

    def test_185_get_factura_guia_empty_recordset(self):
        result = self.env['tfhka.document.service']._get_dispatch_guide_reference(self.env['account.move'].browse([]))
        self.assertFalse(result)

    @patch('odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request', side_effect=mock_api)
    def test_186_generate_document_data_includes_factura_guia(self, mock_call):
        # guide_number lo aporta l10n_ve_stock_account, fuera de depends: se
        # sustituye el helper opcional y se verifica el cableado del payload,
        # que es la responsabilidad de este modulo (ver test_166).
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
        )
        guide = {"TipoDocumento": "04", "NumeroDocumento": "00-00099999"}
        with patch(
            'odoo.addons.l10n_ve_invoice_digital.services.tfhka_document_service.'
            'TfhkaDocumentService._get_dispatch_guide_reference',
            return_value=guide,
        ), patch(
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
        self.journal.write({"digital_invoice": True, "digital_invoice_provider": "tfhka"})
        self.assertTrue(inv.journal_digital_invoice)
        self.journal.digital_invoice = False
        self.assertFalse(inv.journal_digital_invoice)

    def test_188_generate_document_data_includes_banderas_adicionales(self):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            do_post=False,
        )
        with patch(
            'odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient.emit',
        ) as mock_emit:
            mock_emit.return_value = {"resultado": {"numeroControl": "00-00000001"}}
            self.env['tfhka.document.service'].generate_document_data(inv, "145", "01", "")
        payload = mock_emit.call_args[0][1]
        self.assertIn("banderasAdicionales", payload["documentoElectronico"]["encabezado"])
        self.assertEqual(
            payload["documentoElectronico"]["encabezado"]["banderasAdicionales"],
            {"esLote": False},
        )

    def test_188b_duplicate_document_explains_number_and_journal(self):
        # Tarea 90428 (HT-10): TFHKA rechaza con 201 «Documento duplicado» y
        # el usuario solo veía la respuesta cruda; reintentar manda el mismo
        # número. El error dice qué número y qué diario chocaron y qué hacer,
        # conserva el código 201 (la factura sigue quedando en 'error') y la
        # respuesta original de TFHKA.
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            do_post=False,
        )
        with patch(
            'odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient.emit',
            side_effect=TfhkaBusinessError(
                "Error in the API response: Documento duplicado", tfhka_code="201"
            ),
        ), patch(
            'odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient.get_document_state',
            return_value={},
        ), patch(
            'odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient.get_last_document_number',
            return_value=3181,
        ) as mock_last:
            with self.assertRaises(TfhkaBusinessError) as caught:
                self.env['tfhka.document.service'].generate_document_data(inv, "1", "01", "")

        error = caught.exception
        message = error.args[0]
        self.assertEqual(error.tfhka_code, "201")
        self.assertIn("number 1", message)
        self.assertIn(inv.journal_id.display_name, message)
        self.assertIn("already has a document with that number", message)
        self.assertIn("Documento duplicado", message)
        # Tarea 90435: además dice qué número espera The Factory.
        mock_last.assert_called_once_with(inv.company_id, "01", "", origin=inv)
        self.assertIn("Last number in The Factory: 3181", message)
        self.assertIn("Next number it expects: 3182", message)
        self.assertFalse(inv.is_digitalized)

    def test_188c_duplicate_document_mentions_series(self):
        # También sin el último número: si la consulta falla, o la serie no
        # tiene documentos, queda el mensaje del duplicado (tarea 90435).
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            do_post=False,
        )
        with patch(
            'odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient.emit',
            side_effect=TfhkaBusinessError("Documento duplicado", tfhka_code="201"),
        ), patch(
            'odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient.get_document_state',
            return_value={},
        ):
            for last_number in ({"side_effect": UserError("sin conexion")}, {"return_value": 0}):
                with self.subTest(last_number=last_number), patch(
                    'odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient.get_last_document_number',
                    **last_number,
                ):
                    with self.assertRaises(TfhkaBusinessError) as caught:
                        self.env['tfhka.document.service'].generate_document_data(inv, "7", "01", "B")
                    self.assertEqual(caught.exception.tfhka_code, "201")
                    self.assertIn("number 7 (series B)", caught.exception.args[0])
                    self.assertNotIn("Next number", caught.exception.args[0])

    def test_188d_other_business_errors_are_not_rewritten(self):
        # Solo el 201 cambia de mensaje; cualquier otro rechazo sube tal cual.
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            do_post=False,
        )
        original = TfhkaBusinessError("Documento no procesado", tfhka_code="203")
        with patch(
            'odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient.emit',
            side_effect=original,
        ):
            with self.assertRaises(TfhkaBusinessError) as caught:
                self.env['tfhka.document.service'].generate_document_data(inv, "1", "01", "")
        self.assertIs(caught.exception, original)

    # ------------------------------------------------------------------
    # _get_document_name: el nombre debe salir de la secuencia (ticket
    # #15324) -- interpolando marcadores como %(range_year)s y con el
    # padding configurado, no un padding fijo de 8 dígitos.
    # ------------------------------------------------------------------

    def test_get_document_name_interpolates_range_year_and_uses_configured_padding(self):
        sequence = self.env['ir.sequence'].create({
            'name': 'FCON Test',
            'code': '',
            'prefix': 'FCON/%(range_year)s/',
            'padding': 4,
            'number_next_actual': 1,
        })
        journal = self.env['account.journal'].create({
            'name': 'Facturas de Conductores Test',
            'code': 'FCONT',
            'type': 'sale',
            'sequence_id': sequence.id,
            'company_id': self.company.id,
        })
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            do_post=False,
        )
        # account.move.write() bloquea cambiar journal_id con un name ya
        # asignado (podría abrir un hueco en la secuencia); se resetea a "/"
        # primero, igual que exige ese guard.
        inv.name = "/"
        inv.journal_id = journal.id

        name = self.env['tfhka.document.service']._get_document_name(inv, 59)

        current_year = fields.Datetime.now().strftime('%Y')
        self.assertEqual(name, f"FCON/{current_year}/0059")
        self.assertNotIn("%(", name)

    def test_get_document_name_out_refund_uses_refund_sequence(self):
        refund_sequence = self.env['ir.sequence'].create({
            'name': 'FCON Refund Test',
            'code': '',
            'prefix': 'FCON-NC/',
            'padding': 4,
            'number_next_actual': 1,
        })
        journal = self.env['account.journal'].create({
            'name': 'Facturas de Conductores Test 2',
            'code': 'FCONT2',
            'type': 'sale',
            'sequence_id': self.journal.sequence_id.id,
            'refund_sequence_id': refund_sequence.id,
            'company_id': self.company.id,
        })
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            move_type="out_refund",
            do_post=False,
        )
        # account.move.write() bloquea cambiar journal_id con un name ya
        # asignado (podría abrir un hueco en la secuencia); se resetea a "/"
        # primero, igual que exige ese guard.
        inv.name = "/"
        inv.journal_id = journal.id

        name = self.env['tfhka.document.service']._get_document_name(inv, 5)

        self.assertEqual(name, "FCON-NC/0005")

    # ------------------------------------------------------------------
    # _check_name_has_no_unresolved_placeholder: red de seguridad contra
    # nombres armados a mano en vez de vía la secuencia (ticket #15324).
    # ------------------------------------------------------------------

    def test_name_with_unresolved_placeholder_is_rejected(self):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            do_post=False,
        )
        with self.assertRaises(ValidationError):
            inv.name = "FCON/%(range_year)s/00000059"

    def test_normal_name_is_not_rejected(self):
        inv = self._create_invoice(
            products=[{"product_id": self.product.id, "price_unit": 1, "tax_ids": [self.tax_iva16.id]}],
            do_post=False,
        )
        inv.name = "FCON/2026/0059"
        self.assertEqual(inv.name, "FCON/2026/0059")


@tagged("post_install", "-at_install", "l10n_ve_invoice_digital", "tfhka_sequence_validation")
class TestAccountMoveSequenceValidation(TransactionCase):
    """_tfhka_validate_sequence_before_queue() -- exclusive to "digitalization
    with payment" mode, where action_tfhka_generate_digital() is the only
    entry point to the queue (see account_move._tfhka_is_eligible_for_
    digitalization, always False in that mode)."""

    def setUp(self):
        super().setUp()
        self.env.user.tz = "America/Caracas"
        self.company = self.env.ref("base.main_company")
        self.company.write({
            "invoice_digital_tfhka": True,
            "digitalization_with_payment_tfhka": True,
            "url_tfhka": "https://api.tfhka.com",
            "token_auth_tfhka": "token_fake",
            "country_id": self.env.ref("base.ve").id,
        })

        seq = self.env["ir.sequence"].create({"name": "Sec Test", "prefix": "INV/", "padding": 4})
        self.journal = self.env["account.journal"].create({
            "name": "Diario Digital Test",
            "code": "DDT",
            "type": "sale",
            "company_id": self.company.id,
            "digital_invoice": True,
            "digital_invoice_provider": "tfhka",
            "sequence_id": seq.id,
        })
        self.partner = self.env["res.partner"].create({
            "name": "Cliente Test",
            "vat": "J12345678",
            "prefix_vat": "J",
            "is_company": True,
            "country_id": self.env.ref("base.ve").id,
            "phone": "04141234567",
            "email": "test@test.com",
            "street": "Calle Test",
        })
        self.tax_group = self.env["account.tax.group"].create({"name": "IVA 16%"})
        self.tax_iva16 = self.env["account.tax"].create({
            "name": "IVA 16%",
            "amount": 16,
            "amount_type": "percent",
            "type_tax_use": "sale",
            "tax_group_id": self.tax_group.id,
        })
        self.acc_income = self.env["account.account"].create({
            "name": "Ingresos",
            "code": "4001",
            "account_type": "income",
            "company_ids": [Command.link(self.company.id)],
        })

    def _create_invoice(self, journal=None):
        prod = self.env["product.product"].create({
            "name": "Prod",
            "type": "service",
            "list_price": 100,
            "taxes_id": [Command.set([self.tax_iva16.id])],
        })
        inv = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": (journal or self.journal).id,
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [(0, 0, {
                "product_id": prod.id,
                "quantity": 1,
                "price_unit": 100,
                "account_id": self.acc_income.id,
                "tax_ids": [Command.set([self.tax_iva16.id])],
            })],
        })
        # _tfhka_validate_sequence_before_queue() only reads state/name/
        # sequence_number/journal_id/tfhka_digitalization_state -- it doesn't
        # need a real accounting-correct posted invoice. Going through the
        # full action_post() -> move.action.post.alert.wizard -> stock/sale
        # posting pipeline (like a real user would) pulls in unrelated
        # machinery (stock reservations, sale_stock hooks, ...) that isn't
        # needed here and has caused cross-test registry interference in the
        # full suite. Assigning the name directly from the journal's own
        # sequence keeps this a narrow unit test of the validation logic
        # alone, while still exercising the real _inverse_name() ->
        # _compute_split_sequence() chain so sequence_number is genuine.
        inv.write({
            "state": "posted",
            "name": (journal or self.journal).sequence_id.next_by_id(),
        })
        return inv

    def test_payment_first_mode_real_gap_blocks(self):
        inv_a = self._create_invoice()
        inv_b = self._create_invoice()
        # Simulate a real numbering gap: sequence_number is a readonly
        # compute (no direct write), but renaming triggers sequence_mixin's
        # _inverse_name(), which re-parses .name and recomputes it for real.
        inv_b.name = "INV/0099"

        with self.assertRaises(ValidationError) as e:
            inv_b.action_tfhka_generate_digital()
        self.assertIn("numbering gap", str(e.exception))
        self.assertIn(
            "The next number was %s." % (inv_a.sequence_number + 1), str(e.exception)
        )
        self.assertEqual(inv_b.tfhka_digitalization_state, "none")

    def test_gap_message_skips_the_numbers_taken_by_other_journals(self):
        # Tarea 90435: el número que falta es el primero que nadie reservó.
        inv_a = self._create_invoice()
        reserved = self._create_invoice()
        reserved.tfhka_batch_document_number = inv_a.sequence_number + 1
        inv_b = self._create_invoice()
        inv_b.name = "INV/0099"
        with patch.object(
            type(inv_b), "_tfhka_get_reserved_documents_since", return_value=reserved
        ), self.assertRaises(ValidationError) as e:
            inv_b._tfhka_check_sequence_gap(inv_a)
        self.assertIn(
            "The next number was %s." % (inv_a.sequence_number + 2), str(e.exception)
        )

    def test_payment_first_mode_previous_none_blocks_across_shared_sequence_journals(self):
        # Real-world case that originally slipped past a journal-scoped
        # check: two journals intentionally sharing one ir.sequence (so
        # TFHKA sees ONE combined numbering stream across both). The guard
        # must find the previous document across sibling journals, not just
        # within journal_id.
        shared_seq = self.journal.sequence_id
        journal_b = self.env["account.journal"].create({
            "name": "Diario Digital Test B",
            "code": "DDTB",
            "type": "sale",
            "company_id": self.company.id,
            "digital_invoice": True,
            "digital_invoice_provider": "tfhka",
            "sequence_id": shared_seq.id,
        })
        inv_a = self._create_invoice()
        inv_b = self._create_invoice(journal=journal_b)

        with self.assertRaises(ValidationError) as e:
            inv_b.action_tfhka_generate_digital()
        self.assertIn(inv_a.name, str(e.exception))
        self.assertEqual(inv_b.tfhka_digitalization_state, "none")

    def test_payment_first_mode_previous_none_blocks(self):
        inv_a = self._create_invoice()
        inv_b = self._create_invoice()

        with self.assertRaises(ValidationError) as e:
            inv_b.action_tfhka_generate_digital()
        self.assertIn(inv_a.name, str(e.exception))
        self.assertEqual(inv_b.tfhka_digitalization_state, "none")

    RESERVED_PATCH = (
        "odoo.addons.l10n_ve_invoice_digital.models.account_move."
        "AccountMove._tfhka_get_reserved_documents_since"
    )

    def test_payment_first_mode_reserved_number_is_not_a_gap(self):
        """Tarea 90428: el número que tomó un documento de otro diario no es
        un salto; el que falta de verdad, sí."""
        inv_a = self._create_invoice()
        inv_b = self._create_invoice()
        reserved = self._create_invoice()
        (inv_a | reserved).tfhka_digitalization_state = "success"
        reserved.name = "OTRO/0001"
        reserved.flush_recordset(["name"])  # libera su nombre antes de reusarlo
        reserved.tfhka_batch_document_number = inv_a.sequence_number + 1

        with patch(self.RESERVED_PATCH, lambda move, previous: reserved):
            inv_b.name = "INV/%04d" % (inv_a.sequence_number + 3)
            with self.assertRaises(ValidationError):
                inv_b.action_tfhka_generate_digital()
            inv_b.name = "INV/%04d" % (inv_a.sequence_number + 2)
            reserved.tfhka_digitalization_state = "none"
            with self.assertRaises(ValidationError) as e:
                inv_b.action_tfhka_generate_digital()
            self.assertIn(reserved.name, str(e.exception))
            reserved.tfhka_digitalization_state = "queued"
            inv_b.action_tfhka_generate_digital()
        self.assertEqual(inv_b.tfhka_digitalization_state, "queued")

    def test_payment_first_mode_huge_gap_is_reported(self):
        """Un diario recién alineado con la imprenta salta millones: el error
        sale sin recorrer los números uno a uno."""
        inv_a = self._create_invoice()
        inv_a.tfhka_digitalization_state = "success"
        inv_b = self._create_invoice()
        inv_b.name = "INV/180003646"
        self.assertEqual(inv_b.sequence_number, 180003646)
        tracemalloc.start()
        try:
            with self.assertRaises(ValidationError) as e:
                inv_b.action_tfhka_generate_digital()
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertIn("numbering gap", str(e.exception))
        self.assertLess(peak, 100 * 1024 * 1024)

    def test_payment_first_mode_previous_already_queued_does_not_block(self):
        inv_a = self._create_invoice()
        inv_b = self._create_invoice()

        for state in ("queued", "processing", "success", "error", "data_error", "not_applicable"):
            with self.subTest(previous_state=state):
                inv_a.tfhka_digitalization_state = state
                inv_b.tfhka_digitalization_state = "none"

                inv_b.action_tfhka_generate_digital()

                self.assertEqual(inv_b.tfhka_digitalization_state, "queued")

    def test_payment_first_mode_first_invoice_no_previous_no_gap(self):
        inv = self._create_invoice()

        inv.action_tfhka_generate_digital()

        self.assertEqual(inv.tfhka_digitalization_state, "queued")

    def test_normal_mode_gap_or_unqueued_previous_does_not_block(self):
        self.company.digitalization_with_payment_tfhka = False
        self._create_invoice()
        inv_b = self._create_invoice()
        inv_b.name = "INV/0099"

        inv_b.action_tfhka_generate_digital()

        self.assertEqual(inv_b.tfhka_digitalization_state, "queued")

    def test_multi_record_stops_at_first_failure(self):
        # inv_a has no gap and no previous document (first in the journal),
        # so it individually passes validation -- but it's still in 'none'
        # after the call because inv_b (created right after, with an induced
        # gap) fails and aborts the whole action before super() ever runs.
        inv_a = self._create_invoice()
        inv_b = self._create_invoice()
        inv_b.name = "INV/0099"

        with self.assertRaises(ValidationError):
            (inv_a + inv_b).action_tfhka_generate_digital()

        self.assertEqual(inv_a.tfhka_digitalization_state, "none")
        self.assertEqual(inv_b.tfhka_digitalization_state, "none")


@tagged("post_install", "-at_install", "l10n_ve_invoice_digital", "tfhka_payment_mode")
class TestAccountMovePaymentModeRequired(TransactionCase):
    """_check_tfhka_payment_required() -- TFHKA analog of
    binaural_unidigital.AccountMove._check_unidigital_payment_required.
    Same fixture shape as TestAccountMoveSequenceValidation: a light,
    directly-posted invoice (state/name assigned by hand) is enough, since
    the check only reads move_type/company_id/payment_state/name."""

    def setUp(self):
        super().setUp()
        self.env.user.tz = "America/Caracas"
        self.company = self.env.ref("base.main_company")
        self.company.write({
            "invoice_digital_tfhka": True,
            "digitalization_with_payment_tfhka": True,
            "payment_mode_tfhka": "cash",
            "url_tfhka": "https://api.tfhka.com",
            "token_auth_tfhka": "token_fake",
            "country_id": self.env.ref("base.ve").id,
        })

        seq = self.env["ir.sequence"].create({"name": "Sec Test", "prefix": "INV/", "padding": 4})
        self.journal = self.env["account.journal"].create({
            "name": "Diario Digital Test",
            "code": "DDT",
            "type": "sale",
            "company_id": self.company.id,
            "digital_invoice": True,
            "digital_invoice_provider": "tfhka",
            "sequence_id": seq.id,
        })
        self.partner = self.env["res.partner"].create({
            "name": "Cliente Test",
            "vat": "J12345678",
            "prefix_vat": "J",
            "is_company": True,
            "country_id": self.env.ref("base.ve").id,
            "phone": "04141234567",
            "email": "test@test.com",
            "street": "Calle Test",
        })
        self.tax_group = self.env["account.tax.group"].create({"name": "IVA 16%"})
        self.tax_iva16 = self.env["account.tax"].create({
            "name": "IVA 16%",
            "amount": 16,
            "amount_type": "percent",
            "type_tax_use": "sale",
            "tax_group_id": self.tax_group.id,
        })
        self.acc_income = self.env["account.account"].create({
            "name": "Ingresos",
            "code": "4001",
            "account_type": "income",
            "company_ids": [Command.link(self.company.id)],
        })

    def _create_invoice(self, move_type="out_invoice"):
        prod = self.env["product.product"].create({
            "name": "Prod",
            "type": "service",
            "list_price": 100,
            "taxes_id": [Command.set([self.tax_iva16.id])],
        })
        inv = self.env["account.move"].create({
            "move_type": move_type,
            "partner_id": self.partner.id,
            "journal_id": self.journal.id,
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [(0, 0, {
                "product_id": prod.id,
                "quantity": 1,
                "price_unit": 100,
                "account_id": self.acc_income.id,
                "tax_ids": [Command.set([self.tax_iva16.id])],
            })],
        })
        inv.write({
            "state": "posted",
            "name": self.journal.sequence_id.next_by_id(),
        })
        return inv

    def test_cash_blocks_unpaid(self):
        invoice = self._create_invoice()
        with self.assertRaises(ValidationError):
            invoice._check_tfhka_payment_required()

        # Las notas de credito quedan fuera de esta validacion: deben poder
        # digitalizarse aunque la factura asociada no este pagada.
        credit = self._create_invoice(move_type="out_refund")
        credit._check_tfhka_payment_required()

    def test_cash_allows_paid(self):
        invoice = self._create_invoice()
        invoice.payment_state = "paid"
        invoice._check_tfhka_payment_required()

    def test_cash_allows_in_payment(self):
        invoice = self._create_invoice()
        invoice.payment_state = "in_payment"
        invoice._check_tfhka_payment_required()

    def test_cash_allows_reversed(self):
        invoice = self._create_invoice()
        invoice.payment_state = "reversed"
        invoice._check_tfhka_payment_required()

    def test_credit_mode_ignores_payment(self):
        self.company.payment_mode_tfhka = "credit"
        invoice = self._create_invoice()
        invoice._check_tfhka_payment_required()

    def test_noop_without_payment_first_mode(self):
        self.company.digitalization_with_payment_tfhka = False
        invoice = self._create_invoice()
        invoice._check_tfhka_payment_required()

    def test_action_tfhka_generate_digital_cash_blocks_unpaid(self):
        invoice = self._create_invoice()
        with self.assertRaises(ValidationError):
            invoice.action_tfhka_generate_digital()
        self.assertEqual(invoice.tfhka_digitalization_state, "none")




@tagged("post_install", "-at_install", "l10n_ve_invoice_digital", "tfhka_posted_state")
class TestAccountMovePostedStateRequired(TransactionCase):
    """_check_tfhka_posted_state() (tarea 90607, HC-05): llamado por RPC o
    desde una integración, el botón «Generar Factura Digital» encolaba un
    borrador o una factura cancelada ya numerada sin ningún error. Mismo
    fixture liviano que TestAccountMovePaymentModeRequired: el estado y el
    nombre se asignan a mano, porque la validación solo lee ``state``."""

    def setUp(self):
        super().setUp()
        self.company = self.env.ref("base.main_company")
        self.company.write({
            "invoice_digital_tfhka": True,
            "digitalization_with_payment_tfhka": False,
            "url_tfhka": "https://api.tfhka.com",
            "token_auth_tfhka": "token_fake",
            "country_id": self.env.ref("base.ve").id,
        })
        seq = self.env["ir.sequence"].create({"name": "Sec Posted", "prefix": "INVP/", "padding": 4})
        self.journal = self.env["account.journal"].create({
            "name": "Diario Digital Posted",
            "code": "DDP",
            "type": "sale",
            "company_id": self.company.id,
            "digital_invoice": True,
            "digital_invoice_provider": "tfhka",
            "sequence_id": seq.id,
        })
        self.partner = self.env["res.partner"].create({
            "name": "Cliente Posted",
            "vat": "J12345679",
            "prefix_vat": "J",
            "country_id": self.env.ref("base.ve").id,
        })
        self.acc_income = self.env["account.account"].create({
            "name": "Ingresos Posted",
            "code": "4002",
            "account_type": "income",
            "company_ids": [Command.link(self.company.id)],
        })

    def _create_invoice(self, state="draft"):
        product = self.env["product.product"].create({"name": "Servicio", "type": "service"})
        inv = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.journal.id,
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [(0, 0, {
                "product_id": product.id,
                "quantity": 1,
                "price_unit": 100,
                "account_id": self.acc_income.id,
            })],
        })
        if state in ("posted", "cancel"):
            inv.write({"state": "posted", "name": self.journal.sequence_id.next_by_id()})
        if state == "cancel":
            # Caso de la tarea: publicada y numerada, luego cancelada sin enviar.
            inv.write({"state": "cancel"})
        return inv

    def test_generate_digital_blocks_draft(self):
        invoice = self._create_invoice()
        with self.assertRaisesRegex(ValidationError, "not posted"):
            invoice.action_tfhka_generate_digital()
        self.assertEqual(invoice.tfhka_digitalization_state, "none")

    def test_generate_digital_blocks_numbered_cancelled(self):
        invoice = self._create_invoice(state="cancel")
        self.assertTrue(invoice.name.startswith("INVP/"))
        with self.assertRaisesRegex(ValidationError, "not posted"):
            invoice.action_tfhka_generate_digital()
        self.assertEqual(invoice.tfhka_digitalization_state, "none")

    def test_generate_digital_blocks_draft_in_payment_mode(self):
        """En modo «digitalización con pago» el error de estado sale antes
        que las validaciones de secuencia y de pago."""
        self.company.write({
            "digitalization_with_payment_tfhka": True,
            "payment_mode_tfhka": "cash",
        })
        invoice = self._create_invoice()
        with self.assertRaisesRegex(ValidationError, "not posted"):
            invoice.action_tfhka_generate_digital()
        self.assertEqual(invoice.tfhka_digitalization_state, "none")

    def test_generate_digital_mixed_batch_queues_nothing(self):
        posted = self._create_invoice(state="posted")
        draft = self._create_invoice()
        with self.assertRaisesRegex(ValidationError, "not posted"):
            (posted | draft).action_tfhka_generate_digital()
        self.assertEqual(posted.tfhka_digitalization_state, "none")
        self.assertEqual(draft.tfhka_digitalization_state, "none")

    def test_generate_digital_posted_is_queued(self):
        invoice = self._create_invoice(state="posted")
        invoice.action_tfhka_generate_digital()
        self.assertEqual(invoice.tfhka_digitalization_state, "queued")

    def test_enqueue_blocks_unposted_from_any_caller(self):
        """La cola tampoco acepta un borrador ni una cancelada, aunque se
        encole sin pasar por el botón (asistente, lote, integración)."""
        for invoice in (self._create_invoice(), self._create_invoice(state="cancel")):
            with self.assertRaisesRegex(ValidationError, "not posted"):
                invoice._tfhka_enqueue_digitalization()
            self.assertEqual(invoice.tfhka_digitalization_state, "none")

    def test_enqueue_posted_still_queued(self):
        invoice = self._create_invoice(state="posted")
        invoice._tfhka_enqueue_digitalization()
        self.assertEqual(invoice.tfhka_digitalization_state, "queued")

    def test_enqueue_eligible_skips_unposted(self):
        """Confirmar no siempre publica: con hijas de terceros en borrador,
        ``action_post`` devuelve su asistente y la padre sigue en borrador
        cuando el asistente base la quiere encolar. No es un error: no se
        encola todavía. Con el error, la confirmación se deshacía."""
        draft = self._create_invoice()
        posted = self._create_invoice(state="posted")
        (draft | posted)._tfhka_enqueue_eligible_for_digitalization()
        self.assertEqual(draft.tfhka_digitalization_state, "none")
        self.assertEqual(posted.tfhka_digitalization_state, "queued")

    def test_post_wizard_with_unposted_invoice_does_not_fail(self):
        """El asistente base, cuando ``action_post`` devuelve otra acción sin
        publicar (caso de binaural_third_party_invoice)."""
        invoice = self._create_invoice()
        action = {"type": "ir.actions.act_window", "res_model": "third.party.move.action.post.alert.wizard"}
        wizard = self.env["move.action.post.alert.wizard"].create({"move_id": invoice.id})
        with patch.object(type(self.env["account.move"]), "action_post", return_value=action):
            wizard.action_confirm()
        self.assertEqual(invoice.state, "draft")
        self.assertEqual(invoice.tfhka_digitalization_state, "none")
