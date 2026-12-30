"""IVA incluido en el PdV con los montos que imprime la máquina fiscal (ticket 17390).

Los montos esperados están copiados del papel (MF 735 a 748, impresas en una
HKA): no se calculan aquí. La orden se manda con ``sync_from_ui``, como la manda
la caja, y se revisan los montos que quedan en la orden, en la factura y en el
cierre.

KEEP IN SYNC WITH: static/tests/unit/mf_unit_amounts.test.js (los mismos casos
en el JS de la caja).
"""

import uuid

from odoo import Command, fields
from odoo.tests import tagged

from odoo.addons.l10n_ve_pos.tests.test_pos_session_accounting_common import (
    TestPosSessionAccountingBase,
)

# Dólares por bolívar: la caja trabaja en Bs con USD como moneda alterna.
FOREIGN_RATE = 0.0025

# (nombre, [(impuesto, precio, cantidad)], base, IVA, total) impresos.
PRINTED = [
    ("MF 747", [("8", 4.25, 1000)], 3935.20, 314.82, 4250.02),
    ("MF 748", [("16", 4.26, 5000)], 18362.00, 2937.92, 21299.92),
    ("MF 735", [("16", 4.26, 1000)], 3672.40, 587.58, 4259.98),
    ("MF 740", [("16", 9523610.00, 1)], 8210008.62, 1313601.38, 9523610.00),
    (
        "MF 745",
        [
            ("16", 4.26, 1000),
            ("16", 4.26, 5000),
            ("8", 4.25, 1000),
            ("31", 4.25, 1000),
            ("0", 4.25, 1000),
        ],
        33463.90,
        4846.05,
        38309.95,
    ),
]


class PosUnitAmountsCommon(TestPosSessionAccountingBase):
    company_currency_name = "VEF"
    foreign_currency_name = "USD"
    sales_in_foreign = False

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=cls.company.ids))
        cls.company.tax_calculation_rounding_method = "round_globally"
        cls.partner = cls.env["res.partner"].create(
            {"name": "TEST MF", "prefix_vat": "V", "vat": "12345678", "country_id": cls.env.ref("base.ve").id}
        )
        cls.partner.write(
            {
                "property_account_receivable_id": cls.account_receivable.id,
                "property_account_payable_id": cls.account_receivable.id,
            }
        )
        cls._create_rate_of_day(FOREIGN_RATE)
        cls.taxes = {
            key: cls._create_tax(key, amount)
            for key, amount in (("16", 16.0), ("8", 8.0), ("31", 31.0))
        }
        cls.taxes["0"] = cls._create_tax("exento", 0.0)
        cls.taxes["16x"] = cls._create_tax("excluido", 16.0, "tax_excluded")
        cls.products = {key: cls._create_product(key, tax) for key, tax in cls.taxes.items()}

    @classmethod
    def _create_tax(cls, name, amount, price_include="tax_included"):
        return cls.env["account.tax"].create(
            {
                "name": f"MF {name}",
                "amount": amount,
                "amount_type": "percent",
                "price_include_override": price_include,
                "type_tax_use": "sale",
                "tax_group_id": cls.tax_group.id,
                "company_id": cls.company.id,
                "country_id": cls.company.account_fiscal_country_id.id,
            }
        )

    @classmethod
    def _create_product(cls, name, tax):
        product = cls.env["product.product"].create(
            {
                "name": f"Producto {name}",
                "type": "service",
                "available_in_pos": True,
                "company_id": cls.company.id,
                "categ_id": cls.product_category.id,
                "taxes_id": [Command.set(tax.ids)],
                "supplier_taxes_id": [Command.set(cls.purchase_tax.ids)],
            }
        )
        product.property_account_income_id = cls.account_income.id
        return product

    def _session(self):
        session = self.env["pos.session"].search(
            [("config_id", "=", self.config.id), ("state", "!=", "closed")], limit=1
        )
        if not session:
            session = self.env["pos.session"].create(
                {"config_id": self.config.id, "user_id": self.env.uid}
            )
            session.write({"state": "opened", "start_at": fields.Datetime.now()})
        return session

    def _sell(self, lines, total, tax, *, invoice=False, stamped=True, refunded=None, payment=None):
        """Orden cobrada en la caja y sincronizada. ``lines``: (impuesto, precio,
        cantidad[, descuento]); ``total`` y ``tax``, los que mandó la caja."""
        session = self._session()
        method = payment or self.combined_bank_method
        line_commands = []
        for index, (key, price, qty, *discount) in enumerate(lines):
            vals = {
                "uuid": str(uuid.uuid4()),
                "product_id": self.products[key].id,
                "price_unit": price,
                "qty": qty,
                "discount": discount[0] if discount else 0.0,
                "price_subtotal": 0.0,
                "price_subtotal_incl": 0.0,
                "foreign_price": price * FOREIGN_RATE,
                "tax_ids": [Command.set(self.taxes[key].ids)],
                "extra_tax_data": {"mf_unit_base": True} if stamped else False,
            }
            if refunded:
                vals["refunded_orderline_id"] = refunded.lines[index].id
            line_commands.append(Command.create(vals))
        order_uuid = str(uuid.uuid4())
        self.env["pos.order"].sync_from_ui(
            [
                {
                    "uuid": order_uuid,
                    "name": "Orden MF",
                    "session_id": session.id,
                    "company_id": self.company.id,
                    "partner_id": self.partner.id,
                    "pricelist_id": self.config.pricelist_id.id,
                    "fiscal_position_id": False,
                    "user_id": self.env.uid,
                    "date_order": fields.Datetime.to_string(fields.Datetime.now()),
                    "state": "paid",
                    "to_invoice": invoice,
                    "is_refund": bool(refunded),
                    "foreign_currency_rate": FOREIGN_RATE,
                    "foreign_amount_total": total * FOREIGN_RATE,
                    "amount_total": total,
                    "amount_tax": tax,
                    "amount_paid": total,
                    "amount_return": 0.0,
                    "last_order_preparation_change": "{}",
                    "lines": line_commands,
                    "payment_ids": [
                        Command.create(
                            {
                                "uuid": str(uuid.uuid4()),
                                "name": fields.Datetime.to_string(fields.Datetime.now()),
                                "amount": total,
                                "payment_method_id": method.id,
                            }
                        )
                    ],
                }
            ]
        )
        return self.env["pos.order"].search([("uuid", "=", order_uuid)])

    def assertAmounts(self, record, base, tax, total):
        """Base, IVA y total de una orden o una factura, al céntimo."""
        self.assertEqual(
            (
                round(record.amount_total - record.amount_tax, 2),
                round(record.amount_tax, 2),
                round(record.amount_total, 2),
            ),
            (base, tax, total),
        )

    def _core_amounts(self, order):
        """(IVA, total) de la orden recalculados por el servidor."""
        order._compute_prices()
        return round(order.amount_tax, 2), round(order.amount_total, 2)


@tagged("post_install", "-at_install", "l10n_ve_pos_mf", "mf_unit_amounts")
class TestPosOrderUnitAmounts(PosUnitAmountsCommon):
    # ---- Condición de la caja ----

    def test_config_condition(self):
        self.assertTrue(self.config.mf_unit_base)
        data = self.env["pos.config"]._load_pos_data_read(self.config, self.config)
        self.assertTrue(data[0]["mf_unit_base"])

    def test_config_in_other_currency_is_out(self):
        journal = self.env["account.journal"].create(
            {
                "name": "Ventas USD",
                "type": "sale",
                "code": "MFUSD",
                "company_id": self.company.id,
                "currency_id": self.foreign_currency.id,
            }
        )
        config = self.env["pos.config"].create(
            {
                "name": "Caja USD",
                "company_id": self.company.id,
                "journal_id": journal.id,
                "invoice_journal_id": journal.id,
                "payment_method_ids": [Command.clear()],
            }
        )
        self.assertEqual(config.currency_id, self.foreign_currency)
        self.assertFalse(config.mf_unit_base)

    def test_config_with_digital_invoice_is_out(self):
        if "digital_invoice_enabled" not in self.config._fields:
            self.skipTest("binaural_unidigital_pos no está instalado")
        self.config.digital_invoice_enabled = True
        self.config.invalidate_recordset(["mf_unit_base"])
        self.assertFalse(self.config.mf_unit_base)

    # ---- Orden y factura con los montos del papel ----

    def test_order_matches_paper(self):
        for name, lines, base, tax, total in PRINTED:
            with self.subTest(name):
                order = self._sell(lines, total, tax)
                order._compute_prices()
                self.assertAmounts(order, base, tax, total)
                self.assertEqual(order.state, "paid")
                self.assertAlmostEqual(order.amount_paid, total, 2)

    def test_invoice_matches_paper(self):
        for name, lines, base, tax, total in PRINTED:
            with self.subTest(name):
                move = self._sell(lines, total, tax, invoice=True).account_move
                self.assertEqual(move.state, "posted")
                self.assertAmounts(move, base, tax, total)
                # Las líneas suman el documento y el asiento cuadra.
                lines_ = move.invoice_line_ids
                self.assertAlmostEqual(sum(lines_.mapped("price_subtotal")), base, 2)
                self.assertAlmostEqual(sum(lines_.mapped("price_total")), total, 2)
                self.assertAlmostEqual(sum(move.line_ids.mapped("balance")), 0.0, 2)
                self.assertAlmostEqual(move.tax_totals["total_amount_currency"], total, 2)
                # Cobrada completa, sin céntimos pendientes.
                self.assertAlmostEqual(move.amount_residual, 0.0, 2)

    def test_mixed_invoice_amounts_by_rate(self):
        """MF 745: base e IVA de cada alícuota, también en el asiento."""
        _name, lines, _base, tax, total = PRINTED[-1]
        move = self._sell(lines, total, tax, invoice=True).account_move
        by_tax = {
            line.tax_line_id: round(-line.balance, 2)
            for line in move.line_ids
            if line.tax_line_id
        }
        self.assertEqual(sum(by_tax.values()), tax)
        bases = {
            key: round(
                sum(
                    move.invoice_line_ids.filtered(lambda l: l.tax_ids == self.taxes[key]).mapped(
                        "price_subtotal"
                    )
                ),
                2,
            )
            for key in ("16", "8", "31", "0")
        }
        self.assertEqual(bases, {"16": 22034.40, "8": 3935.20, "31": 3244.30, "0": 4250.00})

    def test_invoice_foreign_amounts_do_not_change(self):
        """El alterno de la factura sale de ``foreign_price`` × cantidad: los
        montos fijos en Bs no lo tocan."""
        _name, lines, _base, tax, total = PRINTED[1]
        stamped = self._sell(lines, total, tax, invoice=True).account_move
        plain = self._sell(lines, 21300.00, 2937.93, invoice=True, stamped=False).account_move
        for field in ("foreign_taxable_income", "foreign_total_billed"):
            self.assertAlmostEqual(stamped[field], plain[field], 2, field)
        self.assertAlmostEqual(
            stamped.invoice_line_ids.foreign_subtotal, plain.invoice_line_ids.foreign_subtotal, 2
        )

    def test_editing_the_invoice_line_drops_the_fixed_amounts(self):
        _name, lines, _base, tax, total = PRINTED[0]
        move = self._sell(lines, total, tax, invoice=True).account_move
        line = move.invoice_line_ids
        self.assertTrue(line._mf_has_pos_unit_amounts())
        copy = move.copy()
        copy.invoice_line_ids.quantity = 10
        self.assertFalse(copy.invoice_line_ids._mf_has_pos_unit_amounts())
        self.assertAlmostEqual(copy.amount_total, 42.50, 2)

    # ---- Lo que no debe cambiar ----

    def test_order_charged_without_the_stamp_keeps_its_amounts(self):
        """Cobrada antes del cambio: ni la orden ni la factura se mueven."""
        order = self._sell(PRINTED[0][1], 4250.00, 314.81, invoice=True, stamped=False)
        self.assertEqual(self._core_amounts(order), (314.81, 4250.00))
        self.assertAmounts(order.account_move, 3935.19, 314.81, 4250.00)

    def test_excluded_and_exempt_orders_do_not_change(self):
        for lines in ([("16x", 4.26, 5000)], [("0", 4.25, 1000)], [("16x", 3.33, 7), ("0", 1.11, 3)]):
            with self.subTest(lines):
                order = self._sell(lines, 1.0, 0.0)
                plain = self._sell(lines, 1.0, 0.0, stamped=False)
                self.assertEqual(self._core_amounts(order), self._core_amounts(plain))

    def test_small_sales_keep_price_times_quantity(self):
        """Hasta 76 unidades con precios de 2 decimales, el total sigue siendo
        precio × cantidad."""
        AccountTax = self.env["account.tax"]
        currency = self.company.currency_id
        for key in ("16", "8", "31"):
            tax = self.taxes[key]
            for cents in range(1, 3000, 7):
                price = cents / 100
                for qty in (1, 2, 3, 7, 12, 25, 50, 76):
                    line = AccountTax._prepare_base_line_for_taxes_computation(
                        {},
                        currency_id=currency,
                        tax_ids=tax,
                        price_unit=price,
                        quantity=qty,
                    )
                    line["mf_unit_base"] = "unit"
                    ((base, vat),) = AccountTax._mf_compute_unit_amounts([line], currency)
                    self.assertEqual(round(base + vat, 2), round(price * qty, 2), (key, price, qty))

    # ---- Reembolsos ----

    def test_full_refund(self):
        for name, lines, base, tax, total in (PRINTED[0], PRINTED[-1]):
            with self.subTest(name):
                sale = self._sell(lines, total, tax, invoice=True)
                refund = self._sell(
                    [(key, price, -qty) for key, price, qty in lines],
                    -total,
                    -tax,
                    invoice=True,
                    refunded=sale,
                )
                self.assertEqual(self._core_amounts(refund), (-tax, -total))
                self.assertEqual(refund.account_move.move_type, "out_refund")
                self.assertAmounts(refund.account_move, base, tax, total)

    def test_partial_refund(self):
        _name, lines, _base, tax, total = PRINTED[0]
        sale = self._sell(lines, total, tax, invoice=True)
        # 400 × 3,9352 = 1.574,08; × 1,08 = 1.700,0064.
        refund = self._sell(
            [("8", 4.25, -400)], -1700.01, -125.93, invoice=True, refunded=sale
        )
        self.assertEqual(self._core_amounts(refund), (-125.93, -1700.01))
        self.assertAmounts(refund.account_move, 1574.08, 125.93, 1700.01)

    def test_backend_refund_keeps_the_stamp(self):
        _name, lines, _base, tax, total = PRINTED[0]
        sale = self._sell(lines, total, tax)
        refund = self.env["pos.order"].browse(sale.refund()["res_id"])
        self.assertAlmostEqual(refund.amount_total, -total, 2)

    # ---- Descuento, mínimo fiscal y fraccionarias ----

    def test_line_discount_uses_the_unit_price_sent_to_the_printer(self):
        """4,26 − 10 % se manda como 3,83: 3,83 ÷ 1,16 = 3,3017 × 1.000."""
        order = self._sell([("16", 4.26, 1000, 10)], 3829.97, 528.27, invoice=True)
        self.assertEqual(self._core_amounts(order), (528.27, 3829.97))
        self.assertAmounts(order.account_move, 3301.70, 528.27, 3829.97)

    def test_fiscal_minimum_line(self):
        """100 % de descuento: 0,01 con el descuento de su cantidad; la línea
        completa vale 0,01, no 0."""
        order = self._sell([("16", 0.01, 5, 80), ("16", 4.26, 1000)], 4259.99, 587.58, invoice=True)
        self.assertEqual(self._core_amounts(order), (587.58, 4259.99))
        self.assertAmounts(order.account_move, 3672.41, 587.58, 4259.99)
        refund = self._sell(
            [("16", 0.01, -5, 80), ("16", 4.26, -1000)], -4259.99, -587.58, refunded=order
        )
        self.assertEqual(self._core_amounts(refund), (-587.58, -4259.99))

    def test_fractional_quantity(self):
        """1.234,57 × 3,6724 = 4.533,8349 → 4.533,83; × 1,16 = 5.259,2485 → 5.259,25."""
        order = self._sell([("16", 4.26, 1234.57)], 5259.25, 725.42, invoice=True)
        self.assertEqual(self._core_amounts(order), (725.42, 5259.25))
        self.assertAmounts(order.account_move, 4533.83, 725.42, 5259.25)

    # ---- Cierre de caja ----

    def test_session_closing_entry(self):
        """Ventas sin factura: el asiento de la sesión suma lo cobrado."""
        expected_tax = expected_total = 0.0
        for _name, lines, _base, tax, total in PRINTED:
            self._sell(lines, total, tax)
            expected_tax += tax
            expected_total += total
        session = self._session()
        session.action_pos_session_closing_control()
        self.assertEqual(session.state, "closed")
        move = session.move_id
        tax_lines = move.line_ids.filtered("tax_line_id")
        self.assertAlmostEqual(-sum(tax_lines.mapped("balance")), expected_tax, 2)
        income = move.line_ids.filtered(lambda line: line.account_id == self.account_income)
        # Los impuestos de prueba no tienen cuenta: caen en la de ingresos.
        self.assertAlmostEqual(-sum((income | tax_lines).mapped("balance")), expected_total, 2)
        self.assertAlmostEqual(sum(move.line_ids.mapped("balance")), 0.0, 2)
        self.assertFalse(
            move.line_ids.filtered(lambda line: "ounding" in (line.name or "")), "sin ajuste de redondeo"
        )
