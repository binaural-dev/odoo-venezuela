"""Anticipo en divisa aplicado a una factura en bolívares (TA-88006, D02 y D03 de la matriz).

El widget propone el valor del asiento del anticipo y el cruce lo toma: la factura en Bs. se cierra
con sus Bs. exactos, el anticipo se consume completo (su divisa a SU tasa) y los centavos de redondeo
van a la cuenta de redondeo, no a ND/NC ni al diferencial sobre la cuenta de anticipos.
También: el asiento de diferencia de una compra lleva la fecha de la factura, no la de hoy.
"""
from datetime import timedelta

from odoo.tests import tagged

from . import test_igtf_rounding_account as _ra

_Base = _ra.TestIgtfRoundingAccount


@tagged("post_install", "-at_install", "l10n_ve_igtf_advance_bs_invoice")
class TestIgtfAdvanceBsInvoice(_Base):

    # Solo se heredan las fixtures, no las pruebas de redondeo.
    for _n in dir(_Base):
        if _n.startswith("test_"):
            locals()[_n] = None
    del _n

    def _receivable_exchange_balance(self, invoice):
        exch, notes = self._notes_and_exchange(invoice)
        lines = exch.line_ids.filtered(lambda l: l.account_type in ("asset_receivable", "liability_payable"))
        return round(sum(lines.mapped("balance")), 2), notes

    def test_01_foreign_advance_other_date_closes_bs_invoice_exactly(self):
        """Anticipo USD 116,87 del día 0 (855,6625) y anticipo EUR 102,81 del día 0 aplicados a una
        factura de Bs. 100.000 del día 3 (857,0058): el cruce toma el valor del widget (la divisa a la
        tasa de la factura), pero los USD redondeados a centavos no deben volver a Bs. con centavos
        de más: la factura queda pagada con sus Bs. exactos y no sale ND ni NC por esos centavos."""
        for side in ("ven", "com"):
            for key, currency, amount in (("USD", self.currency_usd, 116.87), ("EUR", self.currency_eur, 102.81)):
                with self.subTest(side=side, moneda=currency.name), self.env.cr.savepoint():
                    self._enable_rounding_accounts()
                    advance = self._advance(side, key, currency, self.d_invoice, amount)
                    invoice = self._invoice_bs(side, 100000.0, self.d_pay1)
                    self._apply_advance(invoice, advance)
                    invoice = self.env["account.move"].browse(invoice.id)
                    self.assertIn(invoice.payment_state, ("paid", "in_payment"))
                    cross = self._cross_of(advance)
                    counterpart = cross.line_ids.filtered(
                        lambda l: l.account_type in ("asset_receivable", "liability_payable"))
                    self.assertAlmostEqual(abs(counterpart.balance), 100000.0, 2, "la factura queda exacta")
                    balance, notes = self._receivable_exchange_balance(invoice)
                    self.assertFalse(notes, "los centavos no generan ND ni NC")
                    cross_adv = cross.line_ids.filtered(lambda l: l.account_id.is_advance_account)
                    self.assertAlmostEqual(
                        abs(cross_adv.amount_currency), amount, 2,
                        "el cruce consume la divisa del anticipo a su valor (no la recalcula a la tasa de la factura)")
                    adv_move_line = advance.move_id.line_ids.filtered(lambda l: l.account_id.is_advance_account)
                    exch_on_advance = self.env["account.move.line"].search([
                        ("account_id", "=", adv_move_line.account_id.id),
                        ("move_id.journal_id", "=", self.env.company.currency_exchange_journal_id.id),
                        ("move_id.id", "in", adv_move_line.matched_debit_ids.debit_move_id.move_id.ids
                         + adv_move_line.matched_credit_ids.credit_move_id.move_id.ids),
                    ])
                    self.assertFalse(exch_on_advance, "el anticipo no queda con diferencial cambiario")
                    self.assertAlmostEqual(balance, 0.0, 2, "sin diferencial en Bs. sobre la factura")

    def test_02_purchase_exchange_entry_keeps_invoice_date(self):
        """Anticipo en USD 500 de un mes pasado (855,6625) a una factura de proveedor en USD tres días
        después (857,0058): el asiento de diferencia (Bs. 671,65) lleva la fecha de la factura. La
        fecha contable de una factura de proveedor puede ser otra (la del período abierto), y el
        asiento no debe seguirla."""
        advance_date = self.payment_date - timedelta(days=70)
        bill_date = advance_date + timedelta(days=3)
        for date, rate in ((advance_date, 855.6625), (bill_date, 857.0058)):
            self._set_rate(self.currency_usd, date, rate)
            self._set_rate(self.currency_eur, date, 972.648677)
        advance = self._advance("com", "USD", self.currency_usd, advance_date, 500.0)
        invoice = self._invoice("com", self.currency_usd, date=bill_date)
        self._apply_advance(invoice, advance)
        invoice = self.env["account.move"].browse(invoice.id)
        exch, _notes = self._notes_and_exchange(invoice)
        self.assertTrue(exch, "debe existir el asiento de diferencia")
        self.assertEqual(set(exch.mapped("date")), {bill_date}, "con la fecha de la factura")
