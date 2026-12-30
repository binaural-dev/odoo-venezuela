from odoo.tests import tagged

from .common import RATE, MfInvoiceCurrencyCommon, mf_simulate

# Montos leídos en los papeles de la MF Z7C7046254, en modo IVA incluido
# (tests/mf_fisica/RESULTADOS.md). Son valores fijos a propósito: no salen de
# `mf_simulate` ni del cálculo del módulo.
# (MF, cantidad, unitario, % de IVA, base, IVA, total)
PRINTED = [
    ("726", 1000, 9523.61, 16, 8210008.60, 1313601.38, 9523609.98),
    ("735", 1000, 4.26, 16, 3672.40, 587.58, 4259.98),
    ("736", 5000, 4.26, 16, 18362.00, 2937.92, 21299.92),
    ("737", 1000, 4.25, 8, 3935.20, 314.82, 4250.02),
    ("738", 1000, 4.25, 31, 3244.30, 1005.73, 4250.03),
    ("740", 1, 9523610.00, 16, 8210008.62, 1313601.38, 9523610.00),
    ("746", 1000, 9651.29, 16, 8320077.60, 1331212.42, 9651290.02),
]


@tagged("post_install", "-at_install")
class TestMfPrintedAmounts(MfInvoiceCurrencyCommon):
    """IVA incluido y cantidades grandes (ticket 17390): la MF le quita el IVA
    a cada unidad y redondea esa base a 4 decimales antes de multiplicar, así
    que el total impreso puede no ser precio × cantidad."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tax_additional_included = cls._tax(
            "IVA 31 MF incluido", cls.tax_included.tax_group_id, "tax_included", amount=31.0
        )
        cls.included = {
            16: cls.tax_included,
            8: cls.tax_reduced_included,
            31: cls.tax_additional_included,
            0: cls.tax_exempt_included,
        }

    def _assert_amounts(self, move, base, vat, total, label):
        """Base, IVA y total en Bs del asiento, sin el signo del documento."""
        sign = move.direction_sign
        products = move.line_ids.filtered(lambda line: line.display_type == "product")
        taxes = move.line_ids.filtered("tax_repartition_line_id")
        receivable = move.line_ids.filtered(lambda line: line.display_type == "payment_term")
        self.assertAlmostEqual(sum(products.mapped("balance")) * sign, base, 2, label)
        self.assertAlmostEqual(sum(taxes.mapped("balance")) * sign, vat, 2, label)
        self.assertAlmostEqual(-sum(receivable.mapped("balance")) * sign, total, 2, label)
        self.assertAlmostEqual(abs(move.amount_total_signed), total, 2, label)

    def test_01_printed_invoices(self):
        """El asiento, los totales de la factura y el simulador dan lo impreso."""
        for number, quantity, price, percent, base, vat, total in PRINTED:
            label = f"MF {number}"
            with self.subTest(label):
                move = self._invoice(self.vef, [(quantity, price, self.included[percent], 0)])
                self._assert_amounts(move, base, vat, total, label)
                self.assertAlmostEqual(move.amount_untaxed, base, 2, label)
                self.assertAlmostEqual(move.amount_tax, vat, 2, label)
                self.assertAlmostEqual(move.amount_total, total, 2, label)
                self.assertAlmostEqual(move.tax_totals["total_amount_currency"], total, 2, label)
                line = move.invoice_line_ids
                self.assertAlmostEqual(line.price_subtotal, base, 2, label)
                self.assertAlmostEqual(line.price_total, total, 2, label)
                printed, mf_total = mf_simulate(move._mf_build_invoice_lines(), True)
                self.assertEqual(printed, {line.tax_ids.fiscal_code: (base, vat)}, label)
                self.assertAlmostEqual(mf_total, total, 2, label)

    def test_02_small_quantity_keeps_its_amounts(self):
        """Con cantidades chicas el total sigue siendo precio × cantidad."""
        move = self._invoice(self.vef, [(10, 4.26, self.tax_included, 0)])
        self._assert_amounts(move, 36.72, 5.88, 42.60, "10 × 4,26")

    def test_03_printed_mixed_invoice(self):
        """MF 688: varias líneas, alícuotas y cantidades con decimales. Los IVA
        impresos (6.400,70 y 765,50) suman un céntimo más que el total: el
        asiento lo descuenta de la alícuota reducida, como antes."""
        move = self._invoice(
            self.vef,
            [
                (5, 2133.99, self.tax_included, 0),
                (3, 11911.70, self.tax_included, 0),
                (1.5, 6889.47, self.tax_reduced_included, 0),
                (0.33, 18387.26, self.tax_exempt_included, 0),
            ],
        )
        printed, total = mf_simulate(move._mf_build_invoice_lines(), True)
        self.assertEqual(
            printed, {1: (40004.35, 6400.70), 2: (9568.71, 765.50), 0: (6067.80, 0.0)}
        )
        self.assertAlmostEqual(total, 62807.05, places=2)
        self.assertAlmostEqual(move.amount_total, 62807.05, places=2)
        vats = {
            line.tax_line_id.fiscal_code: -line.balance
            for line in move.line_ids.filtered("tax_repartition_line_id")
        }
        self.assertAlmostEqual(vats[1], 6400.70, places=2)
        self.assertAlmostEqual(vats[2], 765.49, places=2)

    def test_04_large_mixed_invoice(self):
        """MF 745: cantidades grandes, alícuotas mezcladas y dos líneas de la misma:
        cada alícuota suma sus ítems sin redondear y el total se redondea una
        vez."""
        move = self._invoice(
            self.vef,
            [
                (1000, 4.26, self.tax_included, 0),
                (5000, 4.26, self.tax_included, 0),
                (1000, 4.25, self.tax_reduced_included, 0),
                (1000, 4.25, self.tax_additional_included, 0),
                (1000, 4.25, self.tax_exempt_included, 0),
            ],
        )
        # G: 22.034,40 + 3.525,504; R: 3.935,20 + 314,816; A: 3.244,30 +
        # 1.005,733; E: 4.250,00. Suma: 38.309,953.
        self._assert_amounts(move, 33463.90, 4846.05, 38309.95, "mixta")
        printed, total = mf_simulate(move._mf_build_invoice_lines(), True)
        self.assertEqual(
            printed,
            {
                1: (22034.40, 3525.50),
                2: (3935.20, 314.82),
                3: (3244.30, 1005.73),
                0: (4250.00, 0.0),
            },
        )
        self.assertAlmostEqual(total, 38309.95, places=2)

    def test_05_refunds(self):
        """La nota de crédito por reverso copia la factura; la hecha a mano se
        valora igual."""
        move = self._invoice(self.vef, [(1000, 4.26, self.tax_included, 0)])
        reversal = (
            self.env["account.move.reversal"]
            .with_context(active_model="account.move", active_ids=move.ids)
            .create({"journal_id": move.journal_id.id, "reason": "MF"})
        )
        refund = self.env["account.move"].browse(reversal.refund_moves()["res_id"])
        self._post(refund)
        self._assert_amounts(refund, 3672.40, 587.58, 4259.98, "NC por reverso")
        manual = self._invoice(
            self.vef, [(1000, 4.26, self.tax_included, 0)], move_type="out_refund"
        )
        self._assert_amounts(manual, 3672.40, 587.58, 4259.98, "NC a mano")

    def test_06_usd_invoice_of_a_bs_company(self):
        """Factura en USD de una compañía en Bs: el asiento en Bs es el de la
        MF y los montos en USD no cambian."""
        move = self._invoice(self.usd, [(1000, 10.27, self.tax_included, 0)])
        # 10,27 × 803,34 = 8.250,30; ÷ 1,16 = 7.112,3276.
        self.assertEqual(move._mf_build_invoice_lines()[0]["price_unit"], 8250.30)
        self.assertEqual(RATE, 803.34)
        self._assert_amounts(move, 7112327.60, 1137972.42, 8250300.02, "USD")
        self.assertAlmostEqual(move.amount_total, 10270.00, places=2)

    def test_07_paid_invoice_closes_the_document(self):
        """Los pagos que se mandan suman lo que imprime la MF."""
        move = self._invoice(self.vef, [(1000, 4.26, self.tax_included, 0)])
        self._pay(move, self.bank_vef)
        self.assertEqual(move.payment_state, "paid")
        payments = move.check_print_out_invoice()["payment_lines"]
        self.assertAlmostEqual(sum(line["amount"] for line in payments), 4259.98, places=2)

    def test_08_excluded_does_not_change(self):
        """Con el IVA aparte la base es precio × cantidad, sin los 4 decimales."""
        move = self._invoice(self.vef, [(1000, 4.26, self.tax_excluded, 0)])
        self._assert_amounts(move, 4260.00, 681.60, 4941.60, "excluido")
