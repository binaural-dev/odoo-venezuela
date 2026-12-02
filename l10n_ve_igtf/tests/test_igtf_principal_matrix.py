"""IGTF sobre el importe (principal) y no sobre el monto con IGTF incluido.

Casos de la matriz de diferencial cambiario que involucran IGTF (VEN/COM-C08,
C04, C05, D10, D11) y los casos nuevos que salieron del análisis: tope del 3 %
por factura, pagos de más, pagos en varias partes, y desconciliar y volver a
aplicar. Todo con `Form` (factura, línea, asistente de pago y pago anticipado),
con la factura y el pago el mismo día y con fechas distintas, verificando el
asiento del pago, la base del libro y el asiento/nota de diferencial cambiario.

Regla bajo prueba: el usuario edita el IMPORTE (sin IGTF); el IGTF es
`importe x %` y el total a pagar es la suma de ambos. El IGTF de todos los
pagos de una factura suma exactamente el % de su total.
"""
from datetime import timedelta

from odoo import Command
from odoo.tests import Form, tagged

from . import test_igtf_same_date_payment_balance as _same_date

# Se referencia por módulo (no se importa la clase) para que el cargador de
# pruebas no la recoja también desde este archivo y la corra dos veces.
_Fixtures = _same_date.TestIgtfSameDatePaymentBalance

PCT = 3.0
RATES_USD = (855.6625, 857.0058, 860.1753)  # fecha de factura, +3 días, +6 días


@tagged("post_install", "-at_install", "l10n_ve_igtf_principal")
class TestIgtfPrincipalMatrix(_Fixtures):

    # Solo se heredan las fixtures, no las pruebas de la matriz del mismo día.
    for _name in dir(_Fixtures):
        if _name.startswith("test_"):
            locals()[_name] = None
    del _name

    def setUp(self):
        super().setUp()
        mk = self.env["account.account"].create
        cids = [(6, 0, [self.company.id])]
        self.adv_customer = mk({"name": "Anticipo Clientes", "code": "216000", "account_type": "liability_current",
                                "reconcile": True, "is_advance_account": True, "company_ids": cids})
        self.adv_supplier = mk({"name": "Anticipo Proveedores", "code": "136000", "account_type": "asset_current",
                                "reconcile": True, "is_advance_account": True, "company_ids": cids})
        self.partner.write({"default_advance_customer_account_id": self.adv_customer.id,
                            "default_advance_supplier_account_id": self.adv_supplier.id})
        journal = self.env["account.journal"].sudo().create({
            "name": "Anticipos IGTF", "type": "general", "code": "ANT", "company_id": self.company.id})
        self.company.advance_payment_igtf_journal_id = journal.id
        self.company.indexaxion_payment_mode = "indexed"  # como la matriz de diferencial
        self.d_invoice = self.payment_date - timedelta(days=6)
        self.d_pay1 = self.payment_date - timedelta(days=3)
        self.d_pay2 = self.payment_date
        for d, rate in zip((self.d_invoice, self.d_pay1, self.d_pay2), RATES_USD):
            self._set_rate(self.currency_usd, d, rate)
        self._set_rate(self.currency_eur, self.d_invoice, 972.648677)
        self._set_rate(self.currency_eur, self.d_pay1, 976.90091142)
        self._set_rate(self.currency_eur, self.d_pay2, 976.84087593)
        # El asiento de diferencial cambiario se fecha en min(hoy, fin de mes del pago): si el pago
        # cae en un mes anterior al de hoy queda en un día sin tasa propia y la tasa se busca solo
        # para la fecha exacta. Cada día intermedio hereda la última tasa conocida.
        known = {
            self.d_invoice: (RATES_USD[0], 972.648677),
            self.d_pay1: (RATES_USD[1], 976.90091142),
            self.d_pay2: (RATES_USD[2], 976.84087593),
        }
        day, last = self.d_invoice, known[self.d_invoice]
        while day < self.d_pay2:
            day += timedelta(days=1)
            if day in known:
                last = known[day]
            else:
                self._set_rate(self.currency_usd, day, last[0])
                self._set_rate(self.currency_eur, day, last[1])

    # -- configuración opcional: nota de diferencial para ventas --------------

    def _enable_exchange_notes(self):
        env, company = self.env, self.company
        company.exent_aliquot_sale = self.test_tax.id
        product = env["product.product"].create({
            "name": "Diferencial", "type": "service",
            "taxes_id": [(6, 0, self.test_tax.ids)], "supplier_taxes_id": [(6, 0, self.test_purchase_tax.ids)],
            "property_account_income_id": company.income_currency_exchange_account_id.id,
            "property_account_expense_id": company.expense_currency_exchange_account_id.id,
        })
        pricelist = env["product.pricelist"].create({"name": "PL VEF", "currency_id": self.currency_vef.id})
        seq = env["ir.sequence"].create({"name": "ND dif", "code": "zz.nd.p", "company_id": company.id,
                                          "prefix": "NDD/%(year)s/", "padding": 4})
        env["account.journal"].sudo().create({
            "name": "ND Diferencial", "type": "sale", "code": "NDD", "company_id": company.id, "is_debit": True,
            "l10n_ve_exchange_debit_note_sequence_id": seq.id, "refund_sequence": True,
            "default_account_id": self.account_income.id})
        company.write({"l10n_ve_exchange_note_product_id": product.id,
                       "l10n_ve_exchange_note_pricelist_id": pricelist.id})
        # una pérdida se documenta con una NC: el diario de ventas necesita su propia secuencia
        refund_seq = env["ir.sequence"].create({
            "name": "NC dif", "code": "zz.nc.p", "company_id": company.id,
            "prefix": "NCD/%(year)s/", "padding": 4})
        self.sale_journal.write({"refund_sequence": True, "refund_sequence_id": refund_seq.id})
        company.l10n_ve_exchange_use_nd_nc = True

    # -- operaciones con Form --------------------------------------------------

    def _invoice(self, side, currency, date=None, mode="incl"):
        return self._document(side, currency, mode, invoice_date=date or self.d_invoice)

    def _wizard(self, invoice, journal_key, currency, date, principal=None, handling=None):
        """Abre el asistente como en pantalla. `principal` es el IMPORTE sin IGTF,
        que se escribe en el campo «Monto sin IGTF»."""
        with Form.from_action(self.env, invoice.action_register_payment()) as form:
            form.journal_id = self.journals[journal_key]
            form.save()
            form.currency_id = currency
            form.save()
            form.payment_date = date
            form.save()
            proposed = (form.amount, form.igtf_to_show)
            if principal is not None:
                form.amount_without_difference = principal
                form.save()
            if handling:
                form.payment_difference_handling = handling
                if handling == "reconcile":
                    form.writeoff_account_id = self.account_writeoff
                form.save()
        return form.record, proposed

    def _pay(self, invoice, journal_key, currency, date, **kw):
        wizard, proposed = self._wizard(invoice, journal_key, currency, date, **kw)
        return wizard._create_payments(), proposed, wizard

    def _advance(self, side, journal_key, currency, date, amount):
        """Anticipo registrado como el usuario: formulario de pago marcado
        como anticipo, con el diario (con IGTF), la moneda, la fecha y el
        monto que entrega el cliente."""
        sale = side == "ven"
        ctx = {"default_payment_type": "inbound" if sale else "outbound",
               "default_partner_type": "customer" if sale else "supplier",
               "default_move_journal_types": ("bank", "cash"), "display_account_trust": True,
               "default_is_advance_payment": True}
        with Form(self.env["account.payment"].with_context(ctx)) as form:
            form.partner_id = self.partner
            form.journal_id = self.journals[journal_key]
            form.date = date
            form.currency_id = currency
            form.amount = amount
        payment = form.save()
        payment.action_post()
        return payment

    # -- lectura de asientos ---------------------------------------------------

    def _roles(self, move):
        """{rol: monto en la moneda del documento (positivo = débito)} por rol
        de cuenta del asiento: banco, cxc/cxp, igtf, anticipo, ajuste."""
        company = self.company
        igtf_accounts = company.customer_account_igtf_id | company.supplier_account_igtf_id
        out = {}
        for line in move.line_ids:
            acc = line.account_id
            if acc in igtf_accounts:
                role = "igtf"
            elif acc.is_advance_account:
                role = "anticipo"
            elif acc.account_type in ("asset_receivable", "liability_payable"):
                role = "cuenta"
            elif acc == self.account_writeoff:
                role = "ajuste"
            else:
                role = "banco"
            out[role] = round(out.get(role, 0.0) + line.amount_currency, 2)
        return out

    def _assert_roles(self, move, expected, msg=""):
        """`expected`: {rol: monto absoluto}; compara en valor absoluto (el
        signo cambia entre ventas y compras)."""
        got = {k: abs(v) for k, v in self._roles(move).items()}
        for role, value in expected.items():
            self.assertAlmostEqual(got.get(role, 0.0), value, 2, f"{msg} [{role}] asiento: {got}")

    def _assert_igtf_state(self, invoice, state, foreign_base, msg="", alter_bs=None, bi_bs=None):
        """Estado de pago de la factura y base de IGTF: `foreign_bi_igtf` (importe con
        IGTF aplicado, en la moneda de la factura), `bi_igtf` y `alter_bi_igtf` (en Bs.,
        solo si se pasan)."""
        invoice.invalidate_recordset()
        states = (state,) if isinstance(state, str) else tuple(state)
        self.assertIn(invoice.payment_state, states, f"{msg} estado de la factura")
        self.assertAlmostEqual(invoice.foreign_bi_igtf, foreign_base, 2, f"{msg} foreign_bi_igtf")
        if alter_bs is not None:
            self.assertAlmostEqual(invoice.alter_bi_igtf, alter_bs, delta=0.1, msg=f"{msg} alter_bi_igtf")
        if bi_bs is not None:
            self.assertAlmostEqual(invoice.bi_igtf, bi_bs, delta=0.1, msg=f"{msg} bi_igtf")

    def _igtf_paid(self, payments):
        return round(sum(payments.mapped("igtf_amount")), 2)

    def _notes_and_exchange(self, invoice):
        """Asientos de diferencial de los parciales de la factura y notas ND/NC
        del diferencial. El enlace de la nota con la factura cambió de nombre
        entre versiones del módulo; se prueba con el que exista."""
        ar = invoice.line_ids.filtered(lambda l: l.account_id.account_type in ("asset_receivable", "liability_payable"))
        exch = (ar.matched_debit_ids | ar.matched_credit_ids).mapped("exchange_move_id")
        notes = self.env["account.move"]
        for fname in ("l10n_ve_exchange_invoice_id", "l10n_ve_exchange_source_move_id"):
            if fname in self.env["account.move"]._fields:
                notes = self.env["account.move"].search([(fname, "=", invoice.id)])
                break
        return exch, notes

    def _exchange(self, invoice):
        """(Bs. del diferencial por asientos, lista de notas) de la factura."""
        exch, notes = self._notes_and_exchange(invoice)
        bs = round(sum(abs(l.balance) for m in exch for l in m.line_ids
                       if l.account_id in (self.company.income_currency_exchange_account_id
                                           | self.company.expense_currency_exchange_account_id)), 2)
        return bs, notes

    # =========================================================================
    # 1. Pago parcial: el IGTF sale del importe (VEN/COM-C08)
    # =========================================================================

    def test_01_c08_partial_payment_igtf_on_principal(self):
        for side in ("ven", "com"):
            with self.subTest(side=side), self.env.cr.savepoint():
                invoice = self._invoice(side, self.currency_usd, date=self.d_pay2)
                self._set_rate(self.currency_usd, self.d_pay2, RATES_USD[1])
                pay1, proposed, wizard = self._pay(invoice, "USD-IGTF", self.currency_usd, self.d_pay2, principal=400.0)
                self.assertEqual(proposed, (1030.0, 30.0), "La propuesta inicial es deuda + IGTF.")
                self.assertAlmostEqual(wizard.igtf_amount, 12.0, 2)
                self.assertAlmostEqual(pay1.amount, 412.0, 2)
                self._assert_roles(pay1.move_id, {"banco": 412.0, "cuenta": 400.0, "igtf": 12.0}, "pago 1")
                self.assertAlmostEqual(invoice.amount_residual, 600.0, 2)
                self._assert_igtf_state(invoice, "partial", 400.0, "tras el pago 1")

                pay2, proposed2, _w = self._pay(invoice, "USD-IGTF", self.currency_usd, self.d_pay2)
                self.assertEqual(proposed2, (618.0, 18.0), "El saldo propone importe + 3 %.")
                self._assert_roles(pay2.move_id, {"banco": 618.0, "cuenta": 600.0, "igtf": 18.0}, "pago 2")
                self._assert_igtf_state(invoice, ("paid", "in_payment"), 1000.0, "tras el pago 2")
                self.assertAlmostEqual(self._igtf_paid(pay1 | pay2), 30.0, 2, "IGTF total = 3 % de la factura")

    def test_02_igtf_total_is_exact_in_three_payments(self):
        """Redondeo acumulado: la suma de los IGTF es exactamente el 3 % del total."""
        for side in ("ven", "com"):
            with self.subTest(side=side), self.env.cr.savepoint():
                invoice = self._invoice(side, self.currency_usd, date=self.d_pay2)
                paid = self.env["account.payment"]
                for principal, state, base in ((333.33, "partial", 333.33), (333.33, "partial", 666.66),
                                               (None, ("paid", "in_payment"), 1000.0)):
                    pay, _p, _w = self._pay(invoice, "USD-IGTF", self.currency_usd, self.d_pay2, principal=principal)
                    paid |= pay
                    self._assert_igtf_state(invoice, state, base, f"tras {len(paid)} pago(s)")
                self.assertAlmostEqual(self._igtf_paid(paid), 30.0, 2)

    # =========================================================================
    # 2. Tope del 3 % en cualquier combinación de monedas
    # =========================================================================

    def test_03_cap_across_currencies(self):
        cur = {"USD": self.currency_usd, "EUR": self.currency_eur, "VEF": self.currency_vef}
        self._set_rate(self.currency_usd, self.d_pay2, RATES_USD[2])
        failures = []
        for side in ("ven", "com"):
            for inv_cur in ("USD", "EUR", "VEF"):
                for journal_key, pay_cur in (("USD-IGTF", "USD"), ("EUR-IGTF", "EUR")):
                    label = f"{side} factura {inv_cur} pago {pay_cur}"
                    try:
                        with self.env.cr.savepoint():
                            invoice = self._invoice(side, cur[inv_cur], date=self.d_pay2)
                            _w, one_shot = self._wizard(invoice, journal_key, cur[pay_cur], self.d_pay2)
                            cap = one_shot[1]
                            paid = self.env["account.payment"]
                            for principal_share in (0.4, None):
                                if principal_share:
                                    wiz, prop = self._wizard(invoice, journal_key, cur[pay_cur], self.d_pay2)
                                    principal = cur[pay_cur].round((prop[0] - prop[1]) * principal_share)
                                else:
                                    principal = None
                                pay, _p, _w = self._pay(invoice, journal_key, cur[pay_cur], self.d_pay2, principal=principal)
                                paid |= pay
                            self.assertIn(invoice.payment_state, ("paid", "in_payment"), label)
                            total = self._igtf_paid(paid)
                            self.assertAlmostEqual(total, cap, 2, f"{label}: IGTF total {total} contra el tope {cap}")
                    except AssertionError as exc:
                        failures.append(str(exc)[:300])
        self.assertFalse(failures, "\n".join(failures))

    # =========================================================================
    # 3. Pago de más y diferencias cerca del total
    # =========================================================================

    def test_04_overpayment_goes_to_advance_or_adjustment(self):
        for side in ("ven", "com"):
            with self.subTest(side=side, manejo="open"), self.env.cr.savepoint():
                invoice = self._invoice(side, self.currency_usd, date=self.d_pay2)
                pay, _p, _w = self._pay(invoice, "USD-IGTF", self.currency_usd, self.d_pay2, principal=1100.0)
                self.assertAlmostEqual(pay.igtf_amount, 30.0, 2, "El IGTF se limita a la deuda x 3 %.")
                self.assertAlmostEqual(pay.amount, 1100.0, 2, "El IGTF sale del importe, no se suma encima.")
                self._assert_igtf_state(invoice, ("paid", "in_payment"), 1000.0, "pago de más con anticipo")
                rest = self.env["account.move"].search([("origin_payment_advanced_payment_id", "=", pay.id)])
                self.assertTrue(rest, "El sobrante de 70 queda como anticipo.")
                self.assertAlmostEqual(abs(sum(l.amount_currency for l in rest.line_ids if l.account_id.is_advance_account)), 70.0, 2)
            with self.subTest(side=side, manejo="reconcile"), self.env.cr.savepoint():
                invoice = self._invoice(side, self.currency_usd, date=self.d_pay2)
                pay, _p, _w = self._pay(invoice, "USD-IGTF", self.currency_usd, self.d_pay2,
                                        principal=1100.0, handling="reconcile")
                self.assertAlmostEqual(pay.igtf_amount, 30.0, 2)
                self.assertIn(invoice.payment_state, ("paid", "in_payment"))
                self._assert_roles(pay.move_id, {"banco": 1100.0, "cuenta": 1000.0, "igtf": 30.0, "ajuste": 70.0})

    def test_05_close_to_total_amounts(self):
        """Importe un poco menor al saldo: el IGTF es el 3 % del importe (no 30 fijo)."""
        for side in ("ven", "com"):
            with self.subTest(side=side), self.env.cr.savepoint():
                invoice = self._invoice(side, self.currency_usd, date=self.d_pay2)
                pay, _p, _w = self._pay(invoice, "USD-IGTF", self.currency_usd, self.d_pay2, principal=999.0)
                self.assertAlmostEqual(pay.igtf_amount, 29.97, 2)
                self.assertAlmostEqual(pay.amount, 1028.97, 2)
                self.assertAlmostEqual(invoice.amount_residual, 1.0, 2)
                self._assert_igtf_state(invoice, "partial", 999.0, "importe de 999")

    # =========================================================================
    # 4. Fechas distintas: diferencial cambiario solo sobre el importe
    # =========================================================================

    def _two_payments_with_dates(self, side, nd_nc):
        if nd_nc and side == "ven":
            self._enable_exchange_notes()
        invoice = self._invoice(side, self.currency_usd, date=self.d_invoice)
        pay1, _p, _w = self._pay(invoice, "USD-IGTF", self.currency_usd, self.d_pay1, principal=400.0)
        loss1 = self._exchange(invoice)
        pay2, _p, _w = self._pay(invoice, "USD-IGTF", self.currency_usd, self.d_pay2)
        return invoice, pay1, pay2, loss1

    def test_06_different_dates_exchange_difference_only_on_principal(self):
        """VEN/COM-C08 con fechas distintas: factura 25/09 (855,6625), pago 1 de 400 + 12
        el 28/09 (857,0058) y pago 2 de 600 + 18 el 01/10 (860,1753). El diferencial es
        sobre el IGTF no se calcula: 400 x 1,3433 = 537,32 y 600 x 4,5128 = 2.707,68."""
        for side in ("ven", "com"):
            for nd_nc in (False, True):
                if nd_nc and "l10n_ve_exchange_use_nd_nc" not in self.company._fields:
                    continue  # sin l10n_ve_exchange_difference instalado no hay notas de diferencial
                with self.subTest(side=side, notas=nd_nc), self.env.cr.savepoint():
                    invoice, pay1, pay2, (bs1, notes1) = self._two_payments_with_dates(side, nd_nc)
                    # la base en Bs. sale de lo aplicado (a la tasa de la factura) y el IGTF
                    # en Bs. de cada pago a la tasa de su fecha
                    self._assert_igtf_state(
                        invoice, ("paid", "in_payment"), 1000.0, "fechas distintas",
                        alter_bs=12.0 * RATES_USD[1] + 18.0 * RATES_USD[2], bi_bs=1000.0 * RATES_USD[0],
                    )
                    self.assertAlmostEqual(self._igtf_paid(pay1 | pay2), 30.0, 2)
                    self._assert_roles(pay1.move_id, {"banco": 412.0, "cuenta": 400.0, "igtf": 12.0})
                    self._assert_roles(pay2.move_id, {"banco": 618.0, "cuenta": 600.0, "igtf": 18.0})
                    # IGTF en Bs. a la tasa de la fecha de cada pago
                    igtf_accounts = self.company.customer_account_igtf_id | self.company.supplier_account_igtf_id
                    igtf1 = sum(abs(l.balance) for l in pay1.move_id.line_ids if l.account_id in igtf_accounts)
                    self.assertAlmostEqual(igtf1, 12.0 * RATES_USD[1], delta=0.02)
                    total_bs, notes = self._exchange(invoice)
                    if side == "ven" and nd_nc:
                        self.assertEqual(sorted(round(n.amount_total, 2) for n in notes), [537.32, 2707.68],
                                         "Una nota por pago con el diferencial del importe.")
                    else:
                        self.assertAlmostEqual(total_bs, 537.32 + 2707.68, delta=0.05)

    # =========================================================================
    # 5. Configuración de anticipos: mensaje claro, sin errores técnicos
    # =========================================================================

    def test_07_surplus_without_advance_config_gives_clear_message(self):
        """El sobrante se guarda como anticipo; si falta el diario de anticipos el
        asistente avisa antes de crear nada. Sin la cuenta de anticipo del tercero el
        IGTF directamente no aplica (comportamiento existente de
        `_check_igtf_apply_improved`)."""
        from odoo.exceptions import UserError
        for side in ("ven", "com"):
            with self.subTest(side=side, falta="diario"), self.env.cr.savepoint():
                invoice = self._invoice(side, self.currency_usd, date=self.d_pay2)
                self.company.advance_payment_igtf_journal_id = False
                payments_before = self.env["account.payment"].search_count([])
                moves_before = self.env["account.move"].search_count([])
                with self.assertRaises(UserError) as caught, self.env.cr.savepoint():
                    self._pay(invoice, "USD-IGTF", self.currency_usd, self.d_pay2, principal=1070.0)
                text = str(caught.exception)
                self.assertIn("advance", text.lower(), text)
                self.assertNotIn("null value", text)
                self.assertEqual(self.env["account.payment"].search_count([]), payments_before,
                                 "No debe quedar ningún pago creado a medias.")
                self.assertEqual(self.env["account.move"].search_count([]), moves_before)
            with self.subTest(side=side, caso="con ajuste no exige anticipos"), self.env.cr.savepoint():
                invoice = self._invoice(side, self.currency_usd, date=self.d_pay2)
                self.company.advance_payment_igtf_journal_id = False
                pay, _p, _w = self._pay(invoice, "USD-IGTF", self.currency_usd, self.d_pay2,
                                        principal=1100.0, handling="reconcile")
                self.assertIn(invoice.payment_state, ("paid", "in_payment"))

    def test_07b_partner_without_advance_account_has_no_igtf(self):
        """Sin la cuenta de anticipo del tercero el IGTF no aplica (comportamiento de
        `_check_igtf_apply_improved`): el asistente propone solo la deuda."""
        self.partner.write({"default_advance_customer_account_id": False,
                            "default_advance_supplier_account_id": False})
        for side in ("ven", "com"):
            with self.subTest(side=side), self.env.cr.savepoint():
                invoice = self._invoice(side, self.currency_usd, date=self.d_pay2)
                _wizard, proposed = self._wizard(invoice, "USD-IGTF", self.currency_usd, self.d_pay2)
                self.assertEqual(proposed, (1000.0, 0.0), "Sin cuenta de anticipo no se aplica IGTF.")

    # =========================================================================
    # 6. IGTF con ajuste (write-off): pagando de menos o de más
    # =========================================================================

    def test_08_writeoff_paying_less_or_more(self):
        """Con «Marcar como pagado» la diferencia va a la cuenta de ajuste y la factura
        se cierra. De menos: el IGTF es el % de lo que realmente se abona (995 ->
        29,85). De más: el IGTF se limita al tope (30,00) y el sobrante va al ajuste.
        El ajuste nunca incluye IGTF. Con la factura y el pago el mismo día y con
        fechas distintas."""
        cases = (
            ("menos", 995.0, 29.85, 1024.85, 5.0),
            ("mas", 1100.0, 30.0, 1100.0, 70.0),
        )
        for side in ("ven", "com"):
            for same_date in (True, False):
                for label, principal, igtf, bank, adjust in cases:
                    with self.subTest(side=side, mismo_dia=same_date, pago=label), self.env.cr.savepoint():
                        inv_date = self.d_pay2 if same_date else self.d_invoice
                        pay_date = self.d_pay2 if same_date else self.d_pay1
                        invoice = self._invoice(side, self.currency_usd, date=inv_date)
                        pay, _p, _w = self._pay(invoice, "USD-IGTF", self.currency_usd, pay_date,
                                                principal=principal, handling="reconcile")
                        self._assert_igtf_state(invoice, ("paid", "in_payment"), min(principal, 1000.0),
                                                f"ajuste {label}")
                        self.assertAlmostEqual(pay.igtf_amount, igtf, 2)
                        self._assert_roles(pay.move_id, {"banco": bank, "igtf": igtf, "ajuste": adjust},
                                           f"{label}")
                        self.assertAlmostEqual(self._igtf_paid(pay), igtf, 2)

    # =========================================================================
    # 7. Mezcla con pagos y anticipos SIN IGTF en la misma factura
    # =========================================================================

    def _apply_advance(self, invoice, payment):
        line = payment.move_id.line_ids.filtered(
            lambda l: l.account_id.is_advance_account and not l.reconciled)
        self.assertTrue(line, "El anticipo debe tener su línea en la cuenta de anticipo.")
        invoice.with_context({}).js_assign_outstanding_line(line[0].id)

    def test_09_mixed_with_non_igtf_payment_or_advance(self):
        """Una parte de la factura se paga sin IGTF (pago normal o anticipo con diario
        normal) y el resto con IGTF: el tope baja a % x lo que se paga con IGTF (18,00
        de 600) y la suma de los IGTF no pasa de eso."""
        for side in ("ven", "com"):
            for via in ("pago", "anticipo"):
                with self.subTest(side=side, parte_sin_igtf=via), self.env.cr.savepoint():
                    invoice = self._invoice(side, self.currency_usd, date=self.d_pay2)
                    if via == "pago":
                        wizard, _prop = self._wizard(invoice, "USD", self.currency_usd, self.d_pay2)
                        wizard.amount = 400.0
                        wizard._create_payments()
                    else:
                        advance = self._advance(side, "USD", self.currency_usd, self.d_pay2, 400.0)
                        self._apply_advance(invoice, advance)
                    self.assertAlmostEqual(invoice.amount_residual, 600.0, 2)
                    pay, proposed, _w = self._pay(invoice, "USD-IGTF", self.currency_usd, self.d_pay2)
                    self.assertEqual(proposed, (618.0, 18.0), "El tope solo cuenta lo pagado con IGTF.")
                    self._assert_igtf_state(invoice, ("paid", "in_payment"), 600.0,
                                            f"{via} sin IGTF + pago con IGTF")
                    self.assertAlmostEqual(self._igtf_paid(pay), 18.0, 2)
                    self._assert_roles(pay.move_id, {"banco": 618.0, "cuenta": 600.0, "igtf": 18.0})

    def test_09b_mixed_with_typed_importe_keeps_cap(self):
        """Una parte sin IGTF (400) y el resto en dos pagos con IGTF donde el usuario escribe
        el importe: 400 + 12 y luego lo que falta. El tope de la factura (18,00 sobre los 600
        pagados con IGTF) se reparte 12,00 + 6,00. Si el IGTF se sacara del monto digitado el
        primer pago cobraría 12,36 y el último solo podría cobrar 5,64."""
        for side in ("ven", "com"):
            with self.subTest(side=side), self.env.cr.savepoint():
                invoice = self._invoice(side, self.currency_usd, date=self.d_pay2)
                wizard, _prop = self._wizard(invoice, "USD", self.currency_usd, self.d_pay2)
                wizard.amount = 400.0
                wizard._create_payments()
                self.assertAlmostEqual(invoice.amount_residual, 600.0, 2)
                first, proposed, _w = self._pay(invoice, "USD-IGTF", self.currency_usd, self.d_pay2,
                                                principal=400.0)
                self.assertEqual(proposed, (618.0, 18.0))
                self.assertAlmostEqual(self._igtf_paid(first), 12.0, 2, "400 de importe paga 12,00 de IGTF.")
                self.assertAlmostEqual(invoice.amount_residual, 200.0, 2)
                last, proposed, _w = self._pay(invoice, "USD-IGTF", self.currency_usd, self.d_pay2)
                self.assertEqual(proposed, (206.0, 6.0), "El último pago cobra lo que falta del tope.")
                self.assertAlmostEqual(self._igtf_paid(first) + self._igtf_paid(last), 18.0, 2)
                self._assert_igtf_state(invoice, ("paid", "in_payment"), 600.0, "mixto con importe escrito")

    # =========================================================================
    # 8. Anticipo sin IGTF aplicado en otra fecha (VEN/COM-D05): el diferencial
    #    queda en las cuentas por cobrar, no contra la cuenta de anticipo
    # =========================================================================

    def _advance_accounts_balance(self):
        lines = self.env["account.move.line"].search([
            ("account_id.is_advance_account", "=", True),
            ("partner_id", "=", self.partner.id), ("parent_state", "=", "posted"),
        ])
        return round(sum(lines.mapped("balance")), 2)

    def test_10_advance_other_date_difference_stays_on_receivable(self):
        """Anticipo de USD 1.000 el día 0 (855,6625) aplicado a una factura de USD 1.000
        del día 3 (857,0058): diferencial de 1.000 x 1,3433 = 1.343,30. Queda en las
        cuentas por cobrar de la factura (nota de diferencial en ventas con la opción
        activa; asiento interno sin la opción o en compras) y la cuenta de anticipo
        cierra en cero, igual que con un pago normal. El mismo día no hay diferencial."""
        for side in ("ven", "com"):
            for nd_nc in (False, True):
                if nd_nc and "l10n_ve_exchange_use_nd_nc" not in self.company._fields:
                    continue  # sin l10n_ve_exchange_difference no hay notas de diferencial
                with self.subTest(side=side, notas=nd_nc), self.env.cr.savepoint():
                    if nd_nc and side == "ven":
                        self._enable_exchange_notes()
                    advance = self._advance(side, "USD", self.currency_usd, self.d_invoice, 1000.0)
                    invoice = self._invoice(side, self.currency_usd, date=self.d_pay1)
                    self._apply_advance(invoice, advance)
                    self._assert_igtf_state(invoice, ("paid", "in_payment"), 0.0, "anticipo sin IGTF")
                    exch, notes = self._notes_and_exchange(invoice)
                    if side == "ven" and nd_nc:
                        self.assertEqual([round(n.amount_total, 2) for n in notes], [1343.30],
                                         "Una nota por el diferencial real del anticipo.")
                        self.assertEqual(notes.mapped("date"), [self.d_pay1],
                                         "La nota lleva la fecha de la factura (la más reciente), no la del anticipo.")
                        self.assertFalse(exch, "Con nota no debe quedar asiento de diferencial.")
                    else:
                        self.assertFalse(notes)
                        bs, _n = self._exchange(invoice)
                        self.assertAlmostEqual(bs, 1343.30, delta=0.05)
                        for move in exch:
                            self.assertFalse(
                                move.line_ids.filtered(lambda l: l.account_id.is_advance_account),
                                "El diferencial no debe caer contra la cuenta de anticipo.",
                            )
                    self.assertAlmostEqual(self._advance_accounts_balance(), 0.0, delta=0.02,
                                           msg="La cuenta de anticipo debe cerrar en cero.")
            with self.subTest(side=side, caso="mismo día"), self.env.cr.savepoint():
                advance = self._advance(side, "USD", self.currency_usd, self.d_pay2, 1000.0)
                invoice = self._invoice(side, self.currency_usd, date=self.d_pay2)
                self._apply_advance(invoice, advance)
                self._assert_igtf_state(invoice, ("paid", "in_payment"), 0.0, "anticipo el mismo día")
                exch, notes = self._notes_and_exchange(invoice)
                self.assertFalse(exch or notes, "El mismo día no hay diferencial.")
                self.assertAlmostEqual(self._advance_accounts_balance(), 0.0, delta=0.02)
