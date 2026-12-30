"""Trazabilidad orden de venta → factura → pago cuando se factura en el PdV (#15226).

``pos_sale`` no llena ``sale_line_ids`` en la factura del PdV y el PdV concilia
la factura con asientos misceláneos, sin ``account.payment``: la orden de venta
no mostraba el botón «Facturas» y la factura no mostraba sus pagos. Las pruebas
recorren el flujo real del servidor (``_process_saved_order`` con
``to_invoice``) y verifican los enlaces sin tocar cantidades ni montos.
"""

from unittest.mock import patch

from odoo import Command
from odoo.tests import new_test_user, tagged

from odoo.addons.l10n_ve_pos.tests.test_pos_line_foreign_price_backfill import (
    PosLineForeignPriceHelpers,
)
from odoo.addons.l10n_ve_pos.tests.test_pos_session_accounting_common import (
    TestPosSessionAccountingBase,
)


@tagged("post_install", "-at_install", "l10n_ve_pos_sale", "pos_sale_traceability")
class TestPosSaleTraceability(PosLineForeignPriceHelpers, TestPosSessionAccountingBase):
    """Compañía en Bs (VES) con alterna en USD, como el cliente: la caja y los
    diarios en la moneda de la compañía (así lo exige
    ``binaural_pos_multicurrency`` para los métodos en moneda alterna)."""

    company_currency_name = "VES"
    foreign_currency_name = "USD"
    sales_in_foreign = False

    RATE = 1 / 600

    def setUp(self):
        super().setUp()
        self.env.ref("l10n_ve_accountant.alternative_price_product").digits = 2
        self._create_rate_of_day(self.RATE)
        self.sale = self._sale_order([(self.product, 100.0, {})])
        self.sale_line = self.sale.order_line

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _settle_in_pos(self, sale_line=None, *, qty=1.0, refunded_line=None):
        """Orden del PdV que liquida ``sale_line`` (o reembolsa
        ``refunded_line``), cobrada por banco y facturada como en el PdV.

        La línea del reembolso no lleva la línea de venta, solo la línea que
        reembolsa: ``pos_sale`` la alcanza por ``refund_orderline_ids``."""
        sign = -1 if refunded_line else 1
        total = sign * 116.0 * qty
        order = self._order_header(
            self._new_session(),
            rate=self.RATE,
            amount_total=total,
            amount_tax=sign * 16.0 * qty,
            foreign_amount_total=total * self.RATE,
            to_invoice=True,
        )
        line_vals = self._line_vals(
            order, qty=sign * qty, foreign_price=100.0 * self.RATE
        )
        if refunded_line:
            line_vals["refunded_orderline_id"] = refunded_line.id
        else:
            line_vals["sale_order_origin_id"] = sale_line.order_id.id
            line_vals["sale_order_line_id"] = sale_line.id
        self.env["pos.order.line"].create(line_vals)
        order.add_payment(
            {
                "pos_order_id": order.id,
                "amount": total,
                "payment_method_id": self.combined_bank_method.id,
                "foreign_rate": self.RATE,
                "foreign_amount": total * self.RATE,
            }
        )
        # El albarán no es parte de la prueba: la compañía del fixture no
        # tiene el almacén completo.
        with patch.object(type(order), "_create_order_picking", lambda self: None):
            order.with_company(self.company)._process_saved_order(False)
        self.assertTrue(order.account_move, "la orden del PdV debe quedar facturada")
        return order

    # ------------------------------------------------------------------
    # Orden de venta → factura
    # ------------------------------------------------------------------
    def test_sale_order_links_to_its_pos_invoice(self):
        order = self._settle_in_pos(self.sale_line)
        invoice = order.account_move

        self.assertEqual(self.sale.invoice_count, 1)
        action = self.sale.action_view_invoice()
        self.assertEqual(action["res_id"], invoice.id)
        self.assertEqual(
            action["views"][0][0], self.env.ref("account.view_move_form").id
        )

    def test_pos_invoice_does_not_duplicate_invoiced_amounts(self):
        """El enlace no pasa por ``sale_line_ids``: ``pos_sale`` ya suma las
        líneas del PdV en lo facturado y lo pendiente por pagar."""
        order = self._settle_in_pos(self.sale_line)

        self.assertFalse(order.account_move.invoice_line_ids.sale_line_ids)
        self.assertFalse(self.sale.invoice_ids, "invoice_ids queda como en sale")
        self.assertEqual(self.sale_line.qty_invoiced, 1.0)
        self.assertAlmostEqual(self.sale_line.untaxed_amount_invoiced, 100.0)
        self.assertAlmostEqual(self.sale.amount_unpaid, 0.0)
        self.assertEqual(self.sale.invoice_status, "invoiced")

    def test_pos_refund_credit_note_is_listed(self):
        order = self._settle_in_pos(self.sale_line)
        refund = self._settle_in_pos(refunded_line=order.lines)
        credit_note = refund.account_move
        self.assertEqual(credit_note.move_type, "out_refund")

        self.assertEqual(self.sale.invoice_count, 2)
        action = self.sale.action_view_invoice()
        self.assertEqual(
            set(action["domain"][0][2]), set((order.account_move | credit_note).ids)
        )
        self.assertEqual(self.sale_line.qty_invoiced, 0.0)

    def test_sale_order_without_pos_keeps_core_behaviour(self):
        self.assertEqual(self.sale.invoice_count, 0)
        self.assertEqual(
            self.sale.action_view_invoice()["type"], "ir.actions.act_window_close"
        )

    def test_salesman_without_pos_group_sees_the_invoice(self):
        order = self._settle_in_pos(self.sale_line)
        salesman = new_test_user(
            self.env,
            login="salesman_15226",
            groups="sales_team.group_sale_salesman_all_leads",
            company_id=self.company.id,
            company_ids=[Command.set(self.company.ids)],
        )
        sale = self.sale.with_user(salesman).with_context(allowed_company_ids=self.company.ids)
        self.assertEqual(sale.invoice_count, 1)
        self.assertEqual(sale.action_view_invoice()["res_id"], order.account_move.id)

    # ------------------------------------------------------------------
    # Factura → pagos del PdV y orden de venta
    # ------------------------------------------------------------------
    def test_pos_invoice_links_to_its_pos_payments(self):
        order = self._settle_in_pos(self.sale_line)
        invoice = order.account_move
        payment = order.payment_ids

        self.assertEqual(invoice.payment_state, "paid")
        self.assertEqual(
            invoice.payment_count, 1, "en 20 el PdV crea un account.payment por método de pago"
        )
        self.assertEqual(invoice.pos_payment_count, 1)
        action = invoice.action_view_pos_payments()
        self.assertEqual(action["res_model"], "pos.payment")
        self.assertEqual(action["res_id"], payment.id)
        self.assertEqual(action["domain"], [("id", "in", payment.ids)])

    def test_pos_payments_link_survives_session_closing(self):
        order = self._settle_in_pos(self.sale_line)
        invoice = order.account_move
        session = order.session_id
        self.env.flush_all()
        self.env.cr.execute(
            "DELETE FROM pos_config_pos_payment_method_rel "
            "WHERE pos_config_id = %s AND pos_payment_method_id = %s",
            (self.config.id, self.split_cash_method.id),
        )
        self.env.invalidate_all()
        session.write({"state": "opened"})
        result = session.close_session_from_ui({})
        self.assertTrue(result["status"], result)
        self.assertEqual(session.state, "closed")

        invoice.invalidate_recordset(["pos_payment_count"])
        self.assertEqual(invoice.pos_payment_count, 1)
        self.assertEqual(invoice.action_view_pos_payments()["res_id"], order.payment_ids.id)

    def test_pos_invoice_links_back_to_the_sale_order(self):
        order = self._settle_in_pos(self.sale_line)
        invoice = order.account_move

        self.assertEqual(invoice.sale_order_count, 1)
        action = invoice.action_view_source_sale_orders()
        self.assertEqual(action["res_id"], self.sale.id)

    def test_plain_invoice_has_no_pos_links(self):
        invoice = self.env["account.move"].create(
            {
                "move_type": "out_invoice",
                "journal_id": self.invoice_journal.id,
                "partner_id": self.company.partner_id.id,
            }
        )
        self.assertEqual(invoice.pos_payment_count, 0)
        self.assertEqual(invoice.sale_order_count, 0)
