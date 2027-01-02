"""IGTF rounding difference in dedicated accounts (company option).

Cases C01 and C02 of the exchange difference matrix: a Bs. 100.000 invoice paid with
USD 116,69 + IGTF USD 3,50 (in euros, EUR 102,36 + 3,07). The dollars are rounded to cents and,
when converted to bolivars, the base is Bs. 100.004,01 (in euros Bs. 99.995,57) against the
Bs. 100.000 of the invoice. Without the option, that difference stays inside the IGTF line
(Bs. 3.003,53 and Bs. 2.994,66, at a rate that is not the one of the day). With the option on the IGTF is
dollars times the rate of the day and the difference goes to a dedicated line, in bolivars only (amount in
currency 0,00), in the company's receivable or payable account; the entry always balances.

All with `Form`: the invoice and the payment wizard.
"""
from datetime import timedelta

from odoo.exceptions import ValidationError
from odoo.tests import Form, tagged

from . import test_igtf_principal_matrix as _pm
from .form_helpers import fill_control_number

# Referenced by module so the loader does not pick up the base class twice.
_Base = _pm.TestIgtfPrincipalMatrix


@tagged("post_install", "-at_install", "l10n_ve_igtf_rounding_account")
class TestIgtfRoundingAccount(_Base):

    # Only the fixtures are inherited, not the matrix tests.
    for _n in dir(_Base):
        if _n.startswith("test_"):
            locals()[_n] = None
    del _n

    def setUp(self):
        super().setUp()
        accounts = self.env["account.account"]
        cids = [(6, 0, [self.company.id])]
        self.round_customer = accounts.create({
            "name": "Diferencia por redondeo IGTF clientes", "code": "769001",
            "account_type": "income_other", "company_ids": cids})
        self.round_supplier = accounts.create({
            "name": "Diferencia por redondeo IGTF proveedores", "code": "669001",
            "account_type": "expense", "company_ids": cids})

    def _enable_rounding_accounts(self):
        self.company.write({
            "igtf_rounding_diff_customer_account_id": self.round_customer.id,
            "igtf_rounding_diff_supplier_account_id": self.round_supplier.id,
            "igtf_rounding_diff_enabled": True,
        })

    def _invoice_bs(self, side, total, date):
        """Bolivar invoice for `total` (VAT included), created with Form as on screen."""
        sale = side == "ven"
        with Form(self.env["account.move"].with_context(
                default_move_type="out_invoice" if sale else "in_invoice")) as form:
            form.partner_id = self.partner
            form.journal_id = self.sale_journal if sale else self.purchase_journal
            form.invoice_date_display = date
            form.invoice_date = date
            form.currency_id = self.currency_vef
            if not sale:
                form.ref = f"BILL-{date}-{total}"
                fill_control_number(form)
        move = form.save()
        with Form(move) as line_form:
            with line_form.invoice_line_ids.new() as line:
                line.product_id = self.products["incl"]
                line.quantity = 1
                line.price_unit = total
        move = line_form.save()
        move.with_context(move_action_post_alert=True).action_post()
        return move

    def _invoice_lines(self, side, currency, date, lines):
        """Invoice with SEVERAL product lines, created with Form as on screen.
        `lines`: list of (VAT mode «incl» or «excl», unit price, quantity)."""
        sale = side == "ven"
        with Form(self.env["account.move"].with_context(
                default_move_type="out_invoice" if sale else "in_invoice")) as form:
            form.partner_id = self.partner
            form.journal_id = self.sale_journal if sale else self.purchase_journal
            form.invoice_date_display = date
            form.invoice_date = date
            form.currency_id = currency
            if not sale:
                form.ref = f"BILL-{date}-{len(lines)}-{currency.name}"
                fill_control_number(form)
        move = form.save()
        with Form(move) as line_form:
            for mode, price, qty in lines:
                with line_form.invoice_line_ids.new() as line:
                    line.product_id = self.products[mode]
                    line.quantity = qty
                    line.price_unit = price
        move = line_form.save()
        move.with_context(move_action_post_alert=True).action_post()
        return move

    def _bs_by_role(self, move):
        """{role: absolute Bs.} of the entry lines (balance in company currency)."""
        company = self.company
        igtf_accounts = company.customer_account_igtf_id | company.supplier_account_igtf_id
        rounding_accounts = self.round_customer | self.round_supplier
        out = {}
        for line in move.line_ids:
            acc = line.account_id
            if acc in igtf_accounts:
                role = "igtf"
            elif acc in rounding_accounts:
                role = "redondeo"
            elif acc.account_type in ("asset_receivable", "liability_payable"):
                role = "cuenta"
            else:
                role = "banco"
            out[role] = round(out.get(role, 0.0) + abs(line.balance), 2)
        return out

    def _rounding_line(self, move):
        return move.line_ids.filtered(
            lambda line: line.account_id in (self.round_customer | self.round_supplier))

    def test_01_option_off_keeps_the_current_behavior(self):
        """Without the option, the difference stays inside the IGTF line, as until now."""
        self.assertFalse(self.company.igtf_rounding_diff_enabled)
        for side in ("ven", "com"):
            with self.subTest(side=side), self.env.cr.savepoint():
                invoice = self._invoice_bs(side, 100000.0, self.d_invoice)
                pay, _proposed, _w = self._pay(invoice, "USD-IGTF", self.currency_usd, self.d_pay1)
                bs = self._bs_by_role(pay.move_id)
                self.assertAlmostEqual(bs["igtf"], 3003.53, 2, f"el IGTF absorbe el redondeo: {bs}")
                self.assertAlmostEqual(bs["cuenta"], 100000.0, 2)
                self.assertNotIn("redondeo", bs)
                self.assertFalse(self._rounding_line(pay.move_id))
                self.assertIn(invoice.payment_state, ("paid", "in_payment"))

    def test_02_c01_c02_rounding_goes_to_its_own_account(self):
        """C01 (dollars) and C02 (euros): the IGTF is currency x rate of the day, the invoice is left exact
        and the difference goes to the rounding account, with amount in currency 0,00."""
        self._enable_rounding_accounts()
        cases = [
            # journal, currency, IGTF in Bs., bank in Bs., difference in Bs. (receipt: credit = negative)
            ("USD-IGTF", self.currency_usd, 2999.52, 103003.53, -4.01),
            ("EUR-IGTF", self.currency_eur, 2999.09, 102994.66, 4.43),
        ]
        for side in ("ven", "com"):
            sign = 1 if side == "ven" else -1   # on a vendor payment everything changes sign
            account = self.round_customer if side == "ven" else self.round_supplier
            for journal_key, currency, igtf_bs, bank_bs, diff in cases:
                with self.subTest(side=side, moneda=currency.name), self.env.cr.savepoint():
                    invoice = self._invoice_bs(side, 100000.0, self.d_invoice)
                    pay, _proposed, _w = self._pay(invoice, journal_key, currency, self.d_pay1)
                    bs = self._bs_by_role(pay.move_id)
                    self.assertAlmostEqual(bs["igtf"], igtf_bs, 2, f"IGTF = moneda x tasa del día: {bs}")
                    self.assertAlmostEqual(bs["cuenta"], 100000.0, 2, f"la factura queda exacta: {bs}")
                    self.assertAlmostEqual(bs["banco"], bank_bs, 2, f"el banco vale moneda x tasa: {bs}")
                    self.assertAlmostEqual(bs["redondeo"], abs(diff), 2, f"diferencia por redondeo: {bs}")
                    line = self._rounding_line(pay.move_id)
                    self.assertEqual(len(line), 1)
                    self.assertEqual(line.account_id, account)
                    self.assertAlmostEqual(line.balance, sign * diff, 2, "signo: ganancia (crédito) o pérdida (débito)")
                    self.assertAlmostEqual(line.amount_currency, 0.0, 2, "no toca el importe en moneda")
                    self.assertAlmostEqual(sum(pay.move_id.line_ids.mapped("balance")), 0.0, 2, "el asiento cuadra")
                    self.assertIn(invoice.payment_state, ("paid", "in_payment"))
                    self.assertAlmostEqual(abs(invoice.alter_bi_igtf), igtf_bs, 2, "el libro lleva el IGTF exacto")
                    self.assertFalse(self._notes_and_exchange(invoice)[1], "sin nota de diferencial por redondeo")

    def test_03_always_balances_with_any_amount(self):
        """With different invoice amounts the IGTF is always currency x rate, the entry balances and
        the difference, if any, is only rounding and stays in the configured account."""
        self._enable_rounding_accounts()
        rate = {"USD-IGTF": 857.0058, "EUR-IGTF": 976.90091142}
        for side in ("ven", "com"):
            account = self.round_customer if side == "ven" else self.round_supplier
            for journal_key, currency in (("USD-IGTF", self.currency_usd), ("EUR-IGTF", self.currency_eur)):
                for total in (100000.0, 250000.0, 333333.33, 1234567.89, 98765.43):
                    with self.subTest(side=side, moneda=currency.name, total=total), self.env.cr.savepoint():
                        invoice = self._invoice_bs(side, total, self.d_invoice)
                        pay, _proposed, _w = self._pay(invoice, journal_key, currency, self.d_pay1)
                        bs = self._bs_by_role(pay.move_id)
                        igtf_expected = round(pay.igtf_amount * rate[journal_key], 2)
                        bank_expected = round((pay.amount) * rate[journal_key], 2)
                        self.assertAlmostEqual(bs["igtf"], igtf_expected, 2, f"IGTF = moneda x tasa: {bs}")
                        self.assertAlmostEqual(bs["cuenta"], total, 2, f"factura exacta: {bs}")
                        self.assertAlmostEqual(bs["banco"], bank_expected, 2, f"banco = moneda x tasa: {bs}")
                        self.assertAlmostEqual(sum(pay.move_id.line_ids.mapped("balance")), 0.0, 2)
                        line = self._rounding_line(pay.move_id)
                        if line:
                            self.assertEqual(line.account_id, account)
                            self.assertAlmostEqual(line.amount_currency, 0.0, 2)
                            self.assertLessEqual(abs(line.balance), 8.7, "solo es redondeo de centavos")
                        self.assertIn(invoice.payment_state, ("paid", "in_payment"))
                        self.assertFalse(self._notes_and_exchange(invoice)[1])

    def test_04_same_day_payment_gets_the_same_line(self):
        """The rounding of the dollar cents does not depend on the dates: with invoice and payment
        on the same day it happens the same and goes to the same account."""
        self._enable_rounding_accounts()
        for side in ("ven", "com"):
            with self.subTest(side=side), self.env.cr.savepoint():
                invoice = self._invoice_bs(side, 100000.0, self.d_pay1)
                pay, _proposed, _w = self._pay(invoice, "USD-IGTF", self.currency_usd, self.d_pay1)
                bs = self._bs_by_role(pay.move_id)
                self.assertAlmostEqual(bs["igtf"], 2999.52, 2, f"{bs}")
                self.assertAlmostEqual(bs["cuenta"], 100000.0, 2)
                self.assertAlmostEqual(bs["banco"], 103003.53, 2)
                self.assertAlmostEqual(bs["redondeo"], 4.01, 2)
                self.assertIn(invoice.payment_state, ("paid", "in_payment"))

    def test_05_exact_amounts_need_no_rounding_line(self):
        """USD 1.000 invoice paid on the same day: everything is exact and no line is added."""
        self._enable_rounding_accounts()
        for side in ("ven", "com"):
            with self.subTest(side=side), self.env.cr.savepoint():
                invoice = self._invoice(side, self.currency_usd, date=self.d_pay1)
                pay, _proposed, _w = self._pay(invoice, "USD-IGTF", self.currency_usd, self.d_pay1)
                self.assertFalse(self._rounding_line(pay.move_id))
                bs = self._bs_by_role(pay.move_id)
                self.assertAlmostEqual(bs["igtf"], 25710.17, 2)
                self.assertAlmostEqual(bs["banco"], 882715.97, 2)
                self.assertAlmostEqual(bs["cuenta"], 857005.80, 2)

    def test_06_real_exchange_difference_is_not_rounding(self):
        """A dollar invoice of another day, with another rate, has a legitimate exchange
        difference even if it is only a few bolivars: it does not go to the rounding account. USD 1.000 invoice
        with rate 857,0000 paid with IGTF at 857,0058: the Bs. 5,80 come out as exchange difference."""
        self._enable_rounding_accounts()
        invoice_date = self.d_invoice - timedelta(days=1)
        self._set_rate(self.currency_usd, invoice_date, 857.0)
        for side in ("ven", "com"):
            with self.subTest(side=side), self.env.cr.savepoint():
                invoice = self._invoice(side, self.currency_usd, date=invoice_date)
                pay, _proposed, _w = self._pay(invoice, "USD-IGTF", self.currency_usd, self.d_pay1)
                self.assertFalse(self._rounding_line(pay.move_id), "no es redondeo: es diferencial real")
                bs = self._bs_by_role(pay.move_id)
                self.assertAlmostEqual(bs["igtf"], 25710.17, 2)
                self.assertAlmostEqual(bs["banco"], 882715.97, 2)
                self.assertAlmostEqual(bs["cuenta"], 857005.80, 2, "el abono no se fuerza a la factura")
                exchange_bs, _notes = self._exchange(invoice)
                self.assertAlmostEqual(exchange_bs, 5.80, 2, "el diferencial legítimo queda visible")

    def test_07_both_accounts_are_required(self):
        """The option requires the receivable account and the payable account."""
        with self.assertRaises(ValidationError):
            self.company.write({"igtf_rounding_diff_enabled": True})
        with self.assertRaises(ValidationError):
            self.company.write({
                "igtf_rounding_diff_customer_account_id": self.round_customer.id,
                "igtf_rounding_diff_enabled": True,
            })
        self._enable_rounding_accounts()
        self.assertTrue(self.company.igtf_rounding_diff_enabled)

    def test_07b_only_profit_and_loss_accounts(self):
        """The accounts must be profit and loss accounts (income, other income, expense or direct cost);
        a balance sheet account is rejected on the server, not just hidden in the selector."""
        balance_account = self.env["account.account"].create({
            "name": "Cuenta de balance", "code": "119999", "account_type": "asset_current",
            "company_ids": [(6, 0, [self.company.id])]})
        self._enable_rounding_accounts()
        with self.assertRaises(ValidationError):
            self.company.igtf_rounding_diff_customer_account_id = balance_account
        with self.assertRaises(ValidationError):
            self.company.igtf_rounding_diff_supplier_account_id = balance_account
        for account_type in ("income", "income_other", "expense", "expense_direct_cost"):
            account = self.env["account.account"].create({
                "name": f"Resultado {account_type}", "code": f"88{len(account_type)}00",
                "account_type": account_type, "company_ids": [(6, 0, [self.company.id])]})
            self.company.igtf_rounding_diff_customer_account_id = account
            self.assertEqual(self.company.igtf_rounding_diff_customer_account_id, account)

    # Invoices with several product lines, with VAT included and excluded: the VAT is rounded
    # per line or in total and the sum of the lines does not match converting the total.
    LINES_BS = [("incl", 33333.33, 1), ("excl", 41666.67, 1), ("incl", 7777.77, 3), ("excl", 1234.56, 2)]
    LINES_FOREIGN = [("incl", 333.33, 1), ("excl", 417.77, 1), ("incl", 22.22, 3), ("excl", 12.34, 2)]

    def test_08_multiple_lines_in_bolivars(self):
        """Bolivar invoice with several lines (VAT included and excluded), with both tax
        rounding methods, with different dates and the same day: the IGTF is currency x rate, the
        entry balances and the difference, if any, is only rounding in the configured account."""
        self._enable_rounding_accounts()
        rate = {"USD-IGTF": 857.0058, "EUR-IGTF": 976.90091142}
        for rounding in ("round_per_line", "round_globally"):
            self.company.tax_calculation_rounding_method = rounding
            for side in ("ven", "com"):
                account = self.round_customer if side == "ven" else self.round_supplier
                for journal_key, currency in (("USD-IGTF", self.currency_usd), ("EUR-IGTF", self.currency_eur)):
                    for label, date in (("fechas distintas", self.d_invoice), ("mismo día", self.d_pay1)):
                        with self.subTest(redondeo=rounding, side=side, moneda=currency.name, caso=label), \
                                self.env.cr.savepoint():
                            invoice = self._invoice_lines(side, self.currency_vef, date, self.LINES_BS)
                            total = abs(invoice.amount_total)
                            pay, _proposed, _w = self._pay(invoice, journal_key, currency, self.d_pay1)
                            bs = self._bs_by_role(pay.move_id)
                            self.assertAlmostEqual(bs["igtf"], round(pay.igtf_amount * rate[journal_key], 2), 2,
                                                   f"IGTF = moneda x tasa: {bs}")
                            self.assertAlmostEqual(bs["banco"], round(pay.amount * rate[journal_key], 2), 2,
                                                   f"banco = moneda x tasa: {bs}")
                            self.assertAlmostEqual(bs["cuenta"], total, 2, f"factura exacta: {bs}")
                            self.assertAlmostEqual(sum(pay.move_id.line_ids.mapped("balance")), 0.0, 2)
                            line = self._rounding_line(pay.move_id)
                            if line:
                                self.assertEqual(line.account_id, account)
                                self.assertAlmostEqual(line.amount_currency, 0.0, 2)
                                self.assertLessEqual(abs(line.balance), 8.7, "solo es redondeo de centavos")
                            self.assertIn(invoice.payment_state, ("paid", "in_payment"))
                            self.assertFalse(self._notes_and_exchange(invoice)[1])

    def test_09_multiple_lines_in_foreign_currency(self):
        """Dollar invoice with several lines. On the same day, the sum of the rounded lines
        may not match converting the total: it is rounding and goes to the configured account, with the
        entry balanced. With another date and another rate it is a legitimate exchange difference and does not go to the
        rounding account."""
        self._enable_rounding_accounts()
        rate = 857.0058
        for rounding in ("round_per_line", "round_globally"):
            self.company.tax_calculation_rounding_method = rounding
            for side in ("ven", "com"):
                account = self.round_customer if side == "ven" else self.round_supplier
                with self.subTest(redondeo=rounding, side=side, caso="mismo día"), self.env.cr.savepoint():
                    invoice = self._invoice_lines(side, self.currency_usd, self.d_pay1, self.LINES_FOREIGN)
                    pay, _proposed, _w = self._pay(invoice, "USD-IGTF", self.currency_usd, self.d_pay1)
                    bs = self._bs_by_role(pay.move_id)
                    self.assertAlmostEqual(bs["igtf"], round(pay.igtf_amount * rate, 2), 2, f"IGTF exacto: {bs}")
                    self.assertAlmostEqual(bs["banco"], round(pay.amount * rate, 2), 2, f"banco exacto: {bs}")
                    self.assertAlmostEqual(bs["cuenta"], abs(invoice.amount_total_signed), 2,
                                           f"el abono es lo que vale la factura: {bs}")
                    self.assertAlmostEqual(sum(pay.move_id.line_ids.mapped("balance")), 0.0, 2)
                    line = self._rounding_line(pay.move_id)
                    if line:
                        self.assertEqual(line.account_id, account)
                        self.assertAlmostEqual(line.amount_currency, 0.0, 2)
                        self.assertLessEqual(abs(line.balance), 8.7)
                    self.assertIn(invoice.payment_state, ("paid", "in_payment"))
                    self.assertFalse(self._exchange(invoice)[0], "el mismo día no hay diferencial cambiario")
                with self.subTest(redondeo=rounding, side=side, caso="otra fecha y otra tasa"), self.env.cr.savepoint():
                    invoice = self._invoice_lines(side, self.currency_usd, self.d_invoice, self.LINES_FOREIGN)
                    pay, _proposed, _w = self._pay(invoice, "USD-IGTF", self.currency_usd, self.d_pay1)
                    bs = self._bs_by_role(pay.move_id)
                    self.assertAlmostEqual(bs["igtf"], round(pay.igtf_amount * rate, 2), 2, f"IGTF exacto: {bs}")
                    self.assertAlmostEqual(bs["banco"], round(pay.amount * rate, 2), 2, f"banco exacto: {bs}")
                    self.assertFalse(self._rounding_line(pay.move_id), "es diferencial real, no redondeo")
                    self.assertAlmostEqual(sum(pay.move_id.line_ids.mapped("balance")), 0.0, 2)
                    self.assertIn(invoice.payment_state, ("paid", "in_payment"))
                    self.assertTrue(self._exchange(invoice)[0], "el diferencial legítimo queda visible")

    def test_10_unreconcile_and_reapply_keeps_rounding_line(self):
        """Unreconcile an IGTF payment that has the rounding line. By module design, when
        unreconciling the IGTF is deleted and its amount goes to the advance (recomputed on reapply), but
        the rounding line is not reconciled with anything: it stays the same and the entry remains balanced. On
        reapplying, the invoice is settled and the rounding line does not change."""
        self._enable_rounding_accounts()
        recv = ("asset_receivable", "liability_payable")
        for side in ("ven", "com"):
            with self.subTest(side=side), self.env.cr.savepoint():
                invoice = self._invoice_bs(side, 100000.0, self.d_invoice)
                pay, _proposed, _w = self._pay(invoice, "USD-IGTF", self.currency_usd, self.d_pay1)
                before = self._bs_by_role(pay.move_id)
                round_before = self._rounding_line(pay.move_id)
                self.assertEqual(len(round_before), 1)
                self.assertAlmostEqual(before["igtf"], 2999.52, 2)
                inv_line = invoice.line_ids.filtered(lambda l: l.account_type in recv)
                partials = inv_line.matched_debit_ids | inv_line.matched_credit_ids
                self.assertTrue(partials)
                invoice.with_context({}).js_remove_outstanding_partial(partials[0].id)
                invoice = self.env["account.move"].browse(invoice.id)
                self.assertEqual(invoice.payment_state, "not_paid")
                self.assertEqual(pay.move_id.state, "posted")
                after = self._bs_by_role(pay.move_id)
                self.assertNotIn("igtf", after, "el IGTF se borra al desconciliar (diseño del módulo)")
                self.assertAlmostEqual(after["redondeo"], before["redondeo"], 2)
                round_after = self._rounding_line(pay.move_id)
                self.assertEqual(round_after, round_before, "la línea de redondeo sigue siendo la misma")
                self.assertAlmostEqual(round_after.balance, round_before.balance, 2)
                self.assertFalse(round_after.reconciled, "la línea de redondeo no se concilia")
                self.assertAlmostEqual(sum(pay.move_id.line_ids.mapped("balance")), 0.0, 2)
                advance = pay.move_id.line_ids.filtered(lambda l: l.account_id.is_advance_account)
                self.assertTrue(advance, "el pago queda como anticipo")
                invoice.js_assign_outstanding_line(advance.id)
                invoice = self.env["account.move"].browse(invoice.id)
                self.assertNotEqual(invoice.payment_state, "not_paid", "la factura se vuelve a pagar")
                self.assertEqual(self._rounding_line(pay.move_id), round_before)
                self.assertAlmostEqual(self._rounding_line(pay.move_id).balance, round_before.balance, 2)
                self.assertAlmostEqual(sum(pay.move_id.line_ids.mapped("balance")), 0.0, 2)

    def _cross_of(self, advance):
        cross = self.env["account.move"].search([("origin_payment_advanced_payment_id", "=", advance.id)])
        self.assertEqual(len(cross), 1)
        return cross

    def _igtf_line(self, move):
        accounts = self.company.customer_account_igtf_id | self.company.supplier_account_igtf_id
        return move.line_ids.filtered(lambda l: l.account_id in accounts)

    def test_11_advance_cross_with_igtf(self):
        """Cross of a USD advance with IGTF against a Bs. invoice. The advance carries no IGTF:
        it arises in the cross. With the option off, the cents of the invoice (Bs. 4,01) remain as a
        normal exchange difference. With the option on the cross behaves like the payment: the
        invoice is left exact, the IGTF is currency x rate and the cents go to the rounding line
        of the cross, with no exchange entry or note."""
        for enabled in (False, True):
            if enabled:
                self._enable_rounding_accounts()
            for side in ("ven", "com"):
                with self.subTest(opcion=enabled, side=side), self.env.cr.savepoint():
                    sign = 1 if side == "ven" else -1
                    account = self.round_customer if side == "ven" else self.round_supplier
                    advance = self._advance(side, "USD-IGTF", self.currency_usd, self.d_pay1, 120.19)
                    invoice = self._invoice_bs(side, 100000.0, self.d_pay1)
                    self._apply_advance(invoice, advance)
                    invoice = self.env["account.move"].browse(invoice.id)
                    self.assertIn(invoice.payment_state, ("paid", "in_payment"))
                    self.assertFalse(self._rounding_line(advance.move_id), "el anticipo no lleva redondeo")
                    cross = self._cross_of(advance)
                    self.assertAlmostEqual(sum(cross.line_ids.mapped("balance")), 0.0, 2, "el cruce cuadra")
                    self.assertAlmostEqual(abs(self._igtf_line(cross).balance), 2999.52, 2, "IGTF = moneda x tasa")
                    self.assertAlmostEqual(abs(invoice.alter_bi_igtf), 2999.52, 2)
                    exch, notes = self._notes_and_exchange(invoice)
                    self.assertFalse(notes)
                    rounding = self._rounding_line(cross)
                    if enabled:
                        self.assertEqual(len(rounding), 1)
                        self.assertEqual(rounding.account_id, account)
                        self.assertAlmostEqual(rounding.balance, -sign * 4.01, 2)
                        self.assertAlmostEqual(rounding.amount_currency, 0.0, 2, "no toca el importe en moneda")
                        counterpart = cross.line_ids.filtered(lambda l: l.account_type in ("asset_receivable", "liability_payable"))
                        self.assertAlmostEqual(abs(counterpart.balance), 100000.0, 2, "la factura queda exacta")
                        self.assertAlmostEqual(abs(counterpart.amount_currency), 116.69, 2, "importe en moneda exacto")
                        self.assertFalse(exch, "sin diferencial: era redondeo")
                    else:
                        self.assertFalse(rounding)
                        self.assertEqual(len(exch), 1)
                        receivable = exch.line_ids.filtered(lambda l: l.account_type in ("asset_receivable", "liability_payable"))
                        self.assertAlmostEqual(receivable.balance, sign * 4.01, 2, "diferencial de los centavos")

    def test_12_advance_cross_multiple_lines_in_bolivars(self):
        """Advance cross (USD or EUR) against a Bs. invoice with several lines with VAT included
        and excluded, with both rounding methods, with the option on: the invoice is left exact,
        the IGTF is currency x rate, the cross balances and what is left over is only rounding in the account."""
        self._enable_rounding_accounts()
        rate = {"USD-IGTF": 857.0058, "EUR-IGTF": 976.90091142}
        for rounding_method in ("round_per_line", "round_globally"):
            self.company.tax_calculation_rounding_method = rounding_method
            for side in ("ven", "com"):
                account = self.round_customer if side == "ven" else self.round_supplier
                for journal_key, currency in (("USD-IGTF", self.currency_usd), ("EUR-IGTF", self.currency_eur)):
                    with self.subTest(redondeo=rounding_method, side=side, moneda=currency.name), \
                            self.env.cr.savepoint():
                        invoice = self._invoice_lines(side, self.currency_vef, self.d_pay1, self.LINES_BS)
                        total = abs(invoice.amount_total)
                        principal = currency.round(total / rate[journal_key])
                        igtf = currency.round(principal * 0.03)
                        advance = self._advance(side, journal_key, currency, self.d_pay1, principal + igtf)
                        self._apply_advance(invoice, advance)
                        invoice = self.env["account.move"].browse(invoice.id)
                        self.assertIn(invoice.payment_state, ("paid", "in_payment"))
                        cross = self._cross_of(advance)
                        self.assertAlmostEqual(sum(cross.line_ids.mapped("balance")), 0.0, 2, "el cruce cuadra")
                        counterpart = cross.line_ids.filtered(lambda l: l.account_type in ("asset_receivable", "liability_payable"))
                        self.assertAlmostEqual(abs(counterpart.balance), total, 2, "factura exacta")
                        self.assertAlmostEqual(abs(self._igtf_line(cross).balance), round(igtf * rate[journal_key], 2), 2)
                        line = self._rounding_line(cross)
                        if line:
                            self.assertEqual(line.account_id, account)
                            self.assertAlmostEqual(line.amount_currency, 0.0, 2)
                            self.assertLessEqual(abs(line.balance), 8.7, "solo es redondeo de centavos")
                        exch, notes = self._notes_and_exchange(invoice)
                        self.assertFalse(notes, "sin nota por redondeo")
                        for move in exch:   # only the alternate-currency exchange difference can remain (Bs. 0,00)
                            self.assertTrue(all(self.company.currency_id.is_zero(l.balance) for l in move.line_ids),
                                            "sin diferencial en bolívares por redondeo")

    def test_13_advance_cross_other_date_keeps_exchange_difference(self):
        """Advance of day 3 against a USD invoice of day 0 (another rate): it is a legitimate
        exchange difference and the option does not absorb it in the rounding line."""
        self._enable_rounding_accounts()
        for side in ("ven", "com"):
            with self.subTest(side=side), self.env.cr.savepoint():
                advance = self._advance(side, "USD-IGTF", self.currency_usd, self.d_pay1, 1030.0)
                invoice = self._invoice(side, self.currency_usd, date=self.d_invoice)
                self._apply_advance(invoice, advance)
                cross = self._cross_of(advance)
                self.assertFalse(self._rounding_line(cross), "un diferencial real no se absorbe")
                self.assertAlmostEqual(sum(cross.line_ids.mapped("balance")), 0.0, 2)
                exch, notes = self._notes_and_exchange(invoice)
                self.assertTrue(exch or notes, "el diferencial legítimo sigue saliendo")

    def test_14_same_currency_advance_without_igtf(self):
        """Cross of a USD advance (journal without IGTF) with a USD invoice of the same day whose
        rounded lines add up to Bs. 1,03 more than USD x rate. Nothing is forced: with the option
        on the cents go to the rounding line of the cross and the invoice is left exact; with the
        option off the balance is forced as before (no rounding line). In both cases the invoice is paid
        with no exchange entry or note."""
        for enabled in (False, True):
            if enabled:
                self._enable_rounding_accounts()
            for side in ("ven", "com"):
                with self.subTest(opcion=enabled, side=side), self.env.cr.savepoint():
                    account = self.round_customer if side == "ven" else self.round_supplier
                    advance = self._advance(side, "USD", self.currency_usd, self.d_pay1, 1000.0)
                    invoice = self._invoice(side, self.currency_usd, date=self.d_pay1, mode="excl")
                    self._apply_advance(invoice, advance)
                    invoice = self.env["account.move"].browse(invoice.id)
                    self.assertIn(invoice.payment_state, ("paid", "in_payment"))
                    cross = self._cross_of(advance)
                    self.assertAlmostEqual(sum(cross.line_ids.mapped("balance")), 0.0, 2, "the cross balances")
                    exch, notes = self._notes_and_exchange(invoice)
                    self.assertFalse(exch)
                    self.assertFalse(notes)
                    rounding = self._rounding_line(cross)
                    if enabled:
                        self.assertEqual(len(rounding), 1)
                        self.assertEqual(rounding.account_id, account)
                        self.assertAlmostEqual(abs(rounding.balance), 1.03, 2)
                        self.assertAlmostEqual(rounding.amount_currency, 0.0, 2)
                    else:
                        self.assertFalse(rounding)
