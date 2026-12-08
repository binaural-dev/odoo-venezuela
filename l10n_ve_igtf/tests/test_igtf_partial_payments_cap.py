from datetime import timedelta

from odoo.tests import Form, tagged

from . import test_igtf_same_date_payment_balance as _same_date
from .form_helpers import disable_inherited_tests, set_payment_amount

# Referenced by module (the class is not imported) so the test loader
# does not pick it up from this file too and run it twice.
_Fixtures = _same_date.TestIgtfSameDatePaymentBalance


@tagged("post_install", "-at_install", "l10n_ve_igtf_partial_cap")
@disable_inherited_tests
class TestIgtfPartialPaymentsCap(_Fixtures):
    """IGTF cap of a foreign-currency invoice with partial payments (with `Form`)."""


    def _open(self, invoice, journal_key, currency, amount=None):
        with Form.from_action(self.env, invoice.action_register_payment()) as form:
            form.journal_id = self.journals[journal_key]
            form.save()
            form.currency_id = currency
            form.save()
            form.payment_date = self.payment_date
            form.save()
            proposed = (form.amount, form.igtf_to_show)
            if amount is not None:
                set_payment_amount(form, amount)
                form.save()
        return form.record, proposed

    def _set_rates(self, invoice_date):
        self._set_rate(self.currency_usd, invoice_date, 855.6625)
        self._set_rate(self.currency_usd, self.payment_date, 857.0058)
        self._set_rate(self.currency_eur, invoice_date, 976.900911)
        self._set_rate(self.currency_eur, self.payment_date, 978.1)

    def test_foreign_invoice_cap_does_not_mix_units(self):
        """`igtf_top_aply` and `alter_bi_igtf` are in Bs.; the IGTF of a
        USD invoice is not clipped against that residual (it could end up
        negative if what was collected in Bs. exceeded the cap because of
        rate differences)."""
        self._set_rates(self.payment_date - timedelta(days=3))
        invoice = self._document(
            "ven", self.currency_usd, "incl", invoice_date=self.payment_date - timedelta(days=3),
        )
        wizard, _proposed = self._open(invoice, "USD-IGTF", self.currency_usd, 412.0)
        wizard._create_payments()
        invoice.invalidate_recordset()
        # collected in Bs. slightly above the cap in Bs. (other rates)
        invoice.alter_bi_igtf = invoice.igtf_top_aply + 5.0
        igtf = self.env["l10n_ve_igtf.utils"].calculate_igtf_for_payment(
            invoice, 600.0, self.currency_usd, self.payment_date,
        )
        self.assertAlmostEqual(igtf, 18.0, places=2)

    def test_grouped_invoices_igtf_is_not_duplicated(self):
        """Two invoices paid together: the IGTF of a partial principal is 3 % of that principal
        shared out among them in order (18,00 of 600,00), not 3 % of it once per invoice
        (36,00); and the whole debt of both gives their full IGTF (60,00)."""
        for side in ("ven", "com"):
            with self.subTest(side=side), self.env.cr.savepoint():
                first = self._document(side, self.currency_usd, "incl")
                second = self._document(side, self.currency_usd, "incl")
                with Form.from_action(self.env, (first | second).action_register_payment()) as form:
                    form.journal_id = self.journals["USD-IGTF"]
                    form.save()
                    form.currency_id = self.currency_usd
                    form.save()
                    form.payment_date = self.payment_date
                    form.save()
                wizard = form.record
                self.assertAlmostEqual(wizard.igtf_amount, 60.0, places=2)
                self.assertAlmostEqual(wizard._igtf_for_principal(600.0), 18.0, places=2)
                self.assertAlmostEqual(wizard._igtf_for_principal(1500.0), 45.0, places=2)

    def test_payment_one_cent_short_of_the_invoice_stays_partial(self):
        """USD 999,99 paid the same day to a USD 1.000,00 invoice, in the same currency: the
        residual is exact, so the cent is an underpayment. The invoice stays partial with
        USD 0,01 open and no exchange note or entry is created."""
        for side in ("ven", "com"):
            with self.subTest(side=side), self.env.cr.savepoint():
                invoice = self._document(side, self.currency_usd, "incl")
                self._pay(invoice, "USD", self.currency_usd, amount=999.99)
                self.assertEqual(invoice.payment_state, "partial")
                self.assertAlmostEqual(invoice.amount_residual, 0.01, places=2)
                exch, notes = self._notes_and_exchange(invoice)
                self.assertFalse(exch, "a cent short is an underpayment, not an exchange difference")
                self.assertFalse(notes)

    def test_grouped_payment_end_to_end_igtf_matches(self):
        """Two invoices paid in one grouped payment created by the wizard: both close and the
        IGTF recorded in the journal entries is exactly 3 % of the two invoices (60,00)."""
        for side in ("ven", "com"):
            with self.subTest(side=side), self.env.cr.savepoint():
                first = self._document(side, self.currency_usd, "incl")
                second = self._document(side, self.currency_usd, "incl")
                with Form.from_action(self.env, (first | second).action_register_payment()) as form:
                    form.journal_id = self.journals["USD-IGTF"]
                    form.save()
                    form.currency_id = self.currency_usd
                    form.save()
                    form.payment_date = self.payment_date
                    form.save()
                payments = form.record._create_payments()
                for invoice in (first, second):
                    self.assertIn(invoice.payment_state, ("paid", "in_payment"))
                accounts = self.company.customer_account_igtf_id | self.company.supplier_account_igtf_id
                igtf = payments.move_id.line_ids.filtered(lambda l: l.account_id in accounts)
                self.assertAlmostEqual(abs(sum(igtf.mapped("amount_currency"))), 60.0, places=2)
                self.assertAlmostEqual(first.alter_bi_igtf + second.alter_bi_igtf,
                                       abs(sum(igtf.mapped("balance"))), delta=0.02)
