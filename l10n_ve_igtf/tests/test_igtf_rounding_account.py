"""Diferencia por redondeo del IGTF en cuentas propias (opción de la compañía).

Casos C01 y C02 de la matriz de diferencial cambiario: una factura de Bs. 100.000 pagada con
USD 116,69 + IGTF USD 3,50 (en euros, EUR 102,36 + 3,07). Los dólares se redondean a centavos y,
al pasarlos a bolívares, la base vale Bs. 100.004,01 (en euros Bs. 99.995,57) contra los
Bs. 100.000 de la factura. Sin la opción, esa diferencia queda dentro del renglón del IGTF
(Bs. 3.003,53 y Bs. 2.994,66, a una tasa que no es la del día). Con la opción activa el IGTF vale
dólares por la tasa del día y la diferencia va a un renglón propio, solo en bolívares (importe en
moneda 0,00), en la cuenta de clientes o de proveedores de la compañía; el asiento siempre cuadra.

Todo con `Form`: la factura y el asistente de pago.
"""
from datetime import timedelta

from odoo.exceptions import ValidationError
from odoo.tests import Form, tagged

from . import test_igtf_principal_matrix as _pm

# Se referencia por módulo para que el cargador no recoja la clase base dos veces.
_Base = _pm.TestIgtfPrincipalMatrix


@tagged("post_install", "-at_install", "l10n_ve_igtf_rounding_account")
class TestIgtfRoundingAccount(_Base):

    # Solo se heredan las fixtures, no las pruebas de la matriz.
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
        """Factura en bolívares por `total` (IVA incluido), creada con Form como en pantalla."""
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
        """Factura con VARIAS líneas de productos, creada con Form como en pantalla.
        `lines`: lista de (modo de IVA «incl» o «excl», precio unitario, cantidad)."""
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
        """{rol: Bs. absolutos} de los renglones del asiento (balance en moneda de compañía)."""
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
        """Sin la opción, la diferencia queda dentro del renglón del IGTF, como hasta ahora."""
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
        """C01 (dólares) y C02 (euros): el IGTF vale moneda x tasa del día, la factura queda exacta
        y la diferencia va a la cuenta de redondeo, con importe en moneda 0,00."""
        self._enable_rounding_accounts()
        cases = [
            # diario, moneda, IGTF en Bs., banco en Bs., diferencia en Bs. (cobro: crédito = negativo)
            ("USD-IGTF", self.currency_usd, 2999.52, 103003.53, -4.01),
            ("EUR-IGTF", self.currency_eur, 2999.09, 102994.66, 4.43),
        ]
        for side in ("ven", "com"):
            sign = 1 if side == "ven" else -1   # en un pago a proveedor todo cambia de signo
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
        """Con distintos montos de factura el IGTF siempre vale moneda x tasa, el asiento cuadra y
        la diferencia, si la hay, es solo redondeo y queda en la cuenta configurada."""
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
        """El redondeo de los centavos de dólar no depende de las fechas: con la factura y el pago
        del mismo día pasa igual y va a la misma cuenta."""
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
        """Factura de USD 1.000 pagada el mismo día: todo es exacto y no se agrega ningún renglón."""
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
        """Una factura en dólares de otro día, con otra tasa, tiene un diferencial cambiario
        legítimo aunque sea de pocos bolívares: no va a la cuenta de redondeo. Factura de USD 1.000
        con tasa 857,0000 pagada con IGTF a 857,0058: los Bs. 5,80 salen como diferencial."""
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
        """La opción exige la cuenta de clientes y la de proveedores."""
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
        """Las cuentas deben ser de resultados (ingreso, otros ingresos, gasto o costo directo);
        una cuenta de balance se rechaza en el servidor, no solo se oculta en el selector."""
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

    # Facturas con varias líneas de productos, con IVA incluido y excluido: el IVA se redondea
    # por línea o en total y la suma de las líneas no coincide con convertir el total.
    LINES_BS = [("incl", 33333.33, 1), ("excl", 41666.67, 1), ("incl", 7777.77, 3), ("excl", 1234.56, 2)]
    LINES_FOREIGN = [("incl", 333.33, 1), ("excl", 417.77, 1), ("incl", 22.22, 3), ("excl", 12.34, 2)]

    def test_08_multiple_lines_in_bolivars(self):
        """Factura en bolívares con varias líneas (IVA incluido y excluido), con los dos métodos de
        redondeo de impuestos, con fechas distintas y el mismo día: el IGTF vale moneda x tasa, el
        asiento cuadra y la diferencia, si la hay, es solo redondeo en la cuenta configurada."""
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
        """Factura en dólares con varias líneas. El mismo día, la suma de las líneas redondeadas
        puede no coincidir con convertir el total: es redondeo y va a la cuenta configurada, con el
        asiento cuadrado. Con otra fecha y otra tasa es diferencial cambiario legítimo y no va a la
        cuenta de redondeo."""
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
        """Desconciliar un pago con IGTF que tiene la línea de redondeo. Por diseño del módulo, al
        desconciliar el IGTF se borra y su monto pasa al anticipo (se recalcula al reaplicar), pero
        la línea de redondeo no se concilia con nada: queda igual y el asiento sigue cuadrado. Al
        volver a aplicar, la factura se salda y la línea de redondeo no cambia."""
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
        """Cruce de un anticipo en USD con IGTF contra una factura en Bs. El anticipo no lleva IGTF:
        nace en el cruce. Con la opción apagada, los centavos de la factura (Bs. 4,01) quedan como
        diferencial cambiario normal. Con la opción activa el cruce se comporta como el pago: la
        factura queda exacta, el IGTF vale moneda x tasa y los centavos van a la línea de redondeo
        del cruce, sin asiento de diferencial ni nota."""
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
        """Cruce de anticipo (USD o EUR) contra una factura en Bs. de varias líneas con IVA incluido
        y excluido, con los dos métodos de redondeo, con la opción activa: la factura queda exacta,
        el IGTF vale moneda x tasa, el cruce cuadra y lo que sobra es solo redondeo en la cuenta."""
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
                        for move in exch:   # solo puede quedar el diferencial en moneda alterna (Bs. 0,00)
                            self.assertTrue(all(self.company.currency_id.is_zero(l.balance) for l in move.line_ids),
                                            "sin diferencial en bolívares por redondeo")

    def test_13_advance_cross_other_date_keeps_exchange_difference(self):
        """Anticipo del día 3 contra una factura en USD del día 0 (otra tasa): es un diferencial
        legítimo y la opción no lo absorbe en la línea de redondeo."""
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
