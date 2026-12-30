import logging
from datetime import timedelta

from odoo import Command
from odoo.tests import Form, tagged

from odoo.addons.l10n_ve_accountant.tests.test_indexed_payments import TestIndexedPayments
from .form_helpers import fill_control_number, set_payment_amount

_logger = logging.getLogger(__name__)

USD_RATE = 855.6625
EUR_RATE = 976.900911
# With 16 % VAT excluded the line is 862,07 (+ VAT = USD 1.000,00: the rounded
# base of case VEN-E01); with VAT included the price is 1.000.
PRICE = {"excl": 862.07, "incl": 1000.0}
PRICE_VEF = {"excl": 100000.0, "incl": 116000.0}
ROUNDING_METHODS = ("round_per_line", "round_globally")


@tagged("post_install", "-at_install", "l10n_ve_igtf_same_date_balance")
class TestIgtfSameDatePaymentBalance(TestIndexedPayments):
    """Wizard payments made on the SAME day as the invoice.

    With invoice and payment on the same date the Bs. of the payment must be those
    of the invoice: if the payment covers the debt (in full, or with a minimal
    difference reconciled against a write-off account, or the last of several
    payments) the invoice is left paid and NO exchange note or entry
    is created. Invoices and payments in Bs., USD and EUR are covered, with and without IGTF,
    with and without write-off, on sales and purchases. Everything is operated with ``Form``
    (invoice, line and wizard).

    The problem was detected in the exchange difference case matrix
    (COM-E01 / VEN-E01 and the VAT cases): it depends on how taxes are
    computed, so the matrix is repeated with per-line and global rounding
    and with VAT included and excluded. It is also checked that with different dates
    (A04, A05 of the matrix) the real exchange difference is still generated.
    """

    def setUp(self):
        super().setUp()
        self.company.igtf_percentage = 3.0
        self.company.taxpayer_type = "special"
        self.invoice_date = self.payment_date
        self._set_rate(self.currency_usd, self.payment_date, USD_RATE)
        self._set_rate(self.currency_eur, self.payment_date, EUR_RATE)

        mk = self.env["account.account"].create
        self.account_payable = mk({
            "name": "Payable", "code": "210000", "account_type": "liability_payable",
            "company_ids": [(6, 0, [self.company.id])], "reconcile": True,
        })
        self.account_expense = mk({
            "name": "Expense", "code": "500000", "account_type": "expense",
            "company_ids": [(6, 0, [self.company.id])],
        })
        self.account_writeoff = mk({
            "name": "Ajuste de pago", "code": "590000", "account_type": "expense",
            "company_ids": [(6, 0, [self.company.id])],
        })
        igtf_customer = mk({
            "name": "IGTF Customer", "code": "236000", "account_type": "liability_current",
            "company_ids": [(6, 0, [self.company.id])],
        })
        igtf_supplier = mk({
            "name": "IGTF Supplier", "code": "510000", "account_type": "expense",
            "company_ids": [(6, 0, [self.company.id])],
        })
        self.company.write({
            "customer_account_igtf_id": igtf_customer.id,
            "supplier_account_igtf_id": igtf_supplier.id,
        })
        self.partner.write({
            "property_account_payable_id": self.account_payable.id,
            "default_advance_customer_account_id": igtf_customer.id,
            "default_advance_supplier_account_id": igtf_supplier.id,
            "taxpayer_type": "special",
        })
        self.purchase_journal = self.env["account.journal"].sudo().create({
            "name": "Purchase Test", "code": "PRTST", "type": "purchase",
            "company_id": self.company.id, "default_account_id": self.account_expense.id,
        })
        self.products = {}
        for mode, included in (("excl", False), ("incl", True)):
            sale_vat = self._make_vat("sale", included)
            purchase_vat = self._make_vat("purchase", included)
            self.products[mode] = self.env["product.product"].create({
                "name": f"Servicio IVA {mode}", "type": "service", "list_price": 100.0,
                "taxes_id": [(6, 0, [sale_vat.id])],
                "supplier_taxes_id": [(6, 0, [purchase_vat.id])],
            })

        self.journals = {
            "VEF": self._bank("BVEF", self.currency_vef),
            "USD": self._bank("BUSD", self.currency_usd),
            "EUR": self._bank("BEUR", self.currency_eur),
            "USD-IGTF": self._bank("BUSDI", self.currency_usd, is_igtf=True),
            "EUR-IGTF": self._bank("BEURI", self.currency_eur, is_igtf=True),
        }

    # -- fixtures -------------------------------------------------------------

    def _make_vat(self, use, included=False):
        vals = {
            "name": f"IVA 16% {use} {'incl' if included else 'excl'}", "amount": 16.0,
            "amount_type": "percent", "type_tax_use": use, "company_id": self.company.id,
            "tax_group_id": self.test_tax_group.id,
        }
        if included:
            if "price_include_override" in self.env["account.tax"]._fields:
                vals["price_include_override"] = "tax_included"
            else:
                vals["price_include"] = True
        return self.env["account.tax"].create(vals)

    def _bank(self, code, currency, is_igtf=False):
        manual_in = self.env.ref("account.account_payment_method_manual_in")
        manual_out = self.env.ref("account.account_payment_method_manual_out")
        return self.env["account.journal"].sudo().create({
            "name": f"Bank {code}", "type": "bank", "code": code,
            "currency_id": currency.id, "is_igtf": is_igtf,
            "company_id": self.company.id, "default_account_id": self.account_bank.id,
            "inbound_payment_method_line_ids": [Command.create({
                "name": f"In {code}", "payment_method_id": manual_in.id,
                "payment_account_id": self.account_bank.id,
            })],
            "outbound_payment_method_line_ids": [Command.create({
                "name": f"Out {code}", "payment_method_id": manual_out.id,
                "payment_account_id": self.account_bank.id,
            })],
        })

    def _document(self, side, currency, mode="excl", invoice_date=None):
        """Sales/purchase invoice created with Form as on screen: header
        and one product line with 16 % VAT included (price 1.000) or excluded
        (line 862,07; Bs. 100.000 + VAT in Bs.)."""
        sale = side == "ven"
        date = invoice_date or self.invoice_date
        price = (PRICE_VEF if currency == self.currency_vef else PRICE)[mode]
        with Form(self.env["account.move"].with_context(
            default_move_type="out_invoice" if sale else "in_invoice",
        )) as form:
            form.partner_id = self.partner
            form.journal_id = self.sale_journal if sale else self.purchase_journal
            form.invoice_date_display = date
            form.invoice_date = date
            form.currency_id = currency
            if not sale:
                form.ref = f"BILL-{date}"
                fill_control_number(form)
        move = form.save()
        with Form(move) as line_form:
            with line_form.invoice_line_ids.new() as line:
                line.product_id = self.products[mode]
                line.quantity = 1
                line.price_unit = price
        move = line_form.save()
        move.with_context(move_action_post_alert=True).action_post()
        return move

    def _wizard(self, invoice, journal, currency, amount=None, delta=None, writeoff=False):
        """Opens the wizard as on screen: journal, currency, date and, if
        requested, an amount (or the proposal + `delta`) and the reconciled difference."""
        with Form.from_action(self.env, invoice.action_register_payment()) as form:
            form.journal_id = journal
            form.save()
            form.currency_id = currency
            form.save()
            form.payment_date = self.payment_date
            form.save()
            proposed = form.amount
            if amount is not None:
                set_payment_amount(form, amount)
                form.save()
            elif delta:
                set_payment_amount(form, proposed + delta)
                form.save()
            if writeoff:
                form.payment_difference_handling = "reconcile"
                form.writeoff_account_id = self.account_writeoff
                form.save()
        return form.record, proposed

    def _pay(self, invoice, journal_key, cur, **kwargs):
        wizard, proposed = self._wizard(invoice, self.journals[journal_key], cur, **kwargs)
        payments = wizard._create_payments()
        return payments, proposed

    def _notes_and_exchange(self, invoice):
        ar = invoice.line_ids.filtered(
            lambda l: l.account_id.account_type in ("asset_receivable", "liability_payable")
        )
        partials = ar.matched_debit_ids | ar.matched_credit_ids
        exch = partials.mapped("exchange_move_id")
        notes = self.env["account.move"]
        if "l10n_ve_exchange_source_move_id" in self.env["account.move"]._fields:
            notes = self.env["account.move"].search([("l10n_ve_exchange_source_move_id", "=", invoice.id)])
        return exch, notes

    def _check_closed(self, invoice):
        """The invoice is left paid and with no exchange note or entry."""
        self.assertIn(invoice.payment_state, ("paid", "in_payment"), "La factura debe quedar pagada.")
        self.assertTrue(invoice.currency_id.is_zero(invoice.amount_residual_signed) or invoice.company_currency_id.is_zero(invoice.amount_residual),
                        f"Saldo de la factura: {invoice.amount_residual} Bs.")
        exch, notes = self._notes_and_exchange(invoice)
        self.assertFalse(exch, "Asiento de diferencial: %s" % [
            (m.name, m.date, [(l.account_id.code, round(l.debit, 2), round(l.credit, 2),
                               round(l.foreign_debit, 2), round(l.foreign_credit, 2)) for l in m.line_ids])
            for m in exch])
        self.assertFalse(notes, f"ND/NC de diferencial: {[(m.name, m.amount_total) for m in notes]}")

    # -- matrix ---------------------------------------------------------------
    # each case: (id, invoice currency, payment journal, payment currency, mode)
    # mode: full | writeoff | partial2 (first 40 %, then the proposed amount)
    CASES = [
        # without IGTF, full payment
        ("USD>USD", "USD", "USD", "USD", "full"),
        ("USD>Bs", "USD", "VEF", "VEF", "full"),
        ("Bs>USD", "VEF", "USD", "USD", "full"),
        ("USD>EUR", "USD", "EUR", "EUR", "full"),
        ("EUR>USD", "EUR", "USD", "USD", "full"),
        ("EUR>EUR", "EUR", "EUR", "EUR", "full"),
        ("EUR>Bs", "EUR", "VEF", "VEF", "full"),
        # with IGTF, full payment
        ("USD>USD-IGTF", "USD", "USD-IGTF", "USD", "full"),
        ("Bs>USD-IGTF", "VEF", "USD-IGTF", "USD", "full"),
        ("USD>EUR-IGTF", "USD", "EUR-IGTF", "EUR", "full"),
        ("EUR>USD-IGTF", "EUR", "USD-IGTF", "USD", "full"),
        # write-off: minimal difference reconciled against a write-off account
        ("USD>USD w/o", "USD", "USD", "USD", "writeoff"),
        ("USD>Bs w/o", "USD", "VEF", "VEF", "writeoff"),
        ("Bs>USD w/o", "VEF", "USD", "USD", "writeoff"),
        ("USD>EUR w/o", "USD", "EUR", "EUR", "writeoff"),
        ("USD>USD-IGTF w/o", "USD", "USD-IGTF", "USD", "writeoff"),
        ("Bs>USD-IGTF w/o", "VEF", "USD-IGTF", "USD", "writeoff"),
        # two payments on the same day: the last one closes the invoice
        ("USD>USD 2pagos", "USD", "USD", "USD", "partial2"),
        ("USD>Bs 2pagos", "USD", "VEF", "VEF", "partial2"),
        ("Bs>USD 2pagos", "VEF", "USD", "USD", "partial2"),
        ("USD>USD-IGTF 2pagos", "USD", "USD-IGTF", "USD", "partial2"),
    ]
    # minimal difference reconciled in the write-off cases, in the currency
    # of the payment (cents): the payment ends up below the proposed amount.
    WRITEOFF_DELTA = -0.05

    def _run_case(self, side, case, mode):
        cid, inv_cur, journal_key, pay_cur, kind = case
        cur = {"USD": self.currency_usd, "EUR": self.currency_eur, "VEF": self.currency_vef}
        invoice = self._document(side, cur[inv_cur], mode)
        if kind == "full":
            self._pay(invoice, journal_key, cur[pay_cur])
        elif kind == "writeoff":
            self._pay(invoice, journal_key, cur[pay_cur], delta=self.WRITEOFF_DELTA, writeoff=True)
        else:  # partial2
            _wizard, proposed = self._wizard(invoice, self.journals[journal_key], cur[pay_cur])
            first = cur[pay_cur].round(proposed * 0.4)
            self._pay(invoice, journal_key, cur[pay_cur], amount=first)
            self.assertEqual(invoice.payment_state, "partial")
            self._pay(invoice, journal_key, cur[pay_cur])
        self._check_closed(invoice)

    def _run_matrix(self, side, rounding, mode):
        """The whole matrix with one tax rounding method and with VAT
        included (`incl`) or excluded (`excl`); reports each failing case."""
        self.company.tax_calculation_rounding_method = rounding
        failures = []
        for case in self.CASES:
            label = f"{side.upper()} {rounding} {mode} {case[0]}"
            try:
                with self.env.cr.savepoint():
                    self._run_case(side, case, mode)
                _logger.info("ZZRES|%s|OK", label)
            except Exception as exc:  # noqa: BLE001 - each case is reported
                msg = str(exc).replace("\n", " ")[:600]
                _logger.warning("ZZRES|%s|FAIL|%s", label, msg)
                failures.append(f"{label}: {msg}")
        self.assertFalse(failures, "Casos con falla:\n" + "\n".join(failures))

    # -- one test per side, rounding and VAT ----------------------------------

    def test_sales_per_line_tax_excluded(self):
        self._run_matrix("ven", "round_per_line", "excl")

    def test_sales_per_line_tax_included(self):
        self._run_matrix("ven", "round_per_line", "incl")

    def test_sales_global_tax_excluded(self):
        self._run_matrix("ven", "round_globally", "excl")

    def test_sales_global_tax_included(self):
        self._run_matrix("ven", "round_globally", "incl")

    def test_purchases_per_line_tax_excluded(self):
        self._run_matrix("com", "round_per_line", "excl")

    def test_purchases_per_line_tax_included(self):
        self._run_matrix("com", "round_per_line", "incl")

    def test_purchases_global_tax_excluded(self):
        self._run_matrix("com", "round_globally", "excl")

    def test_purchases_global_tax_included(self):
        self._run_matrix("com", "round_globally", "incl")

    # -- with different dates the real exchange difference is still generated ----------

    def _exchange_loss_or_gain(self, invoice):
        exch, _notes = self._notes_and_exchange(invoice)
        return sum(exch.line_ids.mapped("debit"))

    def test_different_date_keeps_real_exchange_difference(self):
        """COM/VEN-A04 and A05 of the matrix: USD 1.000 invoice on 25/09 (rate
        855,6625) paid on 28/09 (rate 857,0058) in USD or in Bs. The payment is not
        equalized to the Bs. of the invoice: the exchange difference of Bs. 1.343,30 remains."""
        invoice_date = self.payment_date - timedelta(days=3)
        self._set_rate(self.currency_usd, invoice_date, USD_RATE)
        self._set_rate(self.currency_usd, self.payment_date, 857.0058)
        for side in ("ven", "com"):
            for mode in ("incl", "excl"):
                for journal_key, cur, label in (
                    ("USD", self.currency_usd, "A05 USD>USD"),
                    ("VEF", self.currency_vef, "A04 USD>Bs"),
                ):
                    with self.subTest(side=side, mode=mode, case=label), self.env.cr.savepoint():
                        invoice = self._document(side, self.currency_usd, mode, invoice_date=invoice_date)
                        self._pay(invoice, journal_key, cur)
                        self.assertIn(invoice.payment_state, ("paid", "in_payment"))
                        diff = self._exchange_loss_or_gain(invoice)
                        if mode == "incl":
                            self.assertAlmostEqual(diff, 1343.30, delta=0.05)
                        else:  # the rounded lines add up to Bs. 1,03 more
                            self.assertAlmostEqual(diff, 1343.30, delta=1.5)

    # -- IGTF + write-off with different dates (COM/VEN-C04x and C05x) ----------

    def test_igtf_writeoff_different_date_in_company_units(self):
        """COM/VEN-C04x and C05x of the matrix: invoice on 25/09 paid on 28/09
        in another currency with IGTF journal and the minimal difference reconciled against
        a write-off account. The IGTF write-off mixed units (Bs. against
        the payment currency) and wrote the whole invoice total to the write-off account
        (on sales C04x Bs. 856.005,86 instead of Bs. 1.343,36): the invoice was left
        partial on sales. Now the write-off is the minimal difference and the invoice
        is left paid."""
        invoice_date = self.payment_date - timedelta(days=3)
        self._set_rate(self.currency_usd, invoice_date, USD_RATE)
        self._set_rate(self.currency_usd, self.payment_date, 857.0058)
        self._set_rate(self.currency_eur, invoice_date, 972.648677)
        cases = (
            # (case, invoice currency, amount, IGTF journal, payment currency, payment amount)
            ("C04x USD>EUR-IGTF", self.currency_usd, "EUR-IGTF", self.currency_eur, 903.59),
            ("C05x EUR>USD-IGTF", self.currency_eur, "USD-IGTF", self.currency_usd, 1174.10),
        )
        # Expected write-off in Bs. (absolute value) per side and case. In the previous
        # code sales wrote Bs. 856.005,86 (C04x) and Bs. 1.831.906,77 (C05x),
        # purchases Bs. 975.900,91 (C04x) and left Bs. 0 with USD 121,04 (C05x).
        # With the IGTF computed on the amount paid (typed amount divided by 1 + %), the write-off is
        # the difference between the debt and that amount, and it is EQUAL on sales and purchases:
        # C04x EUR 1,43 (Bs. 1.392,20) and C05x USD 5,11 (Bs. 4.380,78). Before it depended on the side
        # (purchases gave Bs. 4.252,23 and 0,00) because the IGTF was computed on the amount with IGTF.
        expected_writeoff_bs = {
            ("ven", "C04x"): 1392.20, ("ven", "C05x"): 4380.78,
            ("com", "C04x"): 1392.20, ("com", "C05x"): 4380.78,
        }
        for side in ("ven", "com"):
            for label, inv_cur, journal_key, pay_cur, amount in cases:
                with self.subTest(side=side, case=label), self.env.cr.savepoint():
                    self.company.tax_calculation_rounding_method = "round_globally"
                    invoice = self._document(side, inv_cur, "incl", invoice_date=invoice_date)
                    # only the write-off lines created by THIS payment: previous cases
                    # leave theirs in the base and must not be added
                    before = self.env["account.move.line"].search([
                        ("account_id", "=", self.account_writeoff.id)]).ids
                    self._pay(invoice, journal_key, pay_cur, amount=amount, writeoff=True)
                    self.assertIn(invoice.payment_state, ("paid", "in_payment"),
                                  "La factura debe quedar pagada.")
                    writeoff_lines = self.env["account.move.line"].search([
                        ("account_id", "=", self.account_writeoff.id),
                        ("move_id.state", "=", "posted"),
                        ("id", "not in", before),
                    ])
                    self.assertAlmostEqual(
                        abs(sum(writeoff_lines.mapped("balance"))),
                        expected_writeoff_bs[(side, label[:4])], delta=0.05,
                        msg="El ajuste debe ser la diferencia mínima, en Bs.",
                    )
