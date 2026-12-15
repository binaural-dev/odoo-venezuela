"""Unreconcile and reapply payments and advances with IGTF (TA-88006).

When unreconciling a payment with IGTF the module deletes the IGTF line, moves its amount to the advance and
the IGTF is recomputed when reapplying it. These tests go through the cycle as the
user does (payment wizard, the invoice's unreconcile button and advances widget):

* full payment, partial, and applied to another invoice;
* advance with IGTF applied to an invoice of another date (another rate).
"""
from unittest.mock import patch

from odoo.tests import tagged

from . import test_igtf_principal_matrix as _pm
from .form_helpers import disable_inherited_tests

_Base = _pm.TestIgtfPrincipalMatrix


@tagged("post_install", "-at_install", "l10n_ve_igtf_unreconcile_reapply")
@disable_inherited_tests
class TestIgtfUnreconcileReapply(_Base):


    def _unreconcile(self, invoice):
        """Unreconciles all the payments of the invoice from its button, as on screen."""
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
        """Full payment with IGTF on the same day: on unreconciling, the invoice goes back to unpaid without
        IGTF base and the payment becomes an advance; on reapplying it is settled again with the same IGTF."""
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
        """Partial payment of 400 with IGTF of 12: on reapplying, the invoice owes 600 again with base 400
        and, when paying the rest, the total IGTF is exactly 3 % of the invoice."""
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
        """The unreconciled payment of an invoice is applied to another: the other is settled and the first stays
        unpaid, with no IGTF base."""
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
        """USD 1.030 advance with IGTF of day 0 (855,6625) applied to a USD 1.000 invoice of day 3
        (857,0058): the IGTF is USD 30, the cross balances, the invoice is settled and the legitimate
        rate difference (USD 1.000 x 1,3433) remains as exchange difference, not as rounding."""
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

    def test_05_advance_flagged_not_to_apply_igtf(self):
        """An advance flagged "do not apply IGTF" (`_igtf_is_skipped`, extended by
        binaural_operative_igtf) creates no IGTF when it is applied to an invoice: the cross
        consumes only the principal."""
        payment_model = type(self.env["account.payment"])
        for side in ("ven", "com"):
            with self.subTest(side=side), self.env.cr.savepoint():
                advance = self._advance(side, "USD-IGTF", self.currency_usd, self.d_invoice, 1000.0)
                invoice = self._invoice(side, self.currency_usd, date=self.d_invoice)
                with patch.object(payment_model, "_igtf_is_skipped", lambda payment: True):
                    self._apply_advance(invoice, advance)
                cross = self._cross_moves(advance)
                self.assertEqual(len(cross), 1)
                self.assertFalse(self._igtf_of(cross), "no IGTF line when the payment skips it")
                self.assertIn(invoice.payment_state, ("paid", "in_payment"))
                self.assertAlmostEqual(invoice.amount_residual, 0.0, 2)
