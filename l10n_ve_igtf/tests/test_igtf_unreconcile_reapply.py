"""Desconciliar y volver a aplicar pagos y anticipos con IGTF (TA-88006).

Al desconciliar un pago con IGTF el módulo borra la línea de IGTF, pasa su monto al anticipo y
el IGTF se recalcula al volver a aplicarlo. Estas pruebas recorren el ciclo como lo hace el
usuario (asistente de pago, botón de desconciliar de la factura y widget de anticipos):

* pago total, parcial, y aplicado a otra factura;
* anticipo con IGTF aplicado a una factura de otra fecha (otra tasa).
"""
from odoo.tests import tagged

from . import test_igtf_principal_matrix as _pm

_Base = _pm.TestIgtfPrincipalMatrix


@tagged("post_install", "-at_install", "l10n_ve_igtf_unreconcile_reapply")
class TestIgtfUnreconcileReapply(_Base):

    # Solo se heredan las fixtures, no las pruebas de la matriz.
    for _n in dir(_Base):
        if _n.startswith("test_"):
            locals()[_n] = None
    del _n

    def _unreconcile(self, invoice):
        """Desconcilia todos los pagos de la factura desde su botón, como en pantalla."""
        line = invoice.line_ids.filtered(lambda l: l.account_type in ("asset_receivable", "liability_payable"))
        for partial in (line.matched_debit_ids | line.matched_credit_ids):
            invoice.with_context({}).js_remove_outstanding_partial(partial.id)
        return self.env["account.move"].browse(invoice.id)

    def _igtf_of(self, move):
        accounts = self.company.customer_account_igtf_id | self.company.supplier_account_igtf_id
        return move.line_ids.filtered(lambda l: l.account_id in accounts)

    def _advance_line(self, payment):
        return payment.move_id.line_ids.filtered(lambda l: l.account_id.is_advance_account)

    def _cross_moves(self, payment):
        return self.env["account.move"].search([("origin_payment_advanced_payment_id", "=", payment.id)])

    def test_01_total_payment_unreconcile_and_reapply(self):
        """Pago total con IGTF el mismo día: al desconciliar la factura vuelve a quedar por pagar sin
        base de IGTF y el pago pasa a anticipo; al reaplicarlo se salda otra vez con el mismo IGTF."""
        for side in ("ven", "com"):
            with self.subTest(side=side), self.env.cr.savepoint():
                invoice = self._invoice(side, self.currency_usd, date=self.d_pay1)
                pay, _p, _w = self._pay(invoice, "USD-IGTF", self.currency_usd, self.d_pay1, principal=1000.0)
                self._assert_igtf_state(invoice, ("paid", "in_payment"), 1000.0, "pago")
                invoice = self._unreconcile(invoice)
                self._assert_igtf_state(invoice, "not_paid", 0.0, "desconciliada")
                self.assertEqual(pay.move_id.state, "posted")
                self.assertFalse(self._igtf_of(pay.move_id), "el IGTF se borra del pago al desconciliar")
                self.assertTrue(self._advance_line(pay), "el pago queda como anticipo")
                self._apply_advance(invoice, pay)
                self._assert_igtf_state(invoice, ("paid", "in_payment"), 1000.0, "reaplicada")
                cross = self._cross_moves(pay)
                self.assertEqual(len(cross), 1)
                self.assertAlmostEqual(abs(self._igtf_of(cross).amount_currency), 30.0, 2, "IGTF = 3 % de 1.000")
                self.assertAlmostEqual(sum(cross.line_ids.mapped("balance")), 0.0, 2)

    def test_02_partial_payment_unreconcile_and_reapply(self):
        """Pago parcial de 400 con IGTF de 12: al reaplicarlo la factura vuelve a deber 600 con base 400
        y, al pagar el resto, el IGTF total es exactamente el 3 % de la factura."""
        for side in ("ven", "com"):
            with self.subTest(side=side), self.env.cr.savepoint():
                invoice = self._invoice(side, self.currency_usd, date=self.d_pay1)
                pay, _p, _w = self._pay(invoice, "USD-IGTF", self.currency_usd, self.d_pay1, principal=400.0)
                self._assert_igtf_state(invoice, "partial", 400.0, "pago parcial")
                invoice = self._unreconcile(invoice)
                self._assert_igtf_state(invoice, "not_paid", 0.0, "desconciliada")
                self._apply_advance(invoice, pay)
                self._assert_igtf_state(invoice, "partial", 400.0, "reaplicada")
                self.assertAlmostEqual(invoice.amount_residual, 600.0, 2)
                self.assertAlmostEqual(abs(self._igtf_of(self._cross_moves(pay)).amount_currency), 12.0, 2)
                pay2, _p, _w = self._pay(invoice, "USD-IGTF", self.currency_usd, self.d_pay1)
                self._assert_igtf_state(invoice, ("paid", "in_payment"), 1000.0, "resto")
                self.assertAlmostEqual(abs(self._igtf_of(pay2.move_id).amount_currency), 18.0, 2,
                                       "el IGTF del resto completa el 3 % de la factura")

    def test_03_apply_to_another_invoice(self):
        """El pago desconciliado de una factura se aplica a otra: la otra se salda y la primera sigue
        por pagar, sin base de IGTF."""
        for side in ("ven", "com"):
            with self.subTest(side=side), self.env.cr.savepoint():
                first = self._invoice(side, self.currency_usd, date=self.d_pay1)
                second = self._invoice(side, self.currency_usd, date=self.d_pay1)
                pay, _p, _w = self._pay(first, "USD-IGTF", self.currency_usd, self.d_pay1, principal=1000.0)
                first = self._unreconcile(first)
                self._apply_advance(second, pay)
                self._assert_igtf_state(second, ("paid", "in_payment"), 1000.0, "otra factura")
                self._assert_igtf_state(first, "not_paid", 0.0, "primera")
                self.assertAlmostEqual(first.amount_residual, 1000.0, 2)

    def test_04_advance_with_igtf_other_date(self):
        """Anticipo de USD 1.030 con IGTF del día 0 (855,6625) aplicado a una factura de USD 1.000 del día 3
        (857,0058): el IGTF son USD 30, el cruce cuadra, la factura se salda y la diferencia de tasa
        legítima (USD 1.000 x 1,3433) queda como diferencial, no como redondeo."""
        for side in ("ven", "com"):
            with self.subTest(side=side), self.env.cr.savepoint():
                advance = self._advance(side, "USD-IGTF", self.currency_usd, self.d_invoice, 1030.0)
                invoice = self._invoice(side, self.currency_usd, date=self.d_pay1)
                self._apply_advance(invoice, advance)
                self._assert_igtf_state(invoice, ("paid", "in_payment"), 1000.0, "anticipo con IGTF")
                cross = self._cross_moves(advance)
                self.assertEqual(len(cross), 1)
                self.assertAlmostEqual(abs(self._igtf_of(cross).amount_currency), 30.0, 2, "IGTF = 3 % de 1.000")
                self.assertAlmostEqual(sum(cross.line_ids.mapped("balance")), 0.0, 2)
                exch, notes = self._notes_and_exchange(invoice)
                self.assertTrue(exch or notes, "la diferencia de tasa sale como diferencial")
                self.assertAlmostEqual(self._advance_accounts_balance(), 0.0, delta=0.02,
                                       msg="la cuenta de anticipo cierra en cero")
