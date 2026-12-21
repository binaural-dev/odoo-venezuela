"""Tarea 88205, hoja «Matriz Bs a divisa» (M01-M25): cada fila corre con el código real y compara saldo, monto
aplicado, Bs consumidos, remanente y diferencial en Bs con lo esperado por la matriz.

Reglas que fija la matriz: Activo = el anticipo nace con el check marcado (histórico); Desactivado = nace desmarcado
(tasa de la fecha mayor); Mixto = elige el usuario. Al aplicar manda el check del pago. Con el saldo menor que el anticipo, los Bs consumidos son proporcionales al monto aplicado. El diferencial es
la pérdida (+) o ganancia (-) en Bs de los asientos de diferencial cambiario.

También cubre lo de l10n_ve_accountant que depende del cruce de anticipos: el diferencial alterno aparece en la vista
de conciliados y en el widget de pagos de la factura, con su moneda alterna."""
from freezegun import freeze_time

from odoo import fields
from odoo.addons.l10n_ve_accountant.tests.common_rates import set_rate
from odoo.tests import tagged

from . import test_revalorize_alter_advance_wizard as _w

_Base = _w.TestRevalorizeAlterAdvanceWizard
D_LATE = "2026-12-09"
D_OLD = "2026-10-27"

# id: (modo, check marcado -solo Mixto-, elección en el wizard, moneda, cliente/proveedor, monto factura,
#      fecha factura, fecha anticipo, esperado: saldo, aplicado, Bs consumidos, remanente Bs, diferencial Bs)
ROWS = {
    "M01": ("inactive", None, None, "USD", "c", 21.64, _w.D_INV, _w.D_ADV, (10.82, 10.82, 10000.0, 0.0, 0.0)),
    "M02": ("active", None, None, "USD", "c", 21.64, _w.D_INV, _w.D_ADV, (10.39, 11.25, 10000.0, 0.0, 398.98)),
    "M03": ("mixed", True, None, "USD", "c", 21.64, _w.D_INV, _w.D_ADV, (10.39, 11.25, 10000.0, 0.0, 398.98)),
    "M04": ("mixed", True, "revalorized", "USD", "c", 21.64, _w.D_INV, _w.D_ADV, (10.82, 10.82, 10000.0, 0.0, 0.0)),
    "M05": ("mixed", False, None, "USD", "c", 21.64, _w.D_INV, _w.D_ADV, (10.82, 10.82, 10000.0, 0.0, 0.0)),
    "M06": ("mixed", False, "historic", "USD", "c", 21.64, _w.D_INV, _w.D_ADV, (10.39, 11.25, 10000.0, 0.0, 398.98)),
    "M08": ("inactive", None, None, "EUR", "c", 20.0, _w.D_INV, _w.D_ADV, (10.12, 9.88, 10000.0, 0.0, 0.0)),
    "M09": ("active", None, None, "EUR", "c", 20.0, _w.D_INV, _w.D_ADV, (9.9, 10.1, 10000.0, 0.0, 218.5)),
    "M10": ("mixed", True, "revalorized", "EUR", "c", 20.0, _w.D_INV, _w.D_ADV, (10.12, 9.88, 10000.0, 0.0, 0.0)),
    "M11": ("mixed", False, "historic", "EUR", "c", 20.0, _w.D_INV, _w.D_ADV, (9.9, 10.1, 10000.0, 0.0, 218.5)),
    "M12": ("inactive", None, None, "USD", "c", 5.0, _w.D_INV, _w.D_ADV, (0.0, 5.0, 4621.07, 5378.93, 0.7)),
    "M13": ("active", None, None, "USD", "c", 5.0, _w.D_INV, _w.D_ADV, (0.0, 5.0, 4444.44, 5555.56, 177.33)),
    "M16": ("inactive", None, None, "USD", "p", 101.65, D_OLD, D_LATE, (90.98, 10.67, 10000.0, 0.0, 532.49)),
    "M17": ("active", None, None, "USD", "p", 101.65, D_OLD, D_LATE, (90.98, 10.67, 10000.0, 0.0, 532.49)),
    "M18": ("mixed", False, None, "USD", "p", 101.65, D_OLD, D_LATE, (90.98, 10.67, 10000.0, 0.0, 532.49)),
    "M19": ("mixed", True, None, "USD", "p", 101.65, D_OLD, D_LATE, (90.98, 10.67, 10000.0, 0.0, 532.49)),
    "M20": ("inactive", None, None, "EUR", "p", 50.0, _w.D_INV, D_LATE, (40.17, 9.83, 10000.0, 0.0, 54.67)),
}


@tagged("l10n_ve_igtf", "-at_install", "post_install", "revalorize_alter")
class TestRevalorizeAlterMatrix(_Base):

    # Solo los montajes y helpers se heredan, no las pruebas.
    for _n in dir(_Base):
        if _n.startswith("test_"):
            locals()[_n] = None
    del _n

    def setUp(self):
        super().setUp()
        for d, r in ((D_LATE, 937.3539), ("2026-12-31", 937.3539), (D_OLD, 887.302), ("2026-11-25", 922.5637)):
            set_rate(self.env, self.usd, fields.Date.to_date(d), self.company, r)
        for d, r in ((_w.D_ADV, 989.719), (_w.D_INV, 1011.7325), (_w.D_EOM, 1011.7325),
                     (D_LATE, 1017.3383), ("2026-12-31", 1017.3383)):
            set_rate(self.env, self.eur, fields.Date.to_date(d), self.company, r)

    # --- medidas ---------------------------------------------------------------------------------------------
    def _loss_bs(self):
        """Pérdida (+) / ganancia (-) en Bs acumulada en los asientos de diferencial cambiario."""
        lines = self.env["account.move.line"].search([
            ("partner_id", "=", self.partner.id),
            ("move_id.journal_id", "=", self.company.currency_exchange_journal_id.id),
            ("parent_state", "=", "posted"), ("account_type", "in", ("expense", "income_other"))])
        return round(sum(lines.mapped("balance")), 2)

    def _measure(self, invoice, payment, before_loss=0.0, advance_bs=10000.0):
        remnant = abs(self._advance_line(payment).amount_residual)
        return (invoice.amount_residual, advance_bs - remnant, remnant, self._loss_bs() - before_loss)

    def _check(self, tag, invoice, payment, expected, L, before_loss=0.0, advance_bs=10000.0):
        saldo, aplicado, consumido, remanente, diferencial = expected
        got_s, got_t, got_u, got_v = self._measure(invoice, payment, before_loss, advance_bs)
        self.assertAlmostEqual(got_s, saldo, 2, f"{tag}: saldo de la factura")
        self.assertAlmostEqual(L - got_s, aplicado, 2, f"{tag}: monto aplicado")
        self.assertAlmostEqual(got_t, consumido, 2, f"{tag}: Bs consumidos del anticipo")
        self.assertAlmostEqual(got_u, remanente, 2, f"{tag}: remanente del anticipo")
        self.assertAlmostEqual(got_v, diferencial, 2, f"{tag}: diferencial en Bs")

    def _run_row(self, tag):
        mode, marked, choice, cur, kind, price, dinv, dadv, expected = ROWS[tag]
        ccy = self.usd if cur == "USD" else self.eur
        payment_type = "inbound" if kind == "c" else "outbound"
        move_type = "out_invoice" if kind == "c" else "in_invoice"
        reval = None if marked is None else (not marked)
        payment = self._advance(mode, revalorize=reval, date=dadv, payment_type=payment_type)
        invoice = self._invoice(dinv, price, currency=ccy, move_type=move_type)
        content = self._widget_line(invoice, payment)
        self.assertEqual(bool(content["revalorize_wizard"]), mode == "mixed", f"{tag}: el wizard solo se abre en Mixto")
        L = invoice.amount_residual
        self._apply(invoice, payment, choice=choice)
        self._check(tag, invoice, payment, expected, L)

    # --- filas con un anticipo y una factura -------------------------------------------------------------------
    def test_matrix_rows(self):
        """M01-M20 salvo las encadenadas (M14, M15) y la cancelación (M07)."""
        for tag in ROWS:
            with self.subTest(row=tag):
                try:
                    with self.env.cr.savepoint():
                        self._run_row(tag)
                        raise _Rollback()
                except _Rollback:
                    self.env.invalidate_all()

    # --- encadenadas -------------------------------------------------------------------------------------------
    def test_m07_cancel_wizard(self):
        payment = self._advance("mixed", revalorize=False)
        invoice = self._invoice_bs()
        wizard = self._open_wizard(invoice, payment)
        self.assertEqual(wizard.choice, "historic")
        self.assertAlmostEqual(invoice.amount_residual, 21.64, 2)
        self.assertAlmostEqual(abs(self._advance_line(payment).amount_residual), 10000.0, 2)

    def test_m14_remnant_to_second_invoice(self):
        """M14: el remanente de M12 (5.378,93 Bs) se valora a la tasa de la fecha mayor (09/12, 937,3539)."""
        payment = self._advance("inactive")
        self._apply(self._invoice_bs(price=5.0), payment)
        invoice = self._invoice(D_LATE, 30.0, currency=self.usd)
        before = self._loss_bs()
        L = invoice.amount_residual
        self._apply(invoice, payment)
        self._check("M14", invoice, payment, (24.26, 5.74, 5378.93, 0.0, 0.0), L, before, advance_bs=5378.93)

    def test_m15_two_advances_same_invoice(self):
        """M15a: primer anticipo revalorizado; M15b: segundo histórico en la misma factura."""
        pa = self._advance("mixed", amount=5000.0, revalorize=True)
        pb = self._advance("mixed", amount=5000.0, revalorize=False)
        invoice = self._invoice_bs()
        L = invoice.amount_residual
        self._apply(invoice, pa)
        self._check("M15a", invoice, pa, (16.23, 5.41, 5000.0, 0.0, 0.0), L, advance_bs=5000.0)
        L = invoice.amount_residual
        before = self._loss_bs()
        self._apply(invoice, pb)
        self._check("M15b", invoice, pb, (10.61, 5.62, 5000.0, 0.0, 194.87), L, before, advance_bs=5000.0)

    # --- día de aplicación, Fecha de tasa, desaplicar y cambios de configuración ----------------------------
    def test_m21_apply_other_day_same_result(self):
        payment = self._advance("inactive")
        invoice = self._invoice_bs()
        L = invoice.amount_residual
        with freeze_time("2026-11-27"):
            self._apply(invoice, payment)
        self._check("M21", invoice, payment, (10.82, 10.82, 10000.0, 0.0, 0.0), L)

    def test_m22_fecha_de_tasa_different_from_fiscal_date(self):
        """La «Fecha de tasa» de la factura (25/11, 922,5637) manda: 10.000 / 922,5637 = 10,84."""
        payment = self._advance("inactive")
        invoice = self._invoice_bs(date="2026-11-25")
        L = invoice.amount_residual
        self.assertAlmostEqual(self._widget_line(invoice, payment)["amount"], 10.84, 2)
        self._apply(invoice, payment)
        self._check("M22", invoice, payment, (10.80, 10.84, 10000.0, 0.0, 0.0), L)

    def test_m23_unapply(self):
        payment = self._advance("mixed", revalorize=True)
        invoice = self._invoice_bs()
        L = invoice.amount_residual
        self._apply(invoice, payment, choice="revalorized")
        self._check("M23", invoice, payment, (10.82, 10.82, 10000.0, 0.0, 0.0), L)
        rp = invoice.line_ids.filtered(lambda l: l.account_type in ("asset_receivable", "liability_payable"))
        invoice.js_remove_outstanding_partial((rp.matched_credit_ids | rp.matched_debit_ids)[:1].id)
        self.assertAlmostEqual(invoice.amount_residual, L, 2)
        self.assertEqual(invoice.payment_state, "not_paid")
        self.assertFalse(self._advance_line(payment).reconciled)
        self.assertAlmostEqual(abs(self._advance_line(payment).amount_residual), 10000.0, 2)

    def test_m24_config_change_after_applying(self):
        payment = self._advance("inactive")
        invoice = self._invoice_bs()
        self._apply(invoice, payment)
        self.company.revalorize_alter_mode = "active"
        invoice.invalidate_recordset()
        self.assertAlmostEqual(invoice.amount_residual, 10.82, 2)

    def test_m25_config_change_before_applying(self):
        """El pago dice histórico (marcado) y la compañía pasa a Desactivado antes de aplicar: manda el check del
        pago, se aplica el histórico (igual que M03)."""
        payment = self._advance("mixed", revalorize=False)
        self.assertTrue(payment.keep_alter_value_vef)
        self.company.revalorize_alter_mode = "inactive"
        invoice = self._invoice_bs()
        content = self._widget_line(invoice, payment)
        self.assertFalse(content["revalorize_wizard"])
        L = invoice.amount_residual
        self._apply(invoice, payment)
        self._check("M25", invoice, payment, (10.39, 11.25, 10000.0, 0.0, 398.98), L)

    # --- l10n_ve_accountant: el diferencial alterno se ve en conciliados y en el widget de la factura -----------
    def _revalorized_invoice(self):
        payment = self._advance("inactive")
        invoice = self._invoice_bs()
        cross = self._apply(invoice, payment)
        entry = self.env["account.move"].search([("l10n_ve_exchange_foreign_diff_entry", "=", True),
                                                 ("l10n_ve_exchange_foreign_source_move_id", "=", payment.move_id.id)])
        self.assertTrue(entry, "el cruce de un anticipo en Bs a la tasa mayor genera el diferencial alterno")
        return invoice, payment, cross, entry

    def test_alt_diff_shows_in_reconciled_items(self):
        invoice, payment, cross, entry = self._revalorized_invoice()
        rp = invoice.line_ids.filtered(lambda l: l.account_type in ("asset_receivable", "liability_payable"))
        for origin in (rp, cross.line_ids[:1], self._advance_line(payment), entry.line_ids[:1]):
            ids = self.env["account.move.line"].search(origin.open_reconcile_view()["domain"]).move_id
            self.assertIn(entry, ids, "El asiento de diferencial alterno aparece en los apuntes conciliados")
        # Desde la factura y desde el cruce también se ve la cadena completa
        cross_rp = cross.line_ids.filtered(lambda l: l.account_type in ("asset_receivable", "liability_payable"))
        for origin in (rp, cross_rp):
            ids = self.env["account.move.line"].search(origin.open_reconcile_view()["domain"]).move_id
            self.assertIn(invoice, ids)

    def test_alt_diff_row_in_payments_widget_keeps_alternate_currency(self):
        invoice, payment, cross, entry = self._revalorized_invoice()
        invoice.invalidate_recordset()
        widget = invoice.invoice_payments_widget
        self.assertFalse([c for c in widget["content"] if c.get("move_id") == entry.id])
        info = widget.get("l10n_ve_foreign_exchange_info")
        self.assertTrue(info, "El diferencial alterno aparece en el widget de pagos")
        self.assertTrue(set(info["line_ids"]) & set(entry.line_ids.ids))
        self.assertAlmostEqual(abs(info["exchange_amount"]), 0.43, 2)
        self.assertIn("0,43", info["exchange_amount_formatted"].replace(".", ","))
        self.assertNotIn("Bs", info["exchange_amount_formatted"])

    def test_alt_diff_disappears_when_unapplied(self):
        invoice, payment, cross, entry = self._revalorized_invoice()
        rp = invoice.line_ids.filtered(lambda l: l.account_type in ("asset_receivable", "liability_payable"))
        invoice.js_remove_outstanding_partial((rp.matched_credit_ids | rp.matched_debit_ids)[:1].id)
        invoice.invalidate_recordset()
        content = (invoice.invoice_payments_widget or {}).get("content", [])
        self.assertFalse([c for c in content if c.get("move_id") == entry.id])


class _Rollback(Exception):
    """Deshace el montaje de cada fila de la matriz (savepoint) sin marcar la prueba como fallida."""
