from unittest.mock import patch

from odoo.exceptions import ValidationError
from odoo.tests import tagged
from odoo.tools import float_round

from .common import MfInvoiceCurrencyCommon


@tagged("post_install", "-at_install")
class TestMfInvoiceCurrency(MfInvoiceCurrencyCommon):
    """Payload de la máquina fiscal para facturas en una moneda distinta a la
    de la compañía (compañía en Bs, factura en USD): líneas y pagos en Bs."""

    # ---- Ítem en Bs -------------------------------------------------------

    def test_company_unit_price_rounds_the_converted_net_price(self):
        move = self._invoice(
            self.usd,
            [(5, 2.32, self.tax_excluded, 0), (1, 12.95, self.tax_excluded, 7.5)],
            post=False,
        )
        first, second = move.invoice_line_ids
        # $ 2,32 × 803,34 = 1.863,7488 → 1.863,75 («Product Price» a 2).
        self.assertEqual(move._mf_company_unit_price(first), 1863.75)
        # Neto de descuento: $ 12,95 × 0,925 × 803,34 = 9.623,0089 → 9.623,01.
        self.assertEqual(move._mf_company_unit_price(second), 9623.01)

    # ---- Líneas -----------------------------------------------------------

    def test_usd_invoice_excluded_tax_sends_company_base(self):
        """5 × $ 2,32 a 803,34: la MF imprime 5 × 1.863,75 y el asiento vale
        lo mismo, Bs 9.318,75 (antes 9.318,74 y un `q-` de 0,01)."""
        move = self._invoice(self.usd, [(5, 2.32, self.tax_excluded, 0)])
        line = move.invoice_line_ids
        self.assertAlmostEqual(abs(line.balance), 9318.75, places=2)
        (payload,) = move._mf_build_invoice_lines()
        self.assertEqual(payload["price_unit"], 1863.75)
        self.assertNotIn("discount_amount", payload)
        self.assertEqual(payload["quantity"], 5)
        self.assertEqual(payload["tax"], 1)

    def test_usd_invoice_included_tax_sends_company_total(self):
        """IVA incluido (MF con tasa incluida): va el total con IVA, no la base."""
        move = self._invoice(self.usd, [(1, 12.45, self.tax_included, 0)])
        total = abs(move.amount_total_signed)
        self.assertAlmostEqual(total, 10001.58, places=2)
        (payload,) = move._mf_build_invoice_lines()
        self.assertEqual(payload["price_unit"], total)
        self.assertNotIn("discount_amount", payload)

    def test_usd_invoice_included_tax_lines_add_up_to_the_total(self):
        move = self._invoice(
            self.usd,
            [(3, 1.13, self.tax_included, 0), (7, 0.37, self.tax_included, 0)],
        )
        amount = sum(
            round(vals["price_unit"] * vals["quantity"], 2) - vals.get("discount_amount", 0.0)
            for vals in move._mf_build_invoice_lines()
        )
        self.assertAlmostEqual(amount, abs(move.amount_total_signed), places=2)

    def test_usd_invoice_included_tax_with_exempt_line_matches_the_entry(self):
        # Con IVA incluido los ítems suman el total de la factura en Bs y el
        # exento se imprime por su base exacta, sin mover redondeos entre
        # líneas: cada ítem es unitario en Bs × cantidad, como el asiento.
        move = self._invoice(
            self.usd,
            [
                (5, 2.32, self.tax_included, 0),
                (3, 12.95, self.tax_included, 0),
                (1.5, 7.49, self.tax_included, 0),
                (2, 4.15, self.tax_exempt, 0),
            ],
        )
        payload = move._mf_build_invoice_lines()
        amount = sum(
            float_round(vals["price_unit"] * vals["quantity"], precision_digits=2) - vals.get("discount_amount", 0.0)
            for vals in payload
        )
        self.assertAlmostEqual(amount, abs(move.amount_total_signed), places=2)
        exempt = payload[-1]
        exempt_line = move.invoice_line_ids.filtered(lambda line: line.tax_ids == self.tax_exempt)
        self.assertAlmostEqual(
            float_round(exempt["price_unit"] * exempt["quantity"], precision_digits=2) - exempt.get("discount_amount", 0.0),
            abs(exempt_line.balance),
            places=2,
        )

    def test_usd_invoice_discount_is_not_applied_twice(self):
        move = self._invoice(self.usd, [(2, 10.0, self.tax_excluded, 50)])
        (payload,) = move._mf_build_invoice_lines()
        # 2 × $ 10 − 50 % = $ 10 → Bs 8.033,40.
        self.assertEqual(payload["price_unit"], 4016.7)
        self.assertNotIn("discount_amount", payload)

    def test_company_currency_invoice_is_unchanged(self):
        move = self._invoice(self.vef, [(5, 1863.75, self.tax_excluded, 0)])
        (payload,) = move._mf_build_invoice_lines()
        self.assertEqual(payload["price_unit"], 1863.75)
        self.assertNotIn("discount_amount", payload)

    def test_company_in_other_currency_keeps_foreign_price(self):
        # Una compañía en USD ya manda Bs por foreign_price (su moneda alterna):
        # ni sus facturas en Bs ni las de otra moneda se convierten a la moneda
        # de la compañía, que mandaría dólares a la máquina fiscal.
        company = self.env["res.company"].create({"name": "MF USD", "currency_id": self.usd.id})
        for currency in (self.vef, self.usd):
            move = self.env["account.move"].new(
                {"move_type": "out_invoice", "company_id": company.id, "currency_id": currency.id}
            )
            self.assertFalse(move._mf_in_other_currency(), currency.name)
        usd_invoice = self.env["account.move"].new(
            {"move_type": "out_invoice", "company_id": self.company.id, "currency_id": self.usd.id}
        )
        self.assertTrue(usd_invoice._mf_in_other_currency())

    # ---- Pagos ------------------------------------------------------------

    def _igtf_journal(self, charges=True):
        """El diario en divisas cobra IGTF en Odoo (l10n_ve_igtf no está en
        las dependencias): se simula su respuesta, 3 %."""
        AccountMove = type(self.env["account.move"])
        return (
            patch.object(AccountMove, "_mf_journal_charges_igtf", return_value=charges),
            patch.object(AccountMove, "_mf_igtf_rate", return_value=3.0),
        )

    def test_usd_invoice_payment_in_company_currency(self):
        move = self._invoice(self.usd, [(5, 2.32, self.tax_excluded, 0)])
        self._pay(move, self.bank_usd)
        charges, rate = self._igtf_journal()
        with charges, rate:
            payments = move._mf_build_payment_lines()
        total = abs(move.amount_total_signed)
        self.assertEqual(len(payments), 1)
        self.assertEqual(payments[0]["payment_method"], "20")
        # La máquina cobra 3 % de IGTF sobre el pago en divisas: va sumado.
        self.assertAlmostEqual(payments[0]["amount"], round(total * 1.03, 2), places=2)

    def test_foreign_code_payment_without_igtf_is_not_printed(self):
        # La máquina cobraría un IGTF que el pago no cobró.
        move = self._invoice(self.usd, [(5, 2.32, self.tax_excluded, 0)])
        self._pay(move, self.bank_usd)
        charges, rate = self._igtf_journal(charges=False)
        with charges, rate, self.assertRaises(ValidationError):
            move._mf_build_payment_lines()

    def test_national_payments_first_and_the_last_foreign_carries_the_igtf(self):
        move = self._invoice(self.usd, [(5, 2.32, self.tax_excluded, 0)])
        self._pay(move, self.bank_usd, amount=6.0)
        self._pay(move, self.bank_vef)
        charges, rate = self._igtf_journal()
        with charges, rate:
            payments = move._mf_build_payment_lines()
        self.assertEqual([p["payment_method"] for p in payments], ["01", "20"])
        foreign = abs(move.amount_total_signed) - payments[0]["amount"]
        self.assertAlmostEqual(payments[1]["amount"], round(foreign * 1.03, 2), places=2)

    def test_partial_payment_sends_the_residual_as_cash(self):
        # Sin el saldo la máquina no cierra el documento.
        move = self._invoice(self.usd, [(5, 2.32, self.tax_excluded, 0)])
        self._pay(move, self.bank_vef, amount=1000.0, currency=self.vef)
        payments = move._mf_build_payment_lines()
        self.assertEqual([p["payment_method"] for p in payments], ["01", "01"])
        self.assertAlmostEqual(payments[0]["amount"], 1000.0, places=2)
        self.assertAlmostEqual(
            sum(p["amount"] for p in payments), abs(move.amount_total_signed), places=2
        )

    # ---- Pago directo en divisas (Tally 1140) ------------------------------

    def _other_company_currency(self):
        """Compañía cuya moneda no es el Bs.: la rama de `_mf_vef`."""
        return patch.object(
            type(self.env["account.move"]), "_mf_vef", return_value=self.env["res.currency"]
        )

    def test_direct_close_with_a_foreign_payment(self):
        move = self._invoice(self.usd, [(5, 2.32, self.tax_excluded, 0)])
        self.assertFalse(move._mf_close_with_direct_payment())
        self._pay(move, self.bank_usd)
        charges, rate = self._igtf_journal()
        with charges, rate:
            payload = move.check_print_out_invoice()
        self.assertTrue(payload["close_with_direct_payment"])

    def test_no_direct_close_with_national_payments(self):
        move = self._invoice(self.usd, [(5, 2.32, self.tax_excluded, 0)])
        self._pay(move, self.bank_vef)
        self.assertFalse(move.check_print_out_invoice()["close_with_direct_payment"])

    def test_direct_close_in_a_company_in_other_currency(self):
        """Sin el Bs. como moneda de la compañía nadie separa el saldo ni
        revisa el diario: solo pagada completa y con diario IGTF."""
        paid = self._invoice(self.usd, [(5, 2.32, self.tax_excluded, 0)])
        self._pay(paid, self.bank_usd)
        partial = self._invoice(self.usd, [(5, 2.32, self.tax_excluded, 0)])
        self._pay(partial, self.bank_usd, amount=6.0)
        charges, rate = self._igtf_journal()
        with self._other_company_currency(), charges, rate:
            self.assertTrue(paid._mf_close_with_direct_payment())
            self.assertFalse(partial._mf_close_with_direct_payment())
        charges, rate = self._igtf_journal(charges=False)
        with self._other_company_currency(), charges, rate:
            self.assertFalse(paid._mf_close_with_direct_payment())

    # ---- Saldo sin pagar ---------------------------------------------------

    def test_block_prints_only_paid_documents(self):
        self.company.mf_unpaid_balance = "block"
        unpaid = self._invoice(self.usd, [(5, 2.32, self.tax_excluded, 0)])
        with self.assertRaisesRegex(ValidationError, "not fully paid"):
            unpaid.check_print_out_invoice()
        partial = self._invoice(self.usd, [(5, 2.32, self.tax_excluded, 0)])
        self._pay(partial, self.bank_vef, amount=1000.0, currency=self.vef)
        with self.assertRaisesRegex(ValidationError, "not fully paid"):
            partial.check_print_out_invoice()
        # A crédito: con «no imprimir hasta que esté pagada» se imprime ya pagada.
        paid = self._invoice(self.usd, [(5, 2.32, self.tax_excluded, 0)])
        paid.is_credit = True
        self._pay(paid, self.bank_vef)
        payload = paid.check_print_out_invoice()
        self.assertEqual([p["payment_method"] for p in payload["payment_lines"]], ["01"])

    def test_usd_invoice_without_payments(self):
        move = self._invoice(self.usd, [(1, 1.0, self.tax_excluded, 0)])
        self.assertEqual(move._mf_build_payment_lines(), [{"amount": 0, "payment_method": "01"}])
