"""Foreign-currency advance applied to a bolivar invoice (TA-88006, D02 and D03 of the matrix).

The widget proposes the advance entry's value and the cross takes it: the Bs. invoice closes
with its exact Bs., the advance is consumed in full (its currency at ITS rate) and the rounding cents
go to the rounding account, not to ND/NC nor to the exchange difference on the advance account.
Also: the exchange entry of a purchase carries the invoice date, not today's.
"""
from datetime import timedelta

from odoo.tests import tagged

from . import test_igtf_rounding_account as _ra

_Base = _ra.TestIgtfRoundingAccount


@tagged("post_install", "-at_install", "l10n_ve_igtf_advance_bs_invoice")
class TestIgtfAdvanceBsInvoice(_Base):

    # Only the fixtures are inherited, not the rounding tests.
    for _n in dir(_Base):
        if _n.startswith("test_"):
            locals()[_n] = None
    del _n

    def _receivable_exchange_balance(self, invoice):
        exch, notes = self._notes_and_exchange(invoice)
        lines = exch.line_ids.filtered(lambda l: l.account_type in ("asset_receivable", "liability_payable"))
        return round(sum(lines.mapped("balance")), 2), notes

    def test_01_foreign_advance_other_date_closes_bs_invoice_exactly(self):
        """USD 116,87 advance of day 0 (855,6625) and EUR 102,81 advance of day 0 applied to a
        Bs. 100.000 invoice of day 3 (857,0058): the cross takes the widget value (the currency at the
        invoice rate), but the USD rounded to cents must not come back to Bs. with extra
        cents: the invoice is left paid with its exact Bs. and no ND or NC appears for those cents."""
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

    def test_03_partially_used_foreign_advance_shows_what_it_applies(self):
        """Ticket 16464: an advance already used in part offers its booked Bs., with the same rate or another
        one on the invoice date, and the cross takes exactly that amount."""
        for side in ("ven", "com"):
            for date in (self.d_invoice, self.d_pay1):
                with self.subTest(side=side, invoice_date=date), self.env.cr.savepoint():
                    advance = self._advance(side, "USD", self.currency_usd, self.d_invoice, 133.17)
                    self._apply_advance(self._invoice_bs(side, 3410.94, date), advance)
                    line = advance.move_id.line_ids.filtered(lambda l: l.account_id.is_advance_account)
                    booked = abs(line.amount_residual)
                    invoice = self._invoice_bs(side, 197557.71, date)
                    widget = invoice.invoice_outstanding_credits_debits_widget_advance_payment
                    shown = next(c["amount"] for c in widget["content"] if c["id"] == line.id)
                    before = invoice.amount_residual
                    self._apply_advance(invoice, advance)
                    invoice = self.env["account.move"].browse(invoice.id)
                    self.assertAlmostEqual(shown, booked, 2)
                    self.assertAlmostEqual(before - invoice.amount_residual, booked, 2)
                    line = self.env["account.move.line"].browse(line.id)
                    self.assertAlmostEqual(line.amount_residual, 0.0, 2)
                    self.assertAlmostEqual(line.amount_residual_currency, 0.0, 2)

    def test_02_purchase_exchange_entry_follows_native_date(self):
        """USD 500 advance of a past month (855,6625) to a USD vendor bill three days
        later (857,0058): the exchange entry (Bs. 671,65) carries the date the native
        entry computes (`journal.accounting_date`), the one core would give without
        l10n_ve_exchange_difference: this module does not replace it."""
        advance_date = self.payment_date - timedelta(days=70)
        bill_date = advance_date + timedelta(days=3)
        for date, rate in ((advance_date, 855.6625), (bill_date, 857.0058)):
            self._set_rate(self.currency_usd, date, rate)
            self._set_rate(self.currency_eur, date, 972.648677)
        # The exchange entries of the cross can land at the end of the bill's month (it depends on today's
        # date) and the rate is looked up only for the exact date: every day up to that end inherits
        # the bill's rate.
        month_end = (bill_date.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        day = bill_date
        while day < month_end:
            day += timedelta(days=1)
            self._set_rate(self.currency_usd, day, 857.0058)
            self._set_rate(self.currency_eur, day, 972.648677)
        advance = self._advance("com", "USD", self.currency_usd, advance_date, 500.0)
        invoice = self._invoice("com", self.currency_usd, date=bill_date)
        self._apply_advance(invoice, advance)
        invoice = self.env["account.move"].browse(invoice.id)
        exch, _notes = self._notes_and_exchange(invoice)
        self.assertTrue(exch, "debe existir el asiento de diferencia")
        journal = exch[:1].journal_id
        # core dates the entry from the latest accounting date of the two lines (the bill's
        # accounting date can be another than its invoice date: here the month end)
        native_date = journal.with_context(move_date=max(advance_date, invoice.date)).accounting_date
        self.assertEqual(set(exch.mapped("date")), {native_date}, "con la fecha que calcula el nativo")
