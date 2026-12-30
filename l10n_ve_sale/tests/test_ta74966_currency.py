"""TA-74966: fecha de la tasa en ventas y unificacion del calculo alterno.

Cada test esta construido para FALLAR si se revierte el cambio que verifica.
"""

from datetime import timedelta
import itertools
import logging

from odoo import fields
from odoo.tests import Form, tagged
from odoo.tests.common import TransactionCase

_logger = logging.getLogger(__name__)


@tagged("post_install", "-at_install", "l10n_ve_sale")
class TestTa74966Currency(TransactionCase):

    def setUp(self):
        super().setUp()
        self.company = self.env.company
        self.ves = self.env.ref("base.VEF")
        self.usd = self.env.ref("base.USD")
        self.eur = self.env.ref("base.EUR")
        self.eur.active = True

        self.company.write({
            "currency_id": self.ves.id,
            "foreign_currency_id": self.usd.id,
        })

        self.today = fields.Date.today()
        self.past = self.today - timedelta(days=30)

        # 1 USD = 50 VES hoy, 1 USD = 25 VES hace 30 dias
        self._set_rate(self.usd, self.today, 50.0)
        self._set_rate(self.usd, self.past, 25.0)

        self.partner = self.env["res.partner"].create({"name": "Partner TA74966"})
        self.product = self.env["product.product"].create({
            "name": "Producto TA74966",
            "list_price": 100.0,
        })

    def _set_rate(self, currency, date, ves_per_unit):
        rate = self.env["res.currency.rate"].search([
            ("currency_id", "=", currency.id),
            ("company_id", "=", self.company.id),
            ("name", "=", date),
        ], limit=1)
        vals = {"inverse_company_rate": ves_per_unit}
        if rate:
            rate.write(vals)
            return rate
        vals.update({
            "currency_id": currency.id,
            "company_id": self.company.id,
            "name": date,
        })
        return self.env["res.currency.rate"].create(vals)

    def _pricelist(self, currency):
        """Pricelist en la moneda pedida.

        sale.order.currency_id sale del pricelist, asi que fijarlo en el
        create() no basta para garantizar la moneda de la orden.
        """
        return self.env["product.pricelist"].create({
            "name": f"PL TA74966 {currency.name}",
            "currency_id": currency.id,
            "company_id": self.company.id,
        })

    def _create_order(self, currency=None, date_order=None, price_unit=1000.0,
                      company=None):
        currency = currency or self.ves
        company = company or self.company
        order = self.env["sale.order"].with_company(company).create({
            "partner_id": self.partner.id,
            "pricelist_id": self._pricelist(currency).id,
            "company_id": company.id,
            "date_order": date_order or fields.Datetime.now(),
            "order_line": [(0, 0, {
                "product_id": self.product.id,
                "product_uom_qty": 1,
                "price_unit": price_unit,
            })],
        })
        self.assertEqual(
            order.currency_id, currency,
            "El pricelist debe fijar la moneda de la orden"
        )
        return order

    # ── foreign_rate_date ────────────────────────────────────────────

    def test_01_foreign_rate_date_always_has_a_value(self):
        """foreign_rate_date nunca queda vacio.

        Al crear la orden _compute_rate fija la tasa y su fecha (foreign_rate
        ya no tiene un default propio que se salte la configuracion).

        REVERSION: si el compute no fija la fecha el campo nace vacio y todo lo
        que cuelga de el -- la conversion de las lineas y la fecha que hereda la
        factura -- cae al respaldo de date_order.
        """
        self.company.update_sale_order_rate_using_date_order = False
        order = self._create_order()
        self.assertTrue(
            order.foreign_rate_date,
            "foreign_rate_date debe tener valor incluso con la tasa congelada, "
            "que es la configuracion por defecto"
        )

    def test_02_header_rate_and_line_use_the_same_rate(self):
        """La tasa que muestra la orden y la que aplican sus lineas deben ser
        la misma.

        Es el descuadre de fondo: la cabecera y las lineas deben salir de la
        misma fecha. Con una orden fechada en el pasado, la cabecera decia una
        tasa (la de hoy) y las lineas usaban otra (la de date_order).

        REVERSION: si la linea vuelve a convertir con date_order en vez de
        foreign_rate_date, este test falla con 40.0 != 20.0.
        """
        self.company.update_sale_order_rate_using_date_order = True
        order = self._create_order(
            date_order=fields.Datetime.now() - timedelta(days=30)
        )
        # La cabecera toma la tasa de la fecha de la orden (25), no la de hoy
        self.assertAlmostEqual(order.foreign_rate, 25.0, places=2)
        # y la linea debe usar esa misma tasa: 1000 / 25 = 40 USD
        self.assertAlmostEqual(
            order.order_line.foreign_price, 40.0, places=2,
            msg=f"La linea uso otra tasa que la cabecera: "
                f"{order.order_line.foreign_price} (esperado 40.0 = 1000/25)"
        )
        self.assertAlmostEqual(
            order.order_line.foreign_price,
            order.order_line.price_unit / order.foreign_rate,
            places=4,
            msg="foreign_price de la linea no corresponde a foreign_rate de la orden"
        )

    def test_03_frozen_rate_and_date_survive_confirmation(self):
        """Con la tasa congelada, confirmar mueve date_order pero ni la tasa ni
        su fecha cambian, y las lineas siguen coherentes.

        El core reescribe date_order con la fecha de confirmacion
        (_prepare_confirmation_values).

        REVERSION: sin foreign_rate_date, al confirmar la linea se recalculaba
        con la fecha de confirmacion aunque la tasa de la orden siguiera
        congelada.
        """
        self.company.update_sale_order_rate_using_date_order = False

        order = self._create_order(
            date_order=fields.Datetime.now() - timedelta(days=30)
        )
        rate_before = order.foreign_rate
        rate_date_before = order.foreign_rate_date
        price_before = order.order_line.foreign_price

        order.action_confirm()

        self.assertEqual(
            order.date_order.date(), self.past,
            "Confirmar debe respetar la date_order que ya tenia la orden"
        )
        self.assertEqual(
            order.foreign_rate_date, rate_date_before,
            "foreign_rate_date no debe moverse al confirmar con la tasa congelada"
        )
        self.assertAlmostEqual(order.foreign_rate, rate_before, places=4)
        self.assertAlmostEqual(
            order.order_line.foreign_price, price_before, places=6,
            msg="La linea se recalculo al confirmar pese a la tasa congelada"
        )

    def test_04_invoice_inherits_rate_date(self):
        """Con "usar la tasa de la orden en la factura", _prepare_invoice pasa
        foreign_rate_date como invoice_date.

        En esta localizacion invoice_date es la fecha de la TASA; la fecha
        visible del documento es invoice_date_display.

        REVERSION: si se pasa date_order, una orden confirmada dias despues
        factura con la tasa del dia de confirmacion en vez de la suya.
        """
        self.company.update_sale_order_rate_using_date_order = False
        self.company.use_invoice_rate_from_sale_order = True

        order = self._create_order(
            date_order=fields.Datetime.now() - timedelta(days=30)
        )
        # Se simula una orden creada hace 30 dias: su tasa se sello aquel dia.
        # El campo es readonly=False, asi que admite el valor y el compute no
        # lo pisa mientras la tasa siga congelada.
        rate_date = self.past + timedelta(days=3)
        order.foreign_rate_date = rate_date

        order.action_confirm()

        self.assertNotEqual(
            order.date_order.date(), rate_date,
            "El escenario exige que date_order y la fecha de la tasa difieran"
        )
        invoice_vals = order._prepare_invoice()
        self.assertEqual(
            invoice_vals.get("invoice_date"), rate_date,
            "La factura debe heredar la fecha de la tasa, no date_order"
        )

    def test_05_invoice_does_not_inherit_when_disabled(self):
        """Sin el flag, la factura no hereda fecha: usa la suya.

        REVERSION: pasar siempre la fecha de la orden romperia el caso normal,
        en el que la factura debe convertir a su propia tasa.
        """
        self.company.use_invoice_rate_from_sale_order = False

        order = self._create_order()
        order.action_confirm()

        invoice_vals = order._prepare_invoice()
        self.assertNotIn(
            "invoice_date", invoice_vals,
            "Sin el flag no se debe forzar la fecha de la tasa en la factura"
        )

    # ── totales en moneda de compania ────────────────────────────────

    def test_06_amount_signed_comes_from_tax_totals(self):
        """Los totales en moneda de compania se leen de tax_totals, no se
        vuelven a convertir con _convert().

        REVERSION: una segunda conversion puede diferir por redondeo del
        total que ya calculo el motor de impuestos.
        """
        order = self._create_order(currency=self.usd, price_unit=33.335)

        tax_totals = order.tax_totals if isinstance(order.tax_totals, dict) else {}
        self.assertAlmostEqual(
            order.amount_untaxed_total_signed,
            tax_totals.get("base_amount", 0),
            places=2,
            msg="amount_untaxed_total_signed no sale de tax_totals"
        )
        self.assertAlmostEqual(
            order.amount_total_signed,
            tax_totals.get("total_amount", 0),
            places=2,
            msg="amount_total_signed no sale de tax_totals"
        )

    def test_07_foreign_totals_come_from_tax_totals_in_third_currency(self):
        """En una tercera moneda los totales alternos tambien salen de
        tax_totals.

        REVERSION: la rama que convertia el total con _convert() daba un valor
        que no cuadraba con la suma de los foreign_subtotal de las lineas.
        """
        self._set_rate(self.eur, self.today, 55.0)   # 1 EUR = 55 VES
        order = self._create_order(currency=self.eur, price_unit=33.335)

        tax_totals = order.tax_totals if isinstance(order.tax_totals, dict) else {}
        self.assertAlmostEqual(
            order.foreign_untaxed_total,
            tax_totals.get("base_amount_foreign_currency", 0),
            places=2,
            msg="foreign_untaxed_total no sale de tax_totals"
        )
        self.assertAlmostEqual(
            order.foreign_total_billed,
            tax_totals.get("total_amount_foreign_currency", 0),
            places=2,
            msg="foreign_total_billed no sale de tax_totals"
        )

    # ── precision ────────────────────────────────────────────────────

    def test_08_foreign_price_does_not_depend_on_field_precision(self):
        """foreign_price guarda la conversion completa, igual que price_unit
        en Odoo 19: "Foreign Product Price" solo fija los decimales que se
        muestran (ticket 16962).

        REVERSION: si se vuelve a redondear a "Foreign Product Price", con la
        precision en 2 el precio 0,0567 VES / 50 = 0,001134 USD se guardaria
        como 0,00 y el subtotal alterno de la orden se iria a cero.
        """
        self.env.ref("l10n_ve_accountant.alternative_price_product").digits = 2
        self.env.registry.clear_cache()

        order = self._create_order(price_unit=0.0567)
        self.assertAlmostEqual(
            order.order_line.foreign_price, 0.0567 / 50.0, places=10,
            msg=f"foreign_price se redondeo a la precision: "
                f"{order.order_line.foreign_price}"
        )
        self.assertNotEqual(order.order_line.foreign_price, 0.0)

    def test_09_price_included_order_base_matches_its_invoice(self):
        """Con el impuesto incluido en el precio, la base alterna de la orden
        es la misma que la de la factura que sale de ella (ticket 16962).

        REVERSION: si el resumen alterno de la orden se deja al motor del
        nucleo, redondea primero el impuesto y saca la base por diferencia:
        la orden muestra 0,35 + 0,06 y la factura 0,36 + 0,05 (total 0,41 en
        ambas).
        """
        self._set_rate(self.usd, self.today, 849.564)
        tax = self.env["account.tax"].create({
            "name": "IVA 16 incluido 16962",
            "amount": 16.0,
            "amount_type": "percent",
            "type_tax_use": "sale",
            "price_include_override": "tax_included",
            "company_id": self.company.id,
        })
        order = self.env["sale.order"].create({
            "partner_id": self.partner.id,
            "pricelist_id": self._pricelist(self.ves).id,
            "company_id": self.company.id,
            "order_line": [(0, 0, {
                "product_id": self.product.id,
                "product_uom_qty": 3.5,
                "price_unit": 100.0,
                "tax_ids": [(6, 0, tax.ids)],
            })],
        })
        order.action_confirm()
        invoice = order._create_invoices()
        invoice.action_post()

        products = invoice.line_ids.filtered(lambda l: l.display_type == "product")
        receivable = invoice.line_ids.filtered(lambda l: l.display_type == "payment_term")
        invoice_base = abs(sum(products.mapped("foreign_balance")))
        invoice_total = abs(sum(receivable.mapped("foreign_balance")))
        self.assertAlmostEqual(invoice_base, 0.36, places=2)
        self.assertAlmostEqual(
            order.foreign_untaxed_total, invoice_base, places=2,
            msg=f"Base alterna de la orden {order.foreign_untaxed_total} "
                f"distinta de la de su factura {invoice_base}"
        )
        self.assertAlmostEqual(order.foreign_total_billed, invoice_total, places=2)

    def test_10_price_included_usd_order_native_amounts_match_its_invoice(self):
        """Orden en USD con el impuesto incluido en el precio: base e impuesto
        de la orden iguales a los de su factura, que usa base = total / 1,16
        redondeada e impuesto = total - base (ticket 16962).

        REVERSION: con el calculo del nucleo (impuesto redondeado primero y
        base por diferencia) la orden da 0,35 + 0,06 y la factura 0,36 + 0,05.
        """
        self._set_rate(self.usd, self.today, 849.564)
        tax = self.env["account.tax"].create({
            "name": "IVA 16 incluido USD 16962",
            "amount": 16.0,
            "amount_type": "percent",
            "type_tax_use": "sale",
            "price_include_override": "tax_included",
            "company_id": self.company.id,
        })
        order = self.env["sale.order"].create({
            "partner_id": self.partner.id,
            "pricelist_id": self._pricelist(self.usd).id,
            "company_id": self.company.id,
            "order_line": [(0, 0, {
                "product_id": self.product.id,
                "product_uom_qty": 3.5,
                "price_unit": 100.0 / 849.564,
                "tax_ids": [(6, 0, tax.ids)],
            })],
        })
        self.assertAlmostEqual(order.amount_untaxed, 0.36, places=2)
        self.assertAlmostEqual(order.amount_tax, 0.05, places=2)
        self.assertAlmostEqual(order.amount_total, 0.41, places=2)
        order.action_confirm()
        invoice = order._create_invoices()
        invoice.action_post()
        self.assertAlmostEqual(order.amount_untaxed, invoice.amount_untaxed, places=2)
        self.assertAlmostEqual(order.amount_tax, invoice.amount_tax, places=2)
        self.assertAlmostEqual(
            order.tax_totals["base_amount_currency"],
            invoice.tax_totals["base_amount_currency"], places=2,
        )

    def test_11_order_company_amounts_match_its_invoice(self):
        """Orden en moneda base (VES), alterna (USD) y tercera (EUR): base, IVA
        y total iguales a los de su factura, con los dos metodos de redondeo y
        con IVA excluido e incluido (ticket 17264).

        REVERSION: el nucleo calcula el IVA de la orden sobre la divisa y la
        factura sobre la base ya convertida: 1.515,84 contra 1.520,39.
        """
        self._set_rate(self.usd, self.today, 947.4028)
        self._set_rate(self.eur, self.today, 1011.4067)
        taxes = {
            override: self.env["account.tax"].create({
                "name": f"IVA 16 17264 {override}",
                "amount": 16.0,
                "amount_type": "percent",
                "type_tax_use": "sale",
                "price_include_override": override,
                "company_id": self.company.id,
            })
            for override in ("tax_excluded", "tax_included")
        }
        for method, currency, (override, tax) in itertools.product(
            ("round_per_line", "round_globally"),
            (self.ves, self.usd, self.eur),
            taxes.items(),
        ):
            with self.subTest(method=method, currency=currency.name, override=override):
                self.company.tax_calculation_rounding_method = method
                order = self.env["sale.order"].create({
                    "partner_id": self.partner.id,
                    "pricelist_id": self._pricelist(currency).id,
                    "company_id": self.company.id,
                    "order_line": [(0, 0, {
                        "product_id": self.product.id,
                        "product_uom_qty": 1.34,
                        "price_unit": 10.03,
                        "tax_ids": [(6, 0, tax.ids)],
                    })],
                })
                order.action_confirm()
                invoice = order._create_invoices()
                invoice.action_post()
                lines = invoice.line_ids
                base = -sum(lines.filtered(lambda l: l.display_type == "product").mapped("balance"))
                tax_amount = -sum(lines.filtered(lambda l: l.display_type == "tax").mapped("balance"))
                totals = order.tax_totals
                # Moneda base: exacto contra los apuntes.
                self.assertAlmostEqual(totals["base_amount"], base, places=2)
                self.assertAlmostEqual(totals["tax_amount"], tax_amount, places=2)
                self.assertAlmostEqual(totals["total_amount"], base + tax_amount, places=2)
                # Moneda del documento: exacto contra la factura.
                for key in ("base_amount_currency", "tax_amount_currency", "total_amount_currency"):
                    self.assertAlmostEqual(totals[key], invoice.tax_totals[key], places=2, msg=key)
                # Moneda alterna: se admite el centimo de redondeo.
                for key in (
                    "base_amount_foreign_currency",
                    "tax_amount_foreign_currency",
                    "total_amount_foreign_currency",
                ):
                    self.assertAlmostEqual(totals[key], invoice.tax_totals[key], delta=0.0101, msg=key)

    def test_12_pricelist_change_does_not_write_the_saved_order(self):
        """Cambiar la lista de precios en el formulario recalcula lo que se ve,
        no la orden guardada, entre moneda base, alterna y tercera.

        REVERSION: si el onchange vuelve a recalcular sobre `self._origin`, la
        orden guardada cambia de precio antes de guardar el formulario.
        """
        self._set_rate(self.usd, self.today, 50.0)
        self._set_rate(self.eur, self.today, 100.0)
        self.env.user.group_ids = [(4, self.env.ref("product.group_product_pricelist").id)]
        # Precio de lista del producto (100 VES) en cada moneda.
        list_prices = {self.ves: 100.0, self.usd: 2.0, self.eur: 1.0}

        for source, target in itertools.permutations(list_prices, 2):
            with self.subTest(source=source.name, target=target.name):
                order = self._create_order(source, price_unit=10.03)
                messages = len(order.message_ids)
                with Form(order) as form:
                    form.pricelist_id = self._pricelist(target)
                    with form.order_line.edit(0) as line:
                        self.assertAlmostEqual(line.price_unit, list_prices[target], places=2)
                    order.invalidate_recordset()
                    order.order_line.invalidate_recordset()
                    self.assertAlmostEqual(order.order_line.price_unit, 10.03, places=2)
                    self.assertEqual(order.currency_id, source)
                    self.assertEqual(len(order.message_ids), messages)
                self.assertEqual(order.currency_id, target)
                self.assertAlmostEqual(order.order_line.price_unit, list_prices[target], places=2)

    def test_13_unsaved_invoice_shows_the_same_alternate_totals_as_saved(self):
        """La columna alterna (USD) de la factura sin guardar es la que queda al
        guardar: documento en USD con IVA incluido y en EUR con redondeo global.

        REVERSION: sin armar el alterno de la factura sin guardar, el widget
        muestra 160,89 + 42,39 en USD (guardada: 160,88 + 42,40) y 175,01 de
        base en EUR (guardada: 174,99).
        """
        self._set_rate(self.usd, self.today, 947.4028)
        self._set_rate(self.eur, self.today, 1011.4067)
        self.env.user.group_ids = [(4, self.env.ref("product.group_product_pricelist").id)]
        products = {}
        for name, amount, override in (
            ("e16", 16.0, "tax_excluded"),
            ("i16", 16.0, "tax_included"),
            ("e31", 31.0, "tax_excluded"),
        ):
            tax = self.env["account.tax"].create({
                "name": f"IVA {name} vista previa",
                "amount": amount,
                "amount_type": "percent",
                "type_tax_use": "sale",
                "price_include_override": override,
                "company_id": self.company.id,
            })
            products[name] = self.env["product.product"].create({
                "name": f"Producto {name} vista previa",
                "taxes_id": [(6, 0, tax.ids)],
            })
        keys = (
            "base_amount_foreign_currency",
            "tax_amount_foreign_currency",
            "total_amount_foreign_currency",
        )
        for method, currency, second in (
            ("round_per_line", self.usd, "i16"),
            ("round_globally", self.usd, "i16"),
            ("round_globally", self.eur, "e31"),
        ):
            with self.subTest(method=method, currency=currency.name):
                self.company.tax_calculation_rounding_method = method
                form = Form(self.env["account.move"].with_context(default_move_type="out_invoice"))
                form.partner_id = self.partner
                form.pricelist_id = self._pricelist(currency)
                for name, quantity, price, discount in (
                    ("e16", 3.33, 10.03, 7.5),
                    (second, 2.91, 7.77, 2.5),
                    ("e31", 1.11, 99.99, 0.0),
                ):
                    with form.invoice_line_ids.new() as line:
                        line.product_id = products[name]
                        line.quantity = quantity
                        line.price_unit = price
                        line.discount = discount
                preview = form.tax_totals
                invoice = form.save()
                invoice.invalidate_recordset()
                for key in keys:
                    self.assertAlmostEqual(preview[key], invoice.tax_totals[key], places=2, msg=key)

    def test_14_cent_amounts_order_matches_invoice_in_alternate_currency(self):
        """Montos de centimos: el IVA alterno del pedido es el de su factura.

        En VEF, un impuesto alterno que redondea a cero se toma de la moneda de
        la compania, apunte por apunte. En USD (la moneda alterna) el apunte
        lleva el impuesto del documento, sin convertir nada.

        REVERSION: en USD el apunte registraba 0,01 convertido desde 6,07 VEF
        con un IVA de 0,00 en el documento; en VEF el pedido sumaba distinto.
        """
        self._set_rate(self.usd, self.today, 947.4028)
        self.company.tax_calculation_rounding_method = "round_per_line"
        taxes = {
            amount: self.env["account.tax"].create({
                "name": f"IVA {amount} centimos",
                "amount": amount,
                "amount_type": "percent",
                "type_tax_use": "sale",
                "price_include_override": "tax_excluded",
                "company_id": self.company.id,
            })
            for amount in (8.0, 16.0, 31.0)
        }
        cases = (
            (self.usd, [(0.01, 1, 16.0), (0.03, 1, 16.0)]),
            (self.ves, [(10.03, 1.34, 16.0), (7.77, 2.91, 16.0), (3.33, 3.33, 8.0), (5.55, 1.11, 31.0)]),
        )
        for currency, lines in cases:
            with self.subTest(currency=currency.name):
                order = self.env["sale.order"].create({
                    "partner_id": self.partner.id,
                    "pricelist_id": self._pricelist(currency).id,
                    "company_id": self.company.id,
                    "order_line": [(0, 0, {
                        "product_id": self.product.id,
                        "product_uom_qty": quantity,
                        "price_unit": price,
                        "tax_ids": [(6, 0, taxes[amount].ids)],
                    }) for price, quantity, amount in lines],
                })
                order.action_confirm()
                invoice = order._create_invoices()
                invoice.action_post()
                for key in (
                    "base_amount_foreign_currency",
                    "tax_amount_foreign_currency",
                    "total_amount_foreign_currency",
                ):
                    self.assertAlmostEqual(
                        order.tax_totals[key], invoice.tax_totals[key], places=2, msg=key)
                if currency == self.usd:
                    for line in invoice.line_ids.filtered(lambda l: l.display_type == "tax"):
                        self.assertAlmostEqual(line.foreign_balance, line.amount_currency, places=2)
