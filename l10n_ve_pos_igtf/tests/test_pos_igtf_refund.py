"""IGTF en reembolsos del PdV (tarea 88776, que consolida 88206, 88207 y 88204).

Un reembolso devuelve el IGTF COBRADO en la orden original, sin importar con
qué métodos se reembolse. Estas pruebas cubren el backend:

- ``pos.order.get_refund_igtf``: lo cobrado y lo ya reembolsado por orden.
- El tope en ``action_pos_order_paid``: nunca más IGTF que el pendiente.
- El asiento de pago de una línea de reembolso con ``include_igtf`` en un
  método SIN ``apply_igtf`` (Efectivo Bs.).

Montos redondos, en la moneda de la compañía de la fixture.
"""

from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tests import tagged

from odoo.addons.l10n_ve_pos.tests.test_pos_session_accounting_common import (
    TestPosSessionAccountingBase,
)

RATE = 36.5


class TestPosIgtfRefundCommon(TestPosSessionAccountingBase):
    """Datos y ayudas comunes, sin pruebas: cada clase concreta fija su moneda
    y su tasa del día, y no hereda las pruebas de la otra."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Cuenta de IGTF por pagar de la compañía de la fixture.
        cls.account_igtf = cls.env["account.account"].create(
            {
                "name": "C IGTF por pagar",
                "code": "210000C",
                "account_type": "liability_current",
                "company_ids": [(6, 0, [cls.company.id])],
            }
        )
        cls.company.write({"customer_account_igtf_id": cls.account_igtf.id})

    def _new_session(self):
        return self.env["pos.session"].create(
            {
                "config_id": self.config.id,
                "user_id": self.env.ref("base.user_admin").id,
            }
        )

    def _original_order(self, session, *, amount, igtf, base, name="OL/ORIG"):
        """Orden original pagada, con el IGTF cobrado (positivo)."""
        order = self._create_paid_order(
            session,
            method=self.combined_cash_method,
            amount=amount,
            tax_amount=0.0,
            invoiced=True,
            name=name,
        )
        order.write({"igtf_amount": igtf, "bi_igtf": base})
        return order

    def _refund_order(self, session, original, *, amount, igtf, base, state="draft"):
        """Reembolso (total ``amount`` positivo) de la línea de ``original``."""
        order = self.env["pos.order"].create(
            {
                "company_id": self.company.id,
                "session_id": session.id,
                "partner_id": self.company.partner_id.id,
                "pricelist_id": self.company.partner_id.property_product_pricelist.id,
                "is_refund": True,
                "foreign_amount_total": -amount,
                "foreign_currency_rate": RATE,
                "lines": [
                    Command.create(
                        {
                            "name": "OL/REF",
                            "product_id": self.product.id,
                            "price_unit": amount,
                            "qty": -1.0,
                            "price_subtotal": -amount,
                            "price_subtotal_incl": -amount,
                            "refunded_orderline_id": original.lines[:1].id,
                        }
                    )
                ],
                "amount_total": -amount,
                "amount_tax": 0.0,
                "amount_paid": 0.0,
                "amount_return": 0.0,
                "igtf_amount": -igtf,
                "bi_igtf": -base,
                "last_order_preparation_change": "{}",
            }
        )
        if state != "draft":
            order.write({"state": state})
        return order

    def _draft_sale(self, session, *, amount, igtf, name="OL/SALE"):
        """Venta en borrador con su pago (monto + IGTF) sin marcarla pagada."""
        order = self.env["pos.order"].create(
            {
                "company_id": self.company.id,
                "session_id": session.id,
                "partner_id": self.company.partner_id.id,
                "pricelist_id": self.company.partner_id.property_product_pricelist.id,
                "foreign_amount_total": amount,
                "foreign_currency_rate": RATE,
                "lines": [
                    Command.create(
                        {
                            "name": name,
                            "product_id": self.product.id,
                            "price_unit": amount,
                            "qty": 1.0,
                            "price_subtotal": amount,
                            "price_subtotal_incl": amount,
                        }
                    )
                ],
                "amount_total": amount,
                "amount_tax": 0.0,
                "amount_paid": 0.0,
                "amount_return": 0.0,
                "igtf_amount": igtf,
                "bi_igtf": amount,
                "last_order_preparation_change": "{}",
            }
        )
        order.add_payment(
            {
                "name": f"{name}/P",
                "pos_order_id": order.id,
                "amount": amount + igtf,
                "payment_method_id": self.combined_cash_method.id,
                "payment_date": order.date_order,
                "foreign_rate": RATE,
                "foreign_amount": (amount + igtf) * RATE,
                "include_igtf": True,
                "igtf_amount": igtf,
                "foreign_igtf_amount": igtf * RATE,
            }
        )
        return order

    def _add_refund_payment(self, order, *, amount, igtf, method=None):
        """Pago negativo de reembolso que lleva ``igtf`` (positivo) de IGTF."""
        order.add_payment(
            {
                "name": "OL/REF/P",
                "pos_order_id": order.id,
                "amount": -amount,
                "payment_method_id": (method or self.combined_cash_method).id,
                "payment_date": order.date_order,
                "foreign_rate": RATE,
                "foreign_amount": -amount * RATE,
                "include_igtf": bool(igtf),
                "igtf_amount": -igtf,
                "foreign_igtf_amount": -igtf * RATE,
            }
        )
        return order.payment_ids[-1:]


@tagged("post_install", "-at_install", "l10n_ve_pos_igtf", "pos_igtf_refund")
class TestPosIgtfRefund(TestPosIgtfRefundCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Asientos de hoy a 1:1, como test_pos_change_payment_moves: la caja de
        # la fixture está en la alterna y el core convierte los pagos con la
        # tasa del día. Así los montos esperados no dependen de la conversión,
        # que se prueba aparte en TestPosIgtfPaymentMovesUsdBox.
        cls._create_rate_of_day(1.0)

    # ------------------------------------------------------------------
    # get_refund_igtf
    # ------------------------------------------------------------------
    def test_get_refund_igtf_returns_charged_and_already_refunded(self):
        """88206/88207: el IGTF cobrado y lo ya reembolsado (sin borradores)."""
        session = self._new_session()
        original = self._original_order(session, amount=30.0, igtf=0.60, base=20.0)
        # Reembolso ya validado: cuenta como reembolsado.
        self._refund_order(
            session, original, amount=9.0, igtf=0.20, base=6.0, state="paid"
        )
        # Reembolso en borrador: NO cuenta.
        self._refund_order(session, original, amount=3.0, igtf=0.10, base=3.0)

        data = self.env["pos.order"].get_refund_igtf([original.id])

        self.assertEqual(len(data), 1)
        record = data[0]
        self.assertEqual(record["id"], original.id)
        self.assertAlmostEqual(record["amount_total"], 30.0, places=2)
        self.assertAlmostEqual(record["igtf_amount"], 0.60, places=2)
        self.assertAlmostEqual(record["bi_igtf"], 20.0, places=2)
        self.assertAlmostEqual(record["refunded_amount_total"], 9.0, places=2)
        self.assertAlmostEqual(record["refunded_igtf_amount"], 0.20, places=2)
        self.assertAlmostEqual(record["refunded_bi_igtf"], 6.0, places=2)

    def test_get_refund_igtf_without_refunds(self):
        """Sin reembolsos previos, lo reembolsado es 0 y todo va positivo."""
        session = self._new_session()
        original = self._original_order(session, amount=40.0, igtf=1.20, base=40.0)

        record = self.env["pos.order"].get_refund_igtf([original.id])[0]

        self.assertAlmostEqual(record["igtf_amount"], 1.20, places=2)
        self.assertEqual(record["refunded_igtf_amount"], 0)
        self.assertEqual(record["refunded_amount_total"], 0)

    def test_get_refund_igtf_split_over_refund_lines_of_two_originals(self):
        """Un reembolso con líneas de A (30) y B (10) e IGTF 1,20: consultando
        solo A se le atribuye 3/4 (0,90), no todo el IGTF del reembolso."""
        session = self._new_session()
        original_a = self._original_order(
            session, amount=30.0, igtf=0.90, base=30.0, name="OL/A"
        )
        original_b = self._original_order(
            session, amount=10.0, igtf=0.30, base=10.0, name="OL/B"
        )
        # Se arma en borrador con las dos líneas y luego se valida, para no
        # escribir líneas sobre una orden ya pagada.
        refund = self._refund_order(
            session, original_a, amount=30.0, igtf=1.20, base=40.0
        )
        refund.write(
            {
                "lines": [
                    Command.create(
                        {
                            "name": "OL/REF/B",
                            "product_id": self.product.id,
                            "price_unit": 10.0,
                            "qty": -1.0,
                            "price_subtotal": -10.0,
                            "price_subtotal_incl": -10.0,
                            "refunded_orderline_id": original_b.lines[:1].id,
                        }
                    )
                ],
                "amount_total": -40.0,
            }
        )
        refund.write({"state": "paid"})

        record = self.env["pos.order"].get_refund_igtf([original_a.id])[0]

        self.assertAlmostEqual(record["refunded_amount_total"], 30.0, places=2)
        self.assertAlmostEqual(record["refunded_igtf_amount"], 0.90, places=2)
        self.assertAlmostEqual(record["refunded_bi_igtf"], 30.0, places=2)

    def test_get_refund_igtf_exchange_counts_prorated_original_igtf(self):
        """Un cambio con total neto positivo no aporta su propio IGTF (el de la
        venta nueva): cuenta la parte de la original que devolvió."""
        session = self._new_session()
        original = self._original_order(session, amount=30.0, igtf=0.90, base=30.0)
        exchange = self._refund_order(
            session, original, amount=30.0, igtf=0.15, base=5.0, state="paid"
        )
        exchange.write({"amount_total": 5.0, "igtf_amount": 0.15, "bi_igtf": 5.0})

        record = self.env["pos.order"].get_refund_igtf([original.id])[0]

        self.assertAlmostEqual(record["refunded_igtf_amount"], 0.90, places=2)
        self.assertAlmostEqual(record["refunded_bi_igtf"], 30.0, places=2)

    # ------------------------------------------------------------------
    # Tope en action_pos_order_paid
    # ------------------------------------------------------------------
    def test_refund_over_pending_igtf_raises(self):
        """88206: un reembolso con más IGTF que el pendiente no se paga."""
        session = self._new_session()
        original = self._original_order(session, amount=12.0, igtf=0.36, base=12.0)
        refund = self._refund_order(session, original, amount=12.0, igtf=0.50, base=12.0)
        self._add_refund_payment(refund, amount=12.50, igtf=0.50)

        with self.assertRaises(ValidationError):
            refund.action_pos_order_paid()
        self.assertNotEqual(refund.state, "paid")

    def test_refund_within_pending_igtf_is_paid(self):
        """88206: el IGTF cobrado completo, repartido en Bs., sí se paga."""
        session = self._new_session()
        original = self._original_order(session, amount=12.0, igtf=0.36, base=12.0)
        refund = self._refund_order(session, original, amount=12.0, igtf=0.36, base=12.0)
        self._add_refund_payment(refund, amount=12.36, igtf=0.36)

        refund.action_pos_order_paid()

        self.assertEqual(refund.state, "paid")

    def test_sale_with_igtf_is_paid_without_refund_cap(self):
        """Una venta normal con IGTF (sin líneas reembolsadas) no pasa por el tope."""
        session = self._new_session()
        order = self._draft_sale(session, amount=12.0, igtf=0.36)

        order.action_pos_order_paid()

        self.assertEqual(order.state, "paid")

    def test_second_refund_cannot_exceed_remaining_igtf(self):
        """Varios parciales: el segundo no puede devolver lo ya devuelto."""
        session = self._new_session()
        original = self._original_order(session, amount=30.0, igtf=0.60, base=20.0)
        self._refund_order(
            session, original, amount=20.0, igtf=0.40, base=13.0, state="paid"
        )
        # Pendiente 0,20; este reembolso intenta devolver 0,40 otra vez.
        refund = self._refund_order(session, original, amount=10.0, igtf=0.40, base=7.0)
        self._add_refund_payment(refund, amount=10.40, igtf=0.40)

        with self.assertRaises(ValidationError):
            refund.action_pos_order_paid()

    # ------------------------------------------------------------------
    # Gancho de compute_bi_igtf para la NC del PdV
    # ------------------------------------------------------------------
    def _credit_note(self, *, set_reversed=True):
        note = self.env["account.move"].create(
            {
                "move_type": "out_refund",
                "journal_id": self.invoice_journal.id,
                "partner_id": self.company.partner_id.id,
            }
        )
        if set_reversed:
            # payment_state es calculado y almacenado: se fija en SQL para
            # reproducir el estado que le deja el core a la NC del PdV.
            note.flush_recordset()
            self.env.cr.execute(
                "UPDATE account_move SET payment_state = 'reversed' WHERE id = %s",
                [note.id],
            )
            note.invalidate_recordset(["payment_state"])
        return note

    def test_igtf_base_computable_for_pos_credit_note_reversed(self):
        """La NC del PdV en 'reversed' sí calcula la base del IGTF."""
        session = self._new_session()
        note = self._credit_note()
        order = self._draft_sale(session, amount=12.0, igtf=0.36)
        order.write({"account_move": note.id})

        self.assertEqual(note.payment_state, "reversed")
        self.assertTrue(note._igtf_base_is_computable())

    def test_igtf_base_not_computable_for_non_pos_credit_note_reversed(self):
        """Una NC que no es del PdV en el mismo estado sigue sin calcularla."""
        note = self._credit_note()

        self.assertEqual(note.payment_state, "reversed")
        self.assertFalse(note._igtf_base_is_computable())

    # ------------------------------------------------------------------
    # Asiento de pago
    # ------------------------------------------------------------------
    def test_refund_payment_move_igtf_on_method_without_apply_igtf(self):
        """88206: línea de reembolso con IGTF en Efectivo Bs. (sin apply_igtf).

        Se debita la cuenta de IGTF por el IGTF devuelto y el resto va contra
        la cuenta por cobrar (la contrapartida contra la del PdV).
        """
        self.assertFalse(self.combined_cash_method.apply_igtf)
        session = self._new_session()
        original = self._original_order(session, amount=12.0, igtf=0.36, base=12.0)
        refund = self._refund_order(session, original, amount=12.0, igtf=0.36, base=12.0)
        payment = self._add_refund_payment(refund, amount=12.36, igtf=0.36)

        move = payment.with_company(self.company)._create_payment_moves()

        self.assertEqual(len(move), 1)
        igtf_lines = move.line_ids.filtered(lambda l: l.account_id == self.account_igtf)
        self.assertEqual(len(igtf_lines), 1)
        # Reembolso: el IGTF por pagar se revierte (débito).
        self.assertAlmostEqual(igtf_lines.debit, 0.36, places=2)
        self.assertAlmostEqual(igtf_lines.credit, 0.0, places=2)
        receivable_lines = move.line_ids.filtered(
            lambda l: l.account_id == self.account_receivable
        )
        self.assertEqual(len(receivable_lines), 1)
        self.assertAlmostEqual(receivable_lines.debit, 12.0, places=2)
        pos_lines = move.line_ids.filtered(
            lambda l: l.account_id == self.account_pos_receivable
        )
        self.assertAlmostEqual(sum(pos_lines.mapped("credit")), 12.36, places=2)
        # El asiento cuadra.
        self.assertAlmostEqual(sum(move.line_ids.mapped("balance")), 0.0, places=2)


@tagged("post_install", "-at_install", "l10n_ve_pos_igtf", "pos_igtf_refund")
class TestPosIgtfPaymentMovesUsdBox(TestPosIgtfRefundCommon):
    """Compañía en Bs. con la caja en USD (tarea 88204): el IGTF del pago viene
    en dólares y el asiento debe llevarlo a bolívares con la tasa del día, no
    copiar el monto en dólares a la columna de Bs."""

    company_currency_name = "VEF"
    foreign_currency_name = "USD"
    DAY_RATE = 924.3534  # Bs. por dólar

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # `rate` de USD en la compañía en Bs: dólares por bolívar.
        cls._create_rate_of_day(1 / cls.DAY_RATE)

    def _igtf_move_lines(self, move):
        igtf_line = move.line_ids.filtered(lambda l: l.account_id == self.account_igtf)
        receivable_line = move.line_ids.filtered(
            lambda l: l.account_id == self.account_receivable
        )
        pos_line = move.line_ids.filtered(
            lambda l: l.account_id == self.account_pos_receivable
        )
        self.assertEqual(len(igtf_line), 1)
        self.assertEqual(len(receivable_line), 1)
        self.assertEqual(len(pos_line), 1)
        return igtf_line, receivable_line, pos_line

    def test_sale_payment_move_converts_igtf_to_company_currency(self):
        """Venta: IGTF de 3 $ -> 3 x tasa en Bs.; el cliente lleva el resto."""
        session = self._new_session()
        order = self._draft_sale(session, amount=100.0, igtf=3.0)
        payment = order.payment_ids

        move = payment.with_company(self.company)._create_payment_moves()

        igtf_line, receivable_line, pos_line = self._igtf_move_lines(move)
        self.assertAlmostEqual(igtf_line.credit, 3.0 * self.DAY_RATE, places=2)
        self.assertAlmostEqual(
            receivable_line.credit, 100.0 * self.DAY_RATE, places=2
        )
        self.assertAlmostEqual(pos_line.debit, 103.0 * self.DAY_RATE, places=2)
        self.assertAlmostEqual(sum(move.line_ids.mapped("balance")), 0.0, places=2)

    def test_refund_payment_move_converts_igtf_to_company_currency(self):
        """Reembolso: el IGTF por pagar se revierte por 3 x tasa en Bs."""
        session = self._new_session()
        original = self._original_order(session, amount=100.0, igtf=3.0, base=100.0)
        refund = self._refund_order(session, original, amount=100.0, igtf=3.0, base=100.0)
        payment = self._add_refund_payment(refund, amount=103.0, igtf=3.0)

        move = payment.with_company(self.company)._create_payment_moves()

        igtf_line, receivable_line, pos_line = self._igtf_move_lines(move)
        self.assertAlmostEqual(igtf_line.debit, 3.0 * self.DAY_RATE, places=2)
        self.assertAlmostEqual(receivable_line.debit, 100.0 * self.DAY_RATE, places=2)
        self.assertAlmostEqual(pos_line.credit, 103.0 * self.DAY_RATE, places=2)
        self.assertAlmostEqual(sum(move.line_ids.mapped("balance")), 0.0, places=2)

    def test_sale_payment_move_uses_company_igtf_amount(self):
        """88203: con el IGTF calculado en Bs. (como la máquina fiscal) el
        asiento lo usa tal cual y la CxC lleva el resto, sin redondear la
        conversión del IGTF de la caja."""
        session = self._new_session()
        order = self._draft_sale(session, amount=100.0, igtf=3.0)
        payment = order.payment_ids
        # 3 $ x tasa = 2.772,9; la MF calcula 3 % de 92.435,34 Bs. = 2.773,06.
        payment.write({"company_igtf_amount": 2773.06})

        move = payment.with_company(self.company)._create_payment_moves()

        igtf_line, receivable_line, pos_line = self._igtf_move_lines(move)
        self.assertAlmostEqual(igtf_line.credit, 2773.06, places=2)
        self.assertAlmostEqual(
            receivable_line.credit, 103.0 * self.DAY_RATE - 2773.06, places=2
        )
        self.assertAlmostEqual(pos_line.debit, 103.0 * self.DAY_RATE, places=2)
        self.assertAlmostEqual(sum(move.line_ids.mapped("balance")), 0.0, places=2)

    def test_sale_payment_move_with_zero_company_igtf_converts_as_before(self):
        """88203: con company_igtf_amount en 0 (órdenes viejas) convierte igual
        que antes."""
        session = self._new_session()
        order = self._draft_sale(session, amount=100.0, igtf=3.0)
        payment = order.payment_ids
        self.assertEqual(payment.company_igtf_amount, 0.0)

        move = payment.with_company(self.company)._create_payment_moves()

        igtf_line, receivable_line, pos_line = self._igtf_move_lines(move)
        self.assertAlmostEqual(igtf_line.credit, 3.0 * self.DAY_RATE, places=2)
        self.assertAlmostEqual(
            receivable_line.credit, 100.0 * self.DAY_RATE, places=2
        )

    def test_get_refund_igtf_returns_company_igtf_in_company_currency(self):
        """88203: get_refund_igtf devuelve el IGTF en Bs. cobrado y el ya
        reembolsado, positivos."""
        session = self._new_session()
        original = self._original_order(session, amount=200.0, igtf=6.0, base=200.0)
        original.write({"company_igtf_amount": 5545.8})
        refund = self._refund_order(
            session, original, amount=100.0, igtf=3.0, base=100.0, state="paid"
        )
        refund.write({"company_igtf_amount": -2772.9})

        record = self.env["pos.order"].get_refund_igtf([original.id])[0]

        self.assertAlmostEqual(record["company_igtf_amount"], 5545.8, places=2)
        self.assertAlmostEqual(record["refunded_company_igtf_amount"], 2772.9, places=2)

    def test_get_refund_igtf_without_company_igtf_returns_zero(self):
        """88203: una venta sin IGTF en Bs. guardado devuelve 0 (convierte como
        antes)."""
        session = self._new_session()
        original = self._original_order(session, amount=30.0, igtf=0.60, base=20.0)

        record = self.env["pos.order"].get_refund_igtf([original.id])[0]

        self.assertEqual(record["company_igtf_amount"], 0.0)
        self.assertEqual(record["refunded_company_igtf_amount"], 0.0)


@tagged("post_install", "-at_install", "l10n_ve_pos_igtf", "pos_igtf_refund")
class TestPosIgtfRefundCreditNoteBase(TestPosIgtfRefundCommon):
    """Ruta de facturación del PdV (tarea 88776, 3.4): venta con IGTF facturada ->
    reembolso facturado -> NC conciliada con el asiento de pago del reembolso.

    ``compute_bi_igtf`` debe llenar la base del IGTF de la NC aunque el core la
    deje en ``payment_state == 'reversed'``; lo habilita la sobrescritura de
    ``_igtf_base_is_computable`` de ``l10n_ve_pos_igtf``."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Asientos de hoy a 1:1 (ver TestPosIgtfRefund): los montos esperados
        # no dependen de la conversión de moneda.
        cls._create_rate_of_day(1.0)

    def _invoice_order(self, order):
        """Factura la orden por la ruta del PdV: asiento de pago y conciliación."""
        return order.with_context(generate_pdf=False)._generate_pos_order_invoice()

    def test_credit_note_of_pos_refund_computes_igtf_base(self):
        """NC del reembolso: bi_igtf = 12.0 (base devuelta) con la NC 'reversed'."""
        session = self._new_session()
        sale = self._draft_sale(session, amount=12.0, igtf=0.36)
        invoice = self._invoice_order(sale)
        self.assertEqual(invoice.move_type, "out_invoice")
        self.assertEqual(invoice.payment_state, "paid")
        # La venta cobró 12.36: el IGTF de la factura se calcula sobre 12.0.
        self.assertAlmostEqual(invoice.bi_igtf, 12.0, places=2)

        refund = self._refund_order(session, sale, amount=12.0, igtf=0.36, base=12.0)
        self._add_refund_payment(refund, amount=12.36, igtf=0.36)
        self.assertEqual(refund.refunded_order_id, sale)
        credit_note = self._invoice_order(refund)

        self.assertEqual(credit_note.move_type, "out_refund")
        self.assertEqual(credit_note.reversed_entry_id, invoice)
        self.assertEqual(credit_note.pos_order_ids, refund)
        # La NC quedó conciliada con el asiento de pago del reembolso, que lleva
        # la línea de IGTF...
        payment_move = refund.payment_ids.account_move_id
        self.assertEqual(len(payment_move), 1)
        self.assertTrue(
            payment_move.line_ids.filtered(lambda l: l.account_id == self.account_igtf)
        )
        receivable_lines = credit_note.line_ids.filtered(
            lambda l: l.account_id == self.account_receivable
        )
        self.assertTrue(receivable_lines.matched_debit_ids or receivable_lines.matched_credit_ids)
        # ... y el core la dejó en 'reversed': sin la sobrescritura del PdV
        # no tendría base.
        self.assertEqual(credit_note.payment_state, "reversed")
        self.assertAlmostEqual(credit_note.bi_igtf, 12.0, places=2)
        self.assertAlmostEqual(credit_note.igtf_top_aply, 0.36, places=2)
        self.assertAlmostEqual(credit_note.alter_bi_igtf, 0.36, places=2)
        self.assertTrue(credit_note._igtf_base_is_computable())
