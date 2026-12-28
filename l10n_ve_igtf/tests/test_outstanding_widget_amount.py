from odoo import Command
from odoo.tests import freeze_time, tagged

from odoo.addons.l10n_ve_accountant.tests.common_rates import set_rate

from .common_currency import CurrencyFixtureCommon


@tagged("l10n_ve_igtf", "-at_install", "post_install")
class TestOutstandingWidgetAmount(CurrencyFixtureCommon):
    """Al asignar un crédito desde el widget, lo aplicado (en moneda de la factura) debe ser lo que mostró.
    El widget valora con `max(invoice_date, line.date)`; el core, con la fecha del pago (línea en moneda
    de la compañía) o el balance en Bs (tercera moneda). Las tasas hacen que difieran, así el test falla
    si el cruce no respeta el widget. Tasas y moneda base: ver `CurrencyFixtureCommon`."""

    def _shown_and_applied(self, invoice, line, **context):
        """Monto del widget para `line` y lo que bajó el residual de `invoice`
        (ambos en la moneda de la factura) tras asignarla desde el widget."""
        invoice.invalidate_recordset(["invoice_outstanding_credits_debits_widget"])
        widget = invoice.invoice_outstanding_credits_debits_widget
        entry = next(c for c in widget["content"] if c["id"] == line.id)
        residual_before = invoice.amount_residual
        invoice.with_context(**context).js_assign_outstanding_line(line.id)
        return entry["amount"], residual_before - invoice.amount_residual


    def test_vef_payment_on_usd_invoice(self):
        """Pago en VEF anterior a la factura en USD: el widget lo valora a la
        tasa de la factura (36), el motor del core a la de la fecha del pago
        (40)."""
        invoice = self._invoice("2026-08-01", 100.0, self.usd)
        line = self._outstanding_line(self.bank["VEF"], 3600.0, self.vef, "2026-01-01")
        shown, applied = self._shown_and_applied(invoice, line)
        self.assertAlmostEqual(shown, 100.0, places=2)
        self.assertAlmostEqual(applied, shown, places=2)

    def test_usd_payment_on_vef_invoice(self):
        """Pago en USD anterior a la factura en VEF."""
        invoice = self._invoice("2026-08-01", 4000.0)
        line = self._outstanding_line(self.bank["USD"], 80.0, self.usd, "2026-01-01")
        shown, applied = self._shown_and_applied(invoice, line)
        self.assertAlmostEqual(shown, 80.0 * 36.0, places=2)
        self.assertAlmostEqual(applied, shown, places=2)

    def _usd_credit_booked_at(self, bs, usd, date):
        """Crédito pendiente en USD cuyos Bs ya están fijados por el apunte (`bs`), con una tasa implícita
        distinta de la del día por el redondeo a centavos: como un pago registrado por el monto de la factura."""
        misc = self.env["account.journal"].search(
            [("type", "=", "general"), ("company_id", "=", self.company.id)], limit=1)
        move = self.env["account.move"].create({
            "move_type": "entry", "date": date, "journal_id": misc.id,
            "line_ids": [
                Command.create({"account_id": self.bank["USD"].default_account_id.id, "partner_id": self.partner.id,
                                "debit": bs, "credit": 0.0, "currency_id": self.usd.id, "amount_currency": usd}),
                Command.create({"account_id": self.acc_receivable.id, "partner_id": self.partner.id,
                                "debit": 0.0, "credit": bs, "currency_id": self.usd.id, "amount_currency": -usd}),
            ],
        })
        move.action_post()
        return move.line_ids.filtered(lambda l: l.account_id == self.acc_receivable)

    def test_usd_payment_after_vef_invoice_is_not_devalued(self):
        """Pago en USD posterior a la factura en VEF: se ofrece y se aplica el saldo en Bs del apunte (4.000,00),
        no los 111,11 USD reconvertidos a la tasa del día (3.999,96): la divisa no se devalúa."""
        invoice = self._invoice("2026-01-01", 4000.0)
        line = self._usd_credit_booked_at(4000.0, 111.11, "2026-08-01")
        shown, applied = self._shown_and_applied(invoice, line)
        self.assertAlmostEqual(shown, 4000.0, places=2)
        self.assertAlmostEqual(applied, 4000.0, places=2)
        self.assertTrue(self.vef.is_zero(invoice.amount_residual))
        self.assertEqual(invoice.payment_state, "paid")
        self.assertTrue(self.usd.is_zero(line.amount_residual_currency))
        self.assertTrue(self.vef.is_zero(line.amount_residual))
        self.assertFalse(self.env["account.move"].search([("journal_id", "=", self.company.currency_exchange_journal_id.id),
                                                          ("partner_id", "=", self.partner.id)]),
                         "No hay diferencial de cambio: el pago cubre la factura exacta")

    def test_usd_payment_same_day_as_vef_invoice_is_not_devalued(self):
        invoice = self._invoice("2026-08-01", 4000.0)
        line = self._usd_credit_booked_at(4000.0, 111.11, "2026-08-01")
        shown, applied = self._shown_and_applied(invoice, line)
        self.assertAlmostEqual(shown, 4000.0, places=2)
        self.assertAlmostEqual(applied, 4000.0, places=2)
        self.assertTrue(self.vef.is_zero(invoice.amount_residual))

    def test_usd_payment_before_vef_invoice_keeps_the_invoice_rate(self):
        """Pago anterior a la factura: no cambia, sigue valorándose a la tasa de la factura (36)."""
        invoice = self._invoice("2026-08-01", 4000.0)
        line = self._usd_credit_booked_at(4000.0, 100.0, "2026-01-01")
        shown, _applied = self._shown_and_applied(invoice, line)
        self.assertAlmostEqual(shown, 100.0 * 36.0, places=2)

    def _partially_used_credit(self, currency, amount, credit_rate, invoice_rate, move_type="out_invoice"):
        """Crédito en divisa del 01-07, ya usado en 3.410,94 Bs en una factura del 01-08 (ticket 16464)."""
        set_rate(self.env, currency, "2026-07-01", self.company, credit_rate)
        set_rate(self.env, currency, "2026-08-01", self.company, invoice_rate)
        if currency != self.usd:  # same alternate-currency rate on both dates: no alternate difference
            for date in ("2026-07-01", "2026-08-01"):
                set_rate(self.env, self.usd, date, self.company, 36.0)
        payment_type = "inbound" if move_type == "out_invoice" else "outbound"
        line = self._outstanding_line(self.bank[currency.name], amount, currency, "2026-07-01", payment_type)
        first = self._invoice("2026-08-01", 3410.94, self.vef, move_type=move_type)
        first.js_assign_outstanding_line(line.id)
        return line

    def _exchange_entries(self, invoice):
        partials = invoice.line_ids.matched_debit_ids | invoice.line_ids.matched_credit_ids
        return partials.exchange_move_id

    def _assert_credit_consumed(self, currency, line):
        self.assertTrue(self.vef.is_zero(line.amount_residual))
        self.assertTrue(currency.is_zero(line.amount_residual_currency))

    @freeze_time("2026-08-01 15:00:00")
    def test_older_partially_used_credit_same_rate_shows_booked_bs(self):
        """Misma tasa en ambas fechas: el saldo en divisa redondeado x tasa difiere en céntimos del saldo en
        Bs, y el core aplica el saldo en Bs. El widget debe mostrar ese mismo monto."""
        cases = (
            (self.usd, 133.17, 949.2226, "out_invoice"),
            (self.eur, 133.17, 1085.3741, "out_invoice"),
            (self.usd, 133.17, 949.2226, "in_invoice"),
        )
        for currency, amount, rate, move_type in cases:
            with self.subTest(currency=currency.name, move_type=move_type), self.env.cr.savepoint():
                line = self._partially_used_credit(currency, amount, rate, rate, move_type)
                booked = abs(line.amount_residual)
                invoice = self._invoice("2026-08-01", 197557.71, self.vef, move_type=move_type)
                shown, applied = self._shown_and_applied(invoice, line)
                self.assertAlmostEqual(shown, booked, places=2)
                self.assertAlmostEqual(applied, booked, places=2)
                self._assert_credit_consumed(currency, line)
                self.assertFalse(self._exchange_entries(invoice))

    @freeze_time("2026-08-01 15:00:00")
    def test_older_partially_used_credit_on_a_smaller_invoice_adds_no_difference(self):
        """Factura menor que el crédito: solo cambia el monto mostrado; el cruce conserva la tasa de la factura,
        así que no aparece diferencial por la brecha de redondeo."""
        line = self._partially_used_credit(self.usd, 133.17, 949.2226, 949.2226)
        booked, booked_usd = abs(line.amount_residual), abs(line.amount_residual_currency)
        invoice = self._invoice("2026-08-01", 24598.78)
        shown, applied = self._shown_and_applied(invoice, line)
        self.assertAlmostEqual(shown, booked, places=2)
        self.assertAlmostEqual(applied, 24598.78, places=2)
        # el redondeo de la moneda alterna puede dejar 0,01 sin Bs, con o sin este ajuste
        self.assertFalse(self._exchange_entries(invoice).line_ids.filtered("balance"))
        self.assertAlmostEqual(abs(line.amount_residual), booked - 24598.78, places=2)
        self.assertAlmostEqual(abs(line.amount_residual_currency), booked_usd - self.usd.round(24598.78 / 949.2226),
                               places=2)

    @freeze_time("2026-08-01 15:00:00")
    def test_older_partially_used_credit_covering_the_invoice_in_its_currency(self):
        """Factura entre el saldo en Bs (122.997,03) y la divisa reconvertida (123.000,26): en la divisa del
        crédito la cubre entera, así que el core la cierra y lleva los céntimos al diferencial. Se sigue
        ofreciendo el monto reconvertido, que es el que cubre lo que se aplica."""
        line = self._partially_used_credit(self.usd, 133.17, 949.2226, 949.2226)
        invoice = self._invoice("2026-08-01", 123000.0)
        shown, applied = self._shown_and_applied(invoice, line)
        self.assertGreaterEqual(shown, applied)
        self.assertAlmostEqual(applied, 123000.0, places=2)
        self.assertTrue(self.vef.is_zero(invoice.amount_residual))
        self._assert_credit_consumed(self.usd, line)

    @freeze_time("2026-08-01 15:00:00")
    def test_older_partially_used_credit_other_rate_keeps_the_invoice_rate(self):
        """Con tasas distintas la brecha no es redondeo: se ofrece la divisa a la tasa de la factura."""
        line = self._partially_used_credit(self.usd, 133.17, 900.0, 949.2226)
        expected = self.vef.round(abs(line.amount_residual_currency) * 949.2226)
        invoice = self._invoice("2026-08-01", 197557.71)
        shown, applied = self._shown_and_applied(invoice, line)
        self.assertAlmostEqual(shown, expected, places=2)
        self.assertAlmostEqual(applied, expected, places=2)
        self._assert_credit_consumed(self.usd, line)
        self.assertTrue(self._exchange_entries(invoice))

    def _partially_used_later_credit(self, credit_rate, invoice_rate, first_date="2026-08-01"):
        """Crédito de 133,17 USD del 01-08, ya usado en 3.410,94 Bs."""
        set_rate(self.env, self.usd, "2026-07-01", self.company, invoice_rate)
        set_rate(self.env, self.usd, "2026-08-01", self.company, credit_rate)
        line = self._outstanding_line(self.bank["USD"], 133.17, self.usd, "2026-08-01")
        self._invoice(first_date, 3410.94).js_assign_outstanding_line(line.id)
        return line

    @freeze_time("2026-08-01 15:00:00")
    def test_later_partially_used_credit_keeps_its_own_rate(self):
        """Misma tasa en el pago y la factura (mismo día o posterior): el crédito ya usado se cruza con la tasa
        original del pago, no con la de su residual redondeado, así no aparece diferencial."""
        for invoice_date in ("2026-08-01", "2026-07-01"):
            for amount in (24598.78, 49202.31, 73796.34, 94707.71, 98399.87):
                with self.subTest(invoice_date=invoice_date, amount=amount), self.env.cr.savepoint():
                    line = self._partially_used_later_credit(949.2226, 949.2226)
                    booked, booked_usd = abs(line.amount_residual), abs(line.amount_residual_currency)
                    invoice = self._invoice(invoice_date, amount)
                    shown, applied = self._shown_and_applied(invoice, line)
                    self.assertAlmostEqual(shown, booked, places=2)
                    self.assertAlmostEqual(applied, amount, places=2)
                    self.assertFalse(self._exchange_entries(invoice).line_ids.filtered("balance"))
                    self.assertAlmostEqual(abs(line.amount_residual), booked - amount, places=2)
                    self.assertAlmostEqual(abs(line.amount_residual_currency),
                                           booked_usd - self.usd.round(amount / 949.2226), places=2)

    @freeze_time("2026-08-01 15:00:00")
    def test_later_partially_used_credit_other_rate(self):
        """Pago posterior con tasa distinta: se consume a la tasa del pago, parcial y totalmente, sin diferencial."""
        for amount in (24598.78, 73796.34, 197557.71):
            with self.subTest(amount=amount), self.env.cr.savepoint():
                line = self._partially_used_later_credit(960.0, 949.2226, "2026-07-01")
                booked, booked_usd = abs(line.amount_residual), abs(line.amount_residual_currency)
                invoice = self._invoice("2026-07-01", amount)
                shown, applied = self._shown_and_applied(invoice, line)
                self.assertAlmostEqual(shown, booked, places=2)
                self.assertAlmostEqual(applied, min(amount, booked), places=2)
                self.assertFalse(self._exchange_entries(invoice).line_ids.filtered("balance"))
                used_usd = min(booked_usd, self.usd.round(amount / 960.0))
                self.assertAlmostEqual(abs(line.amount_residual_currency), booked_usd - used_usd, places=2)

    def _installments_term(self, percents):
        return self.env["account.payment.term"].create({
            "name": "Cuotas Prueba Widget",
            "line_ids": [
                Command.create({"value": "percent", "value_amount": pct, "delay_type": "days_after",
                                "nb_days": 30 * i})
                for i, pct in enumerate(percents)
            ],
        })

    def _exchange_on_credit_account(self, invoice, line):
        lines = self._exchange_entries(invoice).line_ids.filtered(lambda l: l.account_id == line.account_id)
        return sum(lines.mapped("balance"))

    @freeze_time("2026-08-01 15:00:00")
    def test_later_used_credit_partially_applied_to_installments(self):
        """Factura con cuotas menor que el crédito ya usado: se cruza con la tasa original, sin diferencial."""
        for percents in ((50.0, 50.0), (33.33, 33.33, 33.34)):
            for amount in (24551.50, 24598.78, 49202.31, 73796.34):
                with self.subTest(installments=len(percents), amount=amount), self.env.cr.savepoint():
                    line = self._partially_used_later_credit(949.2226, 949.2226)
                    booked = abs(line.amount_residual)
                    invoice = self._invoice("2026-08-01", amount, term=self._installments_term(percents))
                    _shown, applied = self._shown_and_applied(invoice, line)
                    self.assertAlmostEqual(applied, amount, places=2)
                    self.assertAlmostEqual(self._exchange_on_credit_account(invoice, line), 0.0, places=2)
                    self.assertAlmostEqual(abs(line.amount_residual), booked - amount, places=2)

    @freeze_time("2026-08-01 15:00:00")
    def test_used_credit_consumed_whole_by_installments(self):
        """El crédito usado en cuotas acumula el redondeo de cada una: al consumirse entero se cruza con la
        tasa de su residual. Con 3 cuotas quedan 3,65 Bs del redondeo por cuota."""
        for percents, difference in (((50.0, 50.0), 0.0), ((33.33, 33.33, 33.34), 3.65)):
            with self.subTest(installments=len(percents)), self.env.cr.savepoint():
                line = self._partially_used_later_credit(949.2226, 949.2226)
                first = self._invoice("2026-08-01", 24551.50, term=self._installments_term(percents))
                first.js_assign_outstanding_line(line.id)
                invoice = self._invoice("2026-08-01", 197557.71, term=self._installments_term(percents))
                self._shown_and_applied(invoice, line)
                self.assertAlmostEqual(
                    abs(self._exchange_on_credit_account(invoice, line)), difference, places=2)
                self._assert_credit_consumed(self.usd, line)

    def test_usd_payment_exceeding_vef_invoice_leaves_payment_balance(self):
        """El pago (USD) vale más de lo que cubre la factura en VEF: se aplica
        solo lo de la factura y el resto del pago queda disponible."""
        invoice = self._invoice("2026-08-01", 4000.0)
        line = self._outstanding_line(self.bank["USD"], 200.0, self.usd, "2026-01-01")
        _shown, applied = self._shown_and_applied(invoice, line)
        self.assertAlmostEqual(applied, 4000.0, places=2)
        self.assertTrue(self.vef.is_zero(invoice.amount_residual))
        self.assertFalse(self.usd.is_zero(line.amount_residual_currency))


    def test_eur_payment_on_usd_invoice(self):
        """Pago en una tercera moneda (EUR) contra factura en USD: 72 EUR x 45 / 36 = 90 USD.
        El pago se consume completo, en EUR y en Bs."""
        invoice = self._invoice("2026-08-01", 100.0, self.usd)
        line = self._outstanding_line(self.bank["EUR"], 72.0, self.eur, "2026-01-01")
        shown, applied = self._shown_and_applied(invoice, line)
        self.assertAlmostEqual(shown, 90.0, places=2)
        self.assertAlmostEqual(applied, shown, places=2)
        self.assertTrue(self.eur.is_zero(line.amount_residual_currency))
        self.assertTrue(self.vef.is_zero(line.amount_residual))

    def test_eur_payment_exceeding_usd_invoice_is_consumed_partially(self):
        """Pago en EUR que vale más que la factura (consumo parcial): 200 EUR x 45 / 36 = 250 USD
        mostrados, se aplican 100 (80 EUR) y sobran 120 EUR = 6.000 Bs, consistente con su tasa contable (50)."""
        invoice = self._invoice("2026-08-01", 100.0, self.usd)
        line = self._outstanding_line(self.bank["EUR"], 200.0, self.eur, "2026-01-01")
        shown, applied = self._shown_and_applied(invoice, line)
        self.assertAlmostEqual(shown, 250.0, places=2)
        self.assertAlmostEqual(applied, 100.0, places=2)
        self.assertTrue(self.usd.is_zero(invoice.amount_residual))
        self.assertAlmostEqual(line.amount_residual_currency, -120.0, places=2)
        self.assertAlmostEqual(line.amount_residual, -6000.0, places=2)

    def test_jpy_payment_on_usd_invoice_zero_decimals(self):
        """Tercera moneda sin decimales (JPY) contra factura en USD: 13333 JPY x 0,25 / 36 = 92,59 USD."""
        invoice = self._invoice("2026-08-01", 100.0, self.usd)
        line = self._outstanding_line(self.bank["JPY"], 13333.0, self.jpy, "2026-01-01")
        shown, applied = self._shown_and_applied(invoice, line)
        self.assertAlmostEqual(shown, 92.59, places=2)
        self.assertAlmostEqual(applied, shown, places=2)
        self.assertTrue(self.jpy.is_zero(line.amount_residual_currency))

    def test_jpy_payment_exceeding_usd_invoice_zero_decimals_partial(self):
        """Consumo parcial de un pago en JPY (0 decimales): 100 USD x 36 = 3.600 Bs = 14.400 JPY.
        El residual en JPY y en Bs queda del mismo lado (nunca JPY agotado con Bs pendientes)."""
        invoice = self._invoice("2026-08-01", 100.0, self.usd)
        line = self._outstanding_line(self.bank["JPY"], 20000.0, self.jpy, "2026-01-01")
        _shown, applied = self._shown_and_applied(invoice, line)
        self.assertAlmostEqual(applied, 100.0, places=2)
        self.assertAlmostEqual(line.amount_residual_currency, -(20000.0 - 14400.0), places=0)
        self.assertLess(line.amount_residual, 0.0)

    def test_kwd_payment_on_usd_invoice_three_decimals(self):
        """Tercera moneda con 3 decimales (KWD) contra factura en USD: 27,692 KWD x 120 / 36 = 92,31 USD."""
        invoice = self._invoice("2026-08-01", 100.0, self.usd)
        line = self._outstanding_line(self.bank["KWD"], 27.692, self.kwd, "2026-01-01")
        shown, applied = self._shown_and_applied(invoice, line)
        self.assertAlmostEqual(shown, 92.31, places=2)
        self.assertAlmostEqual(applied, shown, places=2)
        self.assertTrue(self.kwd.is_zero(line.amount_residual_currency))


    def test_jpy_payment_on_vef_invoice_zero_decimals(self):
        """Factura en VEF pagada con JPY (0 decimales): 4.000 Bs / 0,25 (tasa de la factura) = 16.000 JPY."""
        invoice = self._invoice("2026-08-01", 4000.0)
        line = self._outstanding_line(self.bank["JPY"], 16000.0, self.jpy, "2026-01-01")
        shown, applied = self._shown_and_applied(invoice, line)
        self.assertAlmostEqual(shown, 4000.0, places=2)
        self.assertAlmostEqual(applied, shown, places=2)
        self.assertTrue(self.jpy.is_zero(line.amount_residual_currency))

    def test_jpy_payment_exceeding_vef_invoice_zero_decimals_partial(self):
        """Pago de 20.000 JPY sobre una factura de 4.000 Bs (16.000 JPY): se aplica solo lo de la factura y el
        residual en JPY y en Bs queda del mismo lado (nunca JPY agotado con Bs pendientes, ni al revés)."""
        invoice = self._invoice("2026-08-01", 4000.0)
        line = self._outstanding_line(self.bank["JPY"], 20000.0, self.jpy, "2026-01-01")
        _shown, applied = self._shown_and_applied(invoice, line)
        self.assertAlmostEqual(applied, 4000.0, places=2)
        self.assertTrue(self.vef.is_zero(invoice.amount_residual))
        self.assertAlmostEqual(line.amount_residual_currency, -4000.0, places=0)
        self.assertLess(line.amount_residual, 0.0)
        # El remanente en Bs sigue a la tasa contable del pago (01-01: 0,27 Bs/JPY): 4.000 JPY x 0,27.
        self.assertAlmostEqual(line.amount_residual, -4000.0 * 0.27, delta=1.0)

    def test_kwd_payment_on_vef_invoice_three_decimals(self):
        """Factura en VEF pagada con KWD (3 decimales): 4.000 Bs / 120 = 33,333 KWD; de un pago de 40 KWD
        sobran 6,667 KWD y los Bs correspondientes, del mismo lado."""
        invoice = self._invoice("2026-08-01", 4000.0)
        line = self._outstanding_line(self.bank["KWD"], 40.0, self.kwd, "2026-01-01")
        _shown, applied = self._shown_and_applied(invoice, line)
        self.assertAlmostEqual(applied, 4000.0, places=2)
        self.assertTrue(self.vef.is_zero(invoice.amount_residual))
        self.assertAlmostEqual(line.amount_residual_currency, -6.667, places=2)
        self.assertLess(line.amount_residual, 0.0)
        # El remanente en Bs sigue a la tasa contable del pago (01-01: 130 Bs/KWD): 6,667 KWD x 130.
        self.assertAlmostEqual(line.amount_residual, -6.667 * 130.0, delta=1.0)

    def test_vendor_bill_with_payment_in_company_currency(self):
        """Factura de PROVEEDOR en USD pagada en VEF (el pago queda del lado
        débito): también debe aplicarse lo mostrado."""
        bill = self._invoice("2026-08-01", 100.0, self.usd, move_type="in_invoice")
        line = self._outstanding_line(self.bank["VEF"], 3600.0, self.vef, "2026-01-01", "outbound")
        shown, applied = self._shown_and_applied(bill, line)
        self.assertAlmostEqual(shown, 100.0, places=2)
        self.assertAlmostEqual(applied, shown, places=2)

    def test_vendor_bill_with_payment_in_third_currency(self):
        bill = self._invoice("2026-08-01", 100.0, self.usd, move_type="in_invoice")
        line = self._outstanding_line(self.bank["EUR"], 72.0, self.eur, "2026-01-01", "outbound")
        shown, applied = self._shown_and_applied(bill, line)
        self.assertAlmostEqual(shown, 90.0, places=2)
        self.assertAlmostEqual(applied, shown, places=2)

    def _two_installments_term(self):
        return self.env["account.payment.term"].create({
            "name": "50/50 Prueba Widget",
            "line_ids": [
                Command.create({"value": "percent", "value_amount": 50.0, "delay_type": "days_after", "nb_days": 0}),
                Command.create({"value": "percent", "value_amount": 50.0, "delay_type": "days_after", "nb_days": 30}),
            ],
        })

    def test_invoice_with_two_installments_and_vef_payment(self):
        """Factura en USD con dos cuotas y un pago en VEF: un mismo cruce reparte el pago entre las cuotas
        y lo aplicado es lo mostrado. Además `compute_bi_igtf` no debe reventar (`Expected singleton`)."""
        invoice = self._invoice("2026-08-01", 100.0, self.usd, term=self._two_installments_term())
        line = self._outstanding_line(self.bank["VEF"], 3600.0, self.vef, "2026-01-01")
        shown, applied = self._shown_and_applied(invoice, line)
        self.assertAlmostEqual(shown, 100.0, places=2)
        self.assertAlmostEqual(applied, shown, places=2)
        self.assertGreaterEqual(invoice.bi_igtf, 0.0)

    def test_vef_invoice_with_two_installments_and_usd_payment(self):
        """Factura en VEF con dos cuotas pagada con USD. Con varias cuotas cada parcial redondea a centavos
        (55,56 USD por 2.000 Bs), por eso la tolerancia de 0,5 Bs. Antes `compute_bi_igtf` reventaba
        con `Expected singleton` al asumir una sola línea por cobrar."""
        invoice = self._invoice("2026-08-01", 4000.0, term=self._two_installments_term())
        line = self._outstanding_line(self.bank["USD"], 80.0, self.usd, "2026-01-01")
        shown, applied = self._shown_and_applied(invoice, line)
        self.assertAlmostEqual(shown, 80.0 * 36.0, places=2)
        self.assertAlmostEqual(applied, shown, delta=0.5)
        self.assertGreaterEqual(invoice.bi_igtf, 0.0)

    def test_eur_payment_on_usd_invoice_with_two_installments(self):
        """Tercera moneda con dos cuotas: el pago en EUR se reparte entre ellas en un mismo cruce;
        lo aplicado es lo mostrado y el EUR del pago queda consumido de forma consistente."""
        invoice = self._invoice("2026-08-01", 100.0, self.usd, term=self._two_installments_term())
        line = self._outstanding_line(self.bank["EUR"], 72.0, self.eur, "2026-01-01")
        shown, applied = self._shown_and_applied(invoice, line)
        self.assertAlmostEqual(shown, 90.0, places=2)
        self.assertAlmostEqual(applied, shown, delta=0.02)
        self.assertTrue(self.eur.is_zero(line.amount_residual_currency))
        self.assertTrue(self.vef.is_zero(line.amount_residual))

    def test_retention_reconciliation_keeps_native_rate(self):
        """Los cruces de retenciones (`l10n_ve_exchange_is_retention_reconcile`) no se ajustan al widget:
        conservan la tasa de la fecha del pago (3.600 Bs / 40 = 90 USD, no los 100 que muestra el widget)."""
        invoice = self._invoice("2026-08-01", 100.0, self.usd)
        line = self._outstanding_line(self.bank["VEF"], 3600.0, self.vef, "2026-01-01")
        shown, applied = self._shown_and_applied(
            invoice, line, l10n_ve_exchange_is_retention_reconcile=True,
        )
        self.assertAlmostEqual(shown, 100.0, places=2)
        self.assertAlmostEqual(applied, 90.0, places=2)
