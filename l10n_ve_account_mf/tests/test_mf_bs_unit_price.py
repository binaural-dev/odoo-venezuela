import logging
from unittest.mock import patch

from odoo import Command, fields
from odoo.tests import tagged

from .common import MF_RATES, MfInvoiceCurrencyCommon, mf_simulate

_logger = logging.getLogger(__name__)

# Ticket 636 (MF-11 en la MF física): factura en Bs con descuento % por línea.
# La MF recibe el unitario neto, lo redondea a 2 decimales y lo multiplica:
# 2 × 1.752,32 = 3.504,64; Odoo redondeaba el total de la línea (3.504,65).
MF11 = [(3, 1000.00, 7.5), (2, 1999.00, 12.34), (4, 749.00, 50.0), (1, 555.00, 99.0)]
# Sin descuento (S15 y S01 × 100 de los escenarios físicos y uno con fracciones).
MF17 = [(4, 333.00, 0.0), (1, 2730.00, 0.0), (2, 99.00, 0.0)]
FRACTIONS = [(1.5, 10.01, 0.0), (1.5, 10.01, 0.0)]


@tagged("post_install", "-at_install")
class TestMfBsUnitPrice(MfInvoiceCurrencyCommon):
    """Factura en Bs de una compañía en Bs que imprime por máquina fiscal: el
    unitario neto se redondea con «Product Price» y el subtotal de cada
    línea, el IVA, la cuenta por cobrar y los totales salen de unitario ×
    cantidad con la regla de la MF; es lo que imprime la MF, al céntimo, con
    descuento o sin él."""

    def _lines(self, lines, tax):
        return [(quantity, price, tax, discount) for quantity, price, discount in lines]

    def _without_bs_unit(self):
        """El cálculo anterior: la factura en Bs no se valora como la MF (el
        payload manda el unitario neto sin redondear)."""
        AccountMove = type(self.env["account.move"])
        # create=True: la prueba en rojo corre estos tests contra el código
        # anterior, que no tiene el método.
        return patch.object(AccountMove, "_mf_bs_valued", lambda self: False, create=True)

    def _assert_matches_mf(self, move, included, label):
        """El documento en Bs es lo que imprime la MF: total, cuenta por
        cobrar, base e IVA de cada alícuota (lo que la MF redondea, igual; lo
        que no, ±0,01 para sumar su total), y los montos del documento
        (`amount_currency`, subtotales, totales) iguales al asiento."""
        payload = move._mf_build_invoice_lines()
        printed, mf_total = mf_simulate(payload, included)
        sign = move.direction_sign
        self.assertAlmostEqual(move.amount_total, mf_total, places=2, msg=label)
        self.assertAlmostEqual(abs(move.amount_total_signed), mf_total, places=2, msg=label)
        receivable = move.line_ids.filtered(lambda line: line.display_type == "payment_term")
        self.assertAlmostEqual(
            -sum(receivable.mapped("balance")) * sign, mf_total, places=2, msg=label
        )
        entry = {}
        for line in move.invoice_line_ids.filtered(lambda line: line.display_type == "product"):
            code = line.tax_ids[:1].fiscal_code if line.tax_ids else 0
            base, vat = entry.get(code, (0.0, 0.0))
            entry[code] = (base + line.balance * sign, vat)
        for line in move.line_ids.filtered("tax_repartition_line_id"):
            base, vat = entry.get(line.tax_line_id.fiscal_code, (0.0, 0.0))
            entry[line.tax_line_id.fiscal_code] = (base, vat + line.balance * sign)
        self.assertEqual(set(printed), set(entry), label)
        for code in sorted(printed):
            rounded, free = (0, 1) if included and MF_RATES[code] else (1, 0)
            self.assertAlmostEqual(
                entry[code][rounded], printed[code][rounded], places=2, msg=f"{label} {code}"
            )
            self.assertLessEqual(
                abs(entry[code][free] - printed[code][free]), 0.0101, msg=f"{label} {code}"
            )
        # En Bs la moneda del documento es la de la compañía: los mismos montos.
        for line in move.line_ids:
            self.assertAlmostEqual(line.amount_currency, line.balance, places=2, msg=label)
        products = move.invoice_line_ids.filtered(lambda line: line.display_type == "product")
        for line in products:
            self.assertAlmostEqual(line.price_subtotal, line.balance * sign, places=2, msg=label)
        self.assertAlmostEqual(
            sum(products.mapped("price_subtotal")), move.amount_untaxed, places=2, msg=label
        )
        self.assertAlmostEqual(
            sum(products.mapped("price_total")), move.amount_total, places=2, msg=label
        )
        totals = move.tax_totals
        self.assertAlmostEqual(totals["base_amount_currency"], move.amount_untaxed, places=2, msg=label)
        self.assertAlmostEqual(totals["tax_amount_currency"], move.amount_tax, places=2, msg=label)
        self.assertAlmostEqual(totals["total_amount_currency"], mf_total, places=2, msg=label)
        for item in payload:
            self.assertNotIn("discount_amount", item, label)
        return payload, printed, mf_total

    def _check_case(self, label, lines, included=False):
        """Factura publicada contra la misma con el cálculo anterior: ahora
        cuadra con la MF; deja en el log la fila de la tabla del informe."""
        move = self._invoice(self.vef, lines)
        with self._without_bs_unit():
            before = self._invoice(self.vef, lines)
        self.assertTrue(move._mf_company_unit_valued(), label)
        payload, printed, mf_total = self._assert_matches_mf(move, included, label)
        _logger.info(
            "MF-BS|%s|odoo=%.2f (base %.2f iva %.2f)|mf=%.2f|antes=%.2f (base %.2f iva %.2f)",
            label,
            move.amount_total,
            move.amount_untaxed,
            move.amount_tax,
            mf_total,
            before.amount_total,
            before.amount_untaxed,
            before.amount_tax,
        )
        for code, (base, vat) in sorted(printed.items()):
            _logger.info("MF-BS-ALICUOTA|%s|%s|mf base=%.2f iva=%.2f", label, code, base, vat)
        return move, before, payload

    # ---- Casos -----------------------------------------------------------------

    def test_01_ticket_636_excluded(self):
        """MF-11 con IVA excluido: el ticket 636 de la MF física."""
        move, before, payload = self._check_case("MF-11 excluido", self._lines(MF11, self.tax_excluded))
        self.assertEqual(
            [item["price_unit"] for item in payload], [925.00, 1752.32, 374.50, 5.55]
        )
        self.assertEqual(
            move.invoice_line_ids.mapped("price_subtotal"), [2775.00, 3504.64, 1498.00, 5.55]
        )
        # Ticket: SUBTTL 7.783,19, IVA 1.245,31, TOTAL 9.028,50.
        self.assertAlmostEqual(move.amount_untaxed, 7783.19, places=2)
        self.assertAlmostEqual(move.amount_tax, 1245.31, places=2)
        self.assertAlmostEqual(move.amount_total, 9028.50, places=2)
        self.assertAlmostEqual(move.amount_residual, 9028.50, places=2)
        # Antes: 2 × 1.752,3234 = 3.504,65 y 9.028,51.
        self.assertAlmostEqual(before.amount_total, 9028.51, places=2)

    def test_02_ticket_636_included(self):
        """MF-11 con IVA incluido (lote 3 de poscon2, INV/2026/0112): la MF da
        7.783,19 = base round(7.783,19 ÷ 1,16) 6.709,65 + IVA 1.073,54."""
        move, before, _payload = self._check_case(
            "MF-11 incluido", self._lines(MF11, self.tax_included), included=True
        )
        self.assertAlmostEqual(move.amount_total, 7783.19, places=2)
        self.assertAlmostEqual(move.amount_untaxed, 6709.65, places=2)
        self.assertAlmostEqual(move.amount_tax, 1073.54, places=2)
        self.assertAlmostEqual(before.amount_total, 7783.20, places=2)

    def test_03_quantity_one(self):
        """Cantidad 1: el ítem ya va redondeado, pero varias líneas de la
        misma alícuota suman la diferencia: 3 × 1.752,32 = 5.256,96, no
        round(3 × 1.752,3234) = 5.256,97."""
        lines = [(1, 1999.00, 12.34)] * 3
        move, before, _payload = self._check_case("cantidad 1 excluido", self._lines(lines, self.tax_excluded))
        self.assertAlmostEqual(move.amount_untaxed, 5256.96, places=2)
        self.assertAlmostEqual(move.amount_tax, 841.11, places=2)
        self.assertAlmostEqual(move.amount_total, 6098.07, places=2)
        self.assertAlmostEqual(before.amount_total, 6098.09, places=2)

        move, _before, _payload = self._check_case(
            "cantidad 1 incluido", self._lines(lines, self.tax_included), included=True
        )
        self.assertAlmostEqual(move.amount_total, 5256.96, places=2)
        self.assertAlmostEqual(move.amount_untaxed, 4531.86, places=2)
        self.assertAlmostEqual(move.amount_tax, 725.10, places=2)

    def test_04_quantity_greater_than_one(self):
        """4 × 5.068,87 −10 % (el caso del handoff): la MF 4 × 4.561,98 =
        18.247,92; Odoo redondeaba 18.247,932 a 18.247,93."""
        lines = [(4, 5068.87, 10.0)]
        move, before, _payload = self._check_case(
            "cantidad 4 excluido", self._lines(lines, self.tax_excluded)
        )
        self.assertAlmostEqual(move.amount_untaxed, 18247.92, places=2)
        self.assertAlmostEqual(move.amount_tax, 2919.67, places=2)
        self.assertAlmostEqual(move.amount_total, 21167.59, places=2)
        self.assertAlmostEqual(before.amount_total, 21167.60, places=2)

        move, _before, _payload = self._check_case(
            "cantidad 4 incluido", self._lines(lines, self.tax_included), included=True
        )
        self.assertAlmostEqual(move.amount_total, 18247.92, places=2)
        self.assertAlmostEqual(move.amount_untaxed, 15730.97, places=2)
        self.assertAlmostEqual(move.amount_tax, 2516.95, places=2)

    def test_05_fractional_quantities_and_rates(self):
        """Cantidades fraccionarias, tres alícuotas y una línea sin descuento
        en la misma factura: toda la factura se valora como la MF."""
        excluded = [
            (1.5, 6889.47, self.tax_reduced, 5.0),
            (0.33, 18387.26, self.tax_exempt, 3.0),
            (3, 11911.70, self.tax_excluded, 12.34),
            (5, 2133.99, self.tax_excluded, 0.0),
        ]
        move, before, payload = self._check_case("fracciones excluido", excluded)
        self.assertEqual(
            [item["price_unit"] for item in payload], [6545.00, 17835.64, 10441.80, 2133.99]
        )
        self.assertAlmostEqual(move.amount_tax, 7504.66, places=2)
        self.assertAlmostEqual(move.amount_total, 65203.27, places=2)
        self.assertAlmostEqual(before.amount_total, 65203.25, places=2)

        included = [
            (quantity, price, {
                self.tax_reduced: self.tax_reduced_included,
                self.tax_exempt: self.tax_exempt_included,
                self.tax_excluded: self.tax_included,
            }[tax], discount)
            for quantity, price, tax, discount in excluded
        ]
        move, _before, _payload = self._check_case("fracciones incluido", included, included=True)
        self.assertAlmostEqual(move.amount_total, 57698.61, places=2)
        self.assertAlmostEqual(move.amount_tax, 6519.68, places=2)
        self.assertAlmostEqual(move.amount_untaxed, 51178.93, places=2)

    def test_06_paid_in_bs_closes_the_mf_document(self):
        """Pagada completa en Bs: el pago que se manda a la MF es su total."""
        move = self._invoice(self.vef, self._lines(MF11, self.tax_excluded))
        self._pay(move, self.bank_vef)
        self.assertEqual(move.payment_state, "paid")
        payload = move.check_print_out_invoice()
        _printed, mf_total = mf_simulate(payload["invoice_lines"], False)
        self.assertAlmostEqual(mf_total, 9028.50, places=2)
        self.assertAlmostEqual(sum(p["amount"] for p in payload["payment_lines"]), 9028.50, places=2)

    def test_07_draft_edits_keep_matching(self):
        move = self._invoice(self.vef, self._lines(MF11, self.tax_excluded), post=False)
        self.assertTrue(move._mf_company_unit_applies())
        self._assert_matches_mf(move, False, "borrador")
        first, second = move.invoice_line_ids[:2]
        second.quantity = 3
        self._assert_matches_mf(move, False, "cantidad")
        self.assertAlmostEqual(second.price_subtotal, 3 * 1752.32, places=2)
        move.write(
            {
                "invoice_line_ids": [
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "name": "L5",
                            "quantity": 0.33,
                            "price_unit": 18387.26,
                            "discount": 3.0,
                            "account_id": self.acc_inc.id,
                            "tax_ids": [Command.set(self.tax_reduced.ids)],
                        }
                    )
                ]
            }
        )
        self._assert_matches_mf(move, False, "línea nueva")
        move.write({"invoice_line_ids": [Command.delete(first.id)]})
        self._assert_matches_mf(move, False, "línea borrada")
        balances = move.line_ids.sorted("id").mapped("balance")
        self._post(move)
        self.assertEqual(move.line_ids.sorted("id").mapped("balance"), balances)
        self._assert_matches_mf(move, False, "publicada")

    def test_08_discount_removed_in_draft(self):
        """Si el borrador se queda sin descuentos, queda igual que una factura
        que nunca los tuvo."""
        lines = [(2, 1999.00, 12.34), (1.5, 6889.47, 0.0)]
        move = self._invoice(self.vef, self._lines(lines, self.tax_included), post=False)
        self.assertTrue(move._mf_company_unit_applies())
        move.invoice_line_ids[0].discount = 0.0
        self.assertTrue(move._mf_company_unit_applies())
        self._post(move)
        self._assert_matches_mf(move, True, "sin descuento")
        plain = self._invoice(
            self.vef, self._lines([(2, 1999.00, 0.0), (1.5, 6889.47, 0.0)], self.tax_included)
        )
        self.assertEqual(
            move.line_ids.sorted("id").mapped(lambda l: (l.display_type, l.balance)),
            plain.line_ids.sorted("id").mapped(lambda l: (l.display_type, l.balance)),
        )

    def test_09_credit_note(self):
        move = self._invoice(self.vef, self._lines(MF11, self.tax_excluded))
        reversal = (
            self.env["account.move.reversal"]
            .with_context(active_model="account.move", active_ids=move.ids)
            .create({"journal_id": move.journal_id.id, "reason": "MF"})
        )
        refund = self.env["account.move"].browse(reversal.refund_moves()["res_id"])
        self.assertEqual(
            sorted(refund.line_ids.mapped(lambda l: (l.display_type, -l.balance))),
            sorted(move.line_ids.mapped(lambda l: (l.display_type, l.balance))),
        )
        self._post(refund)
        self._assert_matches_mf(refund, False, "NC total")
        partial = self._invoice(
            self.vef, self._lines([(2, 1999.00, 12.34)], self.tax_included), move_type="out_refund"
        )
        self._assert_matches_mf(partial, True, "NC parcial")
        self.assertAlmostEqual(partial.amount_total, 3504.64, places=2)

    # ---- Regresiones: igual que antes -------------------------------------------

    def _assert_same_as_before(self, move, before, label):
        for field in ("amount_untaxed", "amount_tax", "amount_total", "amount_total_signed"):
            self.assertAlmostEqual(move[field], before[field], places=2, msg=f"{label} {field}")
        self.assertEqual(
            move.line_ids.sorted("id").mapped(
                lambda l: (l.display_type, l.amount_currency, l.balance, l.price_subtotal)
            ),
            before.line_ids.sorted("id").mapped(
                lambda l: (l.display_type, l.amount_currency, l.balance, l.price_subtotal)
            ),
            label,
        )

    def test_10_included_without_discount_base_and_vat(self):
        """MF-17 (S15 × 100, IVA incluido, sin descuento): el total ya
        cuadraba, pero l10n_ve_accountant redondea la base de cada línea
        (1.148,28 + 2.353,45 + 170,69 = 3.672,42); la MF redondea la de la
        alícuota: round(4.260 ÷ 1,16) = 3.672,41, IVA 587,59."""
        move, before, payload = self._check_case(
            "MF-17 incluido", self._lines(MF17, self.tax_included), included=True
        )
        self.assertEqual([item["price_unit"] for item in payload], [333.00, 2730.00, 99.00])
        self.assertAlmostEqual(move.amount_total, 4260.00, places=2)
        self.assertAlmostEqual(move.amount_untaxed, 3672.41, places=2)
        self.assertAlmostEqual(move.amount_tax, 587.59, places=2)
        self.assertAlmostEqual(before.amount_untaxed, 3672.42, places=2)
        self.assertAlmostEqual(before.amount_tax, 587.58, places=2)

    def test_10b_included_without_discount_fractions(self):
        """IVA incluido y cantidades fraccionarias, sin descuento: Odoo
        redondeaba el total de cada línea (1,5 × 10,01 = 15,015 → 15,02, dos
        veces 30,04); la MF suma exacto: 30,03."""
        move, before, _payload = self._check_case(
            "fracciones sin descuento incluido",
            self._lines(FRACTIONS, self.tax_included),
            included=True,
        )
        self.assertAlmostEqual(move.amount_total, 30.03, places=2)
        self.assertAlmostEqual(before.amount_total, 30.04, places=2)
        # Ticket 631 en incluido: MF 62.807,05 (el lote 4, validado en la MF física).
        lines = [
            (5, 2133.99, self.tax_included, 0),
            (3, 11911.70, self.tax_included, 0),
            (1.5, 6889.47, self.tax_reduced_included, 0),
            (0.33, 18387.26, self.tax_exempt_included, 0),
        ]
        move, before, _payload = self._check_case("631 incluido", lines, included=True)
        self.assertAlmostEqual(move.amount_total, 62807.05, places=2)
        self.assertAlmostEqual(before.amount_total, 62807.06, places=2)

    def test_10c_excluded_without_discount_same_totals(self):
        """IVA excluido sin descuento: los totales ya eran los de la MF y no
        cambian (ticket 631: 71.058,60)."""
        lines = [
            (5, 2133.99, self.tax_excluded, 0),
            (3, 11911.70, self.tax_excluded, 0),
            (1.5, 6889.47, self.tax_reduced, 0),
            (0.33, 18387.26, self.tax_exempt, 0),
        ]
        move, before, payload = self._check_case("631 excluido", lines)
        self.assertEqual(
            [item["price_unit"] for item in payload], [2133.99, 11911.70, 6889.47, 18387.26]
        )
        self.assertAlmostEqual(move.amount_total, 71058.60, places=2)
        for field in ("amount_untaxed", "amount_tax", "amount_total"):
            self.assertAlmostEqual(move[field], before[field], places=2, msg=field)

    def test_11_free_print_type_unchanged(self):
        self.company.invoice_print_type = "free"
        move = self._invoice(self.vef, self._lines(MF11, self.tax_excluded))
        self.assertFalse(move._mf_company_unit_valued())
        with self._without_bs_unit():
            before = self._invoice(self.vef, self._lines(MF11, self.tax_excluded))
        self._assert_same_as_before(move, before, "forma libre")
        self.assertAlmostEqual(move.amount_total, 9028.51, places=2)

    def test_11b_pos_invoice_unchanged(self):
        """Una factura del PdV (`_mf_from_pos`) se queda con los montos que
        le da Odoo, los mismos contra los que el PdV concilia los pagos de la
        orden: en Bs con descuento, 9.028,51 y no los 9.028,50 de la MF."""
        AccountMove = type(self.env["account.move"])
        for tax, total in ((self.tax_excluded, 9028.51), (self.tax_included, 7783.20)):
            lines = self._lines(MF11, tax)
            with patch.object(AccountMove, "_mf_from_pos", lambda self: True):
                move = self._invoice(self.vef, lines)
                self.assertFalse(move._mf_company_unit_valued())
            with self._without_bs_unit():
                before = self._invoice(self.vef, lines)
            self._assert_same_as_before(move, before, f"PdV {tax.name}")
            self.assertAlmostEqual(move.amount_total, total, places=2)

    def test_11c_invoice_without_pos_order(self):
        """Una factura de Contabilidad no tiene pedidos del PdV."""
        move = self._invoice(self.vef, self._lines(MF11, self.tax_excluded))
        self.assertFalse(move._mf_from_pos())
        self.assertTrue(move._mf_company_unit_valued())

    def test_12_vendor_bill_unchanged(self):
        self.sale_journal = self.env["account.journal"].search(
            [("type", "=", "purchase"), ("company_id", "=", self.company.id)], limit=1
        ) or self.env["account.journal"].create(
            {
                "name": "Compras MF",
                "code": "CMF",
                "type": "purchase",
                "company_id": self.company.id,
                "default_account_id": self.acc_inc.id,
            }
        )
        move = self._invoice(self.vef, self._lines(MF11, self.tax_excluded), move_type="in_invoice")
        self.assertFalse(move._mf_company_unit_valued())
        with self._without_bs_unit():
            before = self._invoice(
                self.vef, self._lines(MF11, self.tax_excluded), move_type="in_invoice"
            )
        self._assert_same_as_before(move, before, "compra")
        self.assertAlmostEqual(move.amount_total, 9028.51, places=2)

    def test_13_usd_invoice_with_discount_unchanged(self):
        """La factura en divisas con descuento sigue como en la PoC: su
        unitario en Bs es precio neto × tasa."""
        lines = [(2, 19.99, self.tax_excluded, 12.34)]
        move = self._invoice(self.usd, lines)
        with self._without_bs_unit():
            before = self._invoice(self.usd, lines)
        self.assertEqual(
            move.line_ids.sorted("id").mapped(lambda l: (l.display_type, l.amount_currency, l.balance)),
            before.line_ids.sorted("id").mapped(lambda l: (l.display_type, l.amount_currency, l.balance)),
        )
        # $ 19,99 × 0,8766 × 803,34 = 14.077,1124 → 14.077,11.
        self.assertEqual(move._mf_build_invoice_lines()[0]["price_unit"], 14077.11)

    def test_14_old_posted_invoice_keeps_its_entry(self):
        """Una factura en Bs publicada con el cálculo anterior conserva su
        asiento y sus totales (los montos fijos de una factura publicada son
        su saldo)."""
        for lines, tax in ((MF11, self.tax_included), (MF17, self.tax_included)):
            with self._without_bs_unit():
                old = self._invoice(self.vef, self._lines(lines, tax))
                totals = old.tax_totals
                entry = old.line_ids.sorted("id").mapped(lambda l: (l.display_type, l.balance))
            old.invalidate_recordset()
            self.assertTrue(old._mf_company_unit_valued())
            self.assertEqual(
                old.line_ids.sorted("id").mapped(lambda l: (l.display_type, l.balance)), entry
            )
            for key in ("base_amount_currency", "tax_amount_currency", "total_amount_currency"):
                self.assertAlmostEqual(old.tax_totals[key], totals[key], places=2, msg=key)
        with self._without_bs_unit():
            old = self._invoice(self.vef, self._lines(MF11, self.tax_excluded))
        entry = old.line_ids.sorted("id").mapped(lambda l: (l.display_type, l.balance))
        old.invalidate_recordset()
        self.assertTrue(old._mf_company_unit_valued())
        self.assertEqual(old.line_ids.sorted("id").mapped(lambda l: (l.display_type, l.balance)), entry)
        self.assertAlmostEqual(old.amount_total, 9028.51, places=2)
        self.assertAlmostEqual(old.tax_totals["total_amount_currency"], 9028.51, places=2)
        # Lo que se imprimiría ahora: 9.028,50 (la MF ya redondeaba el unitario).
        _printed, mf_total = mf_simulate(old._mf_build_invoice_lines(), False)
        self.assertAlmostEqual(mf_total, 9028.50, places=2)

    # ---- Rendimiento -------------------------------------------------------------

    def _many_lines(self, count):
        """`count` líneas con IVA incluido en dos alícuotas, cantidades y
        descuentos variados: el caso más caro (l10n_ve_accountant rehace la
        base de cada línea con IVA incluido)."""
        return [
            (
                1 + index % 3,
                1000.0 + index,
                self.tax_included if index % 2 else self.tax_reduced_included,
                (index % 4) * 2.5,
            )
            for index in range(count)
        ]

    def _save_edit_and_post(self, currency, count):
        """Lo que hace el usuario: guarda la factura, cambia una línea y la
        publica."""
        move = self._invoice(currency, self._many_lines(count), post=False)
        line = move.invoice_line_ids.sorted("id")[count // 2]
        move.write({"invoice_line_ids": [Command.update(line.id, {"quantity": 7})]})
        self._post(move)
        return move

    def _queries(self, function):
        self.env.flush_all()
        self.env.cr.flush()
        count = self.cr.sql_log_count
        result = function()
        self.env.flush_all()
        self.env.cr.flush()
        return result, self.cr.sql_log_count - count

    def test_15_cost_does_not_grow_with_the_lines(self):
        """Los grupos de la MF se calculan una vez por estado de la factura,
        no una vez por línea en cada sincronización: con 100 líneas se
        calculan (y se saca la firma de las líneas) las mismas veces que con
        10. Antes, guardar una factura de 200 líneas costaba el cuadrado de
        sus líneas (19,7 s contra 1,8 s sin la valoración)."""
        AccountMove = type(self.env["account.move"])
        compute = AccountMove._mf_compute_unit_groups
        signature = AccountMove._mf_company_unit_signature
        for currency in (self.vef, self.usd):
            calls = {}

            def counting(function, name):
                def wrapper(move, lines):
                    calls[name] = calls.get(name, 0) + 1
                    return function(move, lines)

                return wrapper

            counts = {}
            for count in (10, 100):
                calls.clear()
                with (
                    patch.object(AccountMove, "_mf_compute_unit_groups", counting(compute, "groups")),
                    patch.object(AccountMove, "_mf_company_unit_signature", counting(signature, "signature")),
                ):
                    move = self._save_edit_and_post(currency, count)
                self.assertTrue(move._mf_company_unit_valued())
                counts[count] = dict(calls)
            _logger.info("MF-COSTO|%s|10 líneas %s|100 líneas %s", currency.name, counts[10], counts[100])
            self.assertTrue(counts[10].get("groups"), currency.name)
            self.assertEqual(counts[100], counts[10], currency.name)

    def test_16_queries_with_100_lines(self):
        """Una factura de 100 líneas hace las mismas consultas, más o menos,
        valorada como la MF que sin la valoración: antes eran unas 7.000 más
        (dos por cada pedido de montos de una línea). Se compara con la misma
        factura sin la valoración y no con un número fijo, que cambia con los
        módulos instalados."""
        AccountMove = type(self.env["account.move"])
        for currency in (self.vef, self.usd):
            not_valued = patch.object(AccountMove, "_mf_company_unit_valued", lambda self: False)
            # Calienta las cachés de Odoo con las dos variantes.
            self._save_edit_and_post(currency, 3)
            with not_valued:
                self._save_edit_and_post(currency, 3)
            with not_valued:
                _before, queries_before = self._queries(
                    lambda currency=currency: self._save_edit_and_post(currency, 100)
                )
            with self.assertQueryCount(queries_before + 10):
                move = self._save_edit_and_post(currency, 100)
            self.assertTrue(move._mf_company_unit_valued())
            _logger.info("MF-CONSULTAS|%s|sin valorar %s", currency.name, queries_before)


@tagged("post_install", "-at_install")
class TestMfBsUnitPriceForm(MfInvoiceCurrencyCommon):
    """El borrador en el formulario (registro virtual, antes de guardar)."""

    def test_form_totals_before_saving(self):
        from odoo.tests import Form

        for tax, expected in ((self.tax_excluded, 9028.50), (self.tax_included, 7783.19)):
            self.product.taxes_id = tax
            # El diario por contexto: el core oculta `journal_id` en el
            # formulario cuando hay un solo diario de ventas (`show_journal`).
            with Form(
                self.env["account.move"].with_context(
                    default_move_type="out_invoice", default_journal_id=self.sale_journal.id
                )
            ) as form:
                form.partner_id = self.partner
                form.currency_id = self.vef
                form.invoice_date = fields.Date.today()
                for quantity, price, discount in MF11:
                    with form.invoice_line_ids.new() as line:
                        line.product_id = self.product
                        line.quantity = quantity
                        line.price_unit = price
                        line.discount = discount
                self.assertAlmostEqual(
                    form.tax_totals["total_amount_currency"], expected, places=2, msg=tax.name
                )
            move = form.record
            self.assertAlmostEqual(move.amount_total, expected, places=2, msg=tax.name)
