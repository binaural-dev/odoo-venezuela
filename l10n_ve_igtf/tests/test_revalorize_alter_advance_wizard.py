import re

from odoo import Command, fields
from odoo.tests import Form, tagged

from odoo.addons.l10n_ve_accountant.tests.common_rates import set_rate

from .common_currency import CurrencyFixtureCommon

D_ADV = "2026-10-31"      # fecha del anticipo, tasa histórica 889,2553
D_INV = "2026-11-26"      # fecha de factura y Fecha de tasa, tasa 924,3534
D_NEXT = "2026-11-27"     # día posterior, tasa 926,3592
R_ADV, R_INV, R_NEXT = 889.2553, 924.3534, 926.3592
D_EOM = "2026-11-30"      # fin de mes: lo piden los asientos de diferencial al conciliar


@tagged("l10n_ve_igtf", "-at_install", "post_install", "revalorize_alter")
class TestRevalorizeAlterAdvanceWizard(CurrencyFixtureCommon):
    """Tarea 88205, casos C (16-21), D (22-26), E (27-30): anticipo en Bs (VEF) cruzado contra una factura en
    OTRA moneda (USD) desde el wizard. VEF contra VEF no revaloriza. Se comparan los asientos NATIVOS (balance, Bs)
    y los ALTERNOS (foreign_balance)."""

    def setUp(self):
        super().setUp()
        for date, rate in ((D_ADV, R_ADV), (D_INV, R_INV), (D_NEXT, R_NEXT), (D_EOM, R_NEXT)):
            set_rate(self.env, self.usd, fields.Date.to_date(date), self.company, rate)
        Account = self.env["account.account"]
        ids = [Command.set([self.company.id])]
        self.adv_customer = Account.create({
            "name": "Anticipo cliente 88205", "code": "2301C88", "account_type": "liability_current",
            "reconcile": True, "is_advance_account": True, "company_ids": ids})
        self.adv_supplier = Account.create({
            "name": "Anticipo proveedor 88205", "code": "1301P88", "account_type": "asset_current",
            "reconcile": True, "is_advance_account": True, "company_ids": ids})
        self.partner.write({
            "default_advance_customer_account_id": self.adv_customer.id,
            "default_advance_supplier_account_id": self.adv_supplier.id,
        })
        self.company.write({
            "advance_customer_account_id": self.adv_customer.id,
            "advance_supplier_account_id": self.adv_supplier.id,
            "advance_payment_igtf_journal_id": self.env["account.journal"].create({
                "name": "Cruce anticipos 88205", "type": "general", "code": "CRU88",
                "company_id": self.company.id}).id,
        })

    # --- helpers --------------------------------------------------------------------------------
    def _advance(self, mode, amount=10000.0, payment_type="inbound", revalorize=None, date=D_ADV, journal=None):
        self.company.revalorize_alter_mode = mode
        form = Form(self.env["account.payment"].with_context(
            default_payment_type=payment_type,
            default_partner_type="customer" if payment_type == "inbound" else "supplier",
            default_is_advance_payment=True))
        form.partner_id = self.partner
        form.journal_id = journal or self.bank["VEF"]
        form.amount = amount
        form.date = date
        if revalorize is not None and mode == "mixed":
            form.revalorize_alter_vef = revalorize
        payment = form.save()
        payment.action_post()
        return payment

    def _advance_line(self, payment):
        return payment.move_id.line_ids.filtered(lambda l: l.account_id.is_advance_account)

    def _invoice_bs(self, price=21.64, date=D_INV, move_type="out_invoice"):
        """Factura en USD (otra moneda que VEF): 21,64 USD = 20.000 Bs a la tasa 924,3534 de su Fecha de tasa."""
        return self._invoice(date, price, currency=self.usd, move_type=move_type)

    def _widget_line(self, invoice, payment):
        widget = invoice.invoice_outstanding_credits_debits_widget_advance_payment
        return next(c for c in widget["content"] if c["payment_id"] == payment.id)

    def _open_wizard(self, invoice, payment):
        content = self._widget_line(invoice, payment)
        self.assertTrue(content["revalorize_wizard"], "El anticipo en Bs debe abrir el wizard")
        action = invoice.action_open_revalorize_wizard(content["id"])
        return self.env[action["res_model"]].browse(action["res_id"])

    def test_16a_wizard_action_is_loadable_by_the_web_client(self):
        """El cliente web exige `views` en una acción de ventana (sin ella: «Cannot read properties of undefined»)."""
        payment = self._advance("active")
        invoice = self._invoice_bs()
        action = invoice.action_open_revalorize_wizard(self._widget_line(invoice, payment)["id"])
        self.assertEqual(action["type"], "ir.actions.act_window")
        self.assertEqual(action["views"], [(False, "form")])
        self.assertEqual(action["target"], "new")

    def _apply(self, invoice, payment, choice=None):
        wizard = self._open_wizard(invoice, payment)
        with Form(wizard) as form:
            if choice:
                form.choice = choice
        wizard.action_apply()
        cross = payment.advanced_move_ids or self.env["account.move"].search(
            [("origin_payment_advanced_payment_id", "=", payment.id), ("is_advance_move", "=", True)])
        return cross

    def _assert_cross_entry(self, cross, usd, date, bs=10000.0):
        """Asiento de cruce: cuadra en Bs y en moneda alterna; las líneas llevan los Bs y el monto alterno esperado."""
        self.assertEqual(len(cross), 1)
        self.assertEqual(cross.state, "posted")
        self.assertEqual(str(cross.date), date)
        self.assertAlmostEqual(sum(cross.line_ids.mapped("balance")), 0.0, 2)
        self.assertAlmostEqual(sum(cross.line_ids.mapped("foreign_balance")), 0.0, 2)
        for line in cross.line_ids:
            self.assertAlmostEqual(abs(line.balance), bs, 2, "Los Bs del anticipo no cambian")
            self.assertAlmostEqual(abs(line.foreign_balance), usd, 2, f"alterno de {line.name}")

    # --- C. Activo / Desactivado -----------------------------------------------------------------
    def test_16_active_wizard_only_revalorized(self):
        payment = self._advance("active")
        invoice = self._invoice_bs()
        wizard = self._open_wizard(invoice, payment)
        self.assertTrue(wizard.show_revalorized)
        self.assertFalse(wizard.show_historic)
        self.assertAlmostEqual(wizard.amount_bs, 10000.0)
        self.assertAlmostEqual(wizard.historic_rate, R_ADV, 4)
        self.assertAlmostEqual(wizard.invoice_rate, R_INV, 4)
        self.assertAlmostEqual(wizard.amount_revalorized, 10.82, 2)
        self.assertEqual(wizard.choice, "revalorized")

    def test_17_active_apply_revalorized(self):
        payment = self._advance("active")
        invoice = self._invoice_bs()
        cross = self._apply(invoice, payment)
        self.assertAlmostEqual(invoice.amount_residual, 10.82, 2)
        self._assert_cross_entry(cross, 10.82, D_INV)
        self.assertTrue(self._advance_line(payment).reconciled, "El anticipo queda totalmente aplicado")

    def test_18_inactive_wizard_only_historic(self):
        payment = self._advance("inactive")
        invoice = self._invoice_bs()
        wizard = self._open_wizard(invoice, payment)
        self.assertTrue(wizard.show_historic)
        self.assertFalse(wizard.show_revalorized)
        self.assertAlmostEqual(wizard.amount_historic, 11.25, 2)
        self.assertEqual(wizard.choice, "historic")

    def test_19_inactive_apply_historic(self):
        payment = self._advance("inactive")
        invoice = self._invoice_bs()
        cross = self._apply(invoice, payment)
        self.assertAlmostEqual(invoice.amount_residual, 10.39, 2)
        self._assert_cross_entry(cross, 11.25, D_ADV)

    def test_20_cancel_wizard_applies_nothing(self):
        payment = self._advance("mixed")
        invoice = self._invoice_bs()
        self._open_wizard(invoice, payment)  # el usuario cancela: no se llama a action_apply
        self.assertAlmostEqual(invoice.amount_residual, 21.64, 2)
        self.assertFalse(self._advance_line(payment).reconciled)
        self.assertFalse(payment.advanced_move_ids)

    def test_21_advance_bigger_than_invoice(self):
        payment = self._advance("active")
        invoice = self._invoice_bs(price=5.41)
        self._apply(invoice, payment)
        self.assertEqual(invoice.payment_state, "paid")
        remnant = self._advance_line(payment)
        self.assertFalse(remnant.reconciled)
        self.assertAlmostEqual(abs(remnant.amount_residual), 5000.0, 2)

    # --- D. Mixto ----------------------------------------------------------------------------------
    def test_22_mixed_two_options_historic_preselected(self):
        payment = self._advance("mixed", revalorize=False)
        wizard = self._open_wizard(self._invoice_bs(), payment)
        self.assertTrue(wizard.show_revalorized and wizard.show_historic)
        self.assertAlmostEqual(wizard.amount_revalorized, 10.82, 2)
        self.assertAlmostEqual(wizard.amount_historic, 11.25, 2)
        self.assertEqual(wizard.choice, "historic")

    def test_23_mixed_preselection_follows_payment(self):
        payment = self._advance("mixed", revalorize=True)
        wizard = self._open_wizard(self._invoice_bs(), payment)
        self.assertEqual(wizard.choice, "revalorized")
        self.assertTrue(wizard.show_historic)

    def test_24_mixed_change_to_revalorized(self):
        payment = self._advance("mixed", revalorize=False)
        invoice = self._invoice_bs()
        cross = self._apply(invoice, payment, choice="revalorized")
        self.assertAlmostEqual(invoice.amount_residual, 10.82, 2)
        self._assert_cross_entry(cross, 10.82, D_INV)

    def test_25_mixed_apply_historic(self):
        payment = self._advance("mixed", revalorize=False)
        invoice = self._invoice_bs()
        cross = self._apply(invoice, payment, choice="historic")
        self.assertAlmostEqual(invoice.amount_residual, 10.39, 2)
        self._assert_cross_entry(cross, 11.25, D_ADV)

    def test_26_mixed_two_advances_different_options(self):
        p1 = self._advance("mixed", amount=5000.0, revalorize=True)
        p2 = self._advance("mixed", amount=5000.0, revalorize=False)
        invoice = self._invoice_bs()
        c1 = self._apply(invoice, p1, choice="revalorized")
        c2 = self._apply(invoice, p2, choice="historic")
        self.assertAlmostEqual(invoice.amount_residual, 10.61, 2)
        self._assert_cross_entry(c1, 5.41, D_INV, bs=5000.0)
        self._assert_cross_entry(c2, 5.62, D_ADV, bs=5000.0)

    # --- E. Proveedor y fuera de la regla ------------------------------------------------------------
    def test_27_supplier_active(self):
        payment = self._advance("active", payment_type="outbound")
        invoice = self._invoice_bs(move_type="in_invoice")
        cross = self._apply(invoice, payment)
        self.assertAlmostEqual(invoice.amount_residual, 10.82, 2)
        self._assert_cross_entry(cross, 10.82, D_INV)

    def test_28_supplier_mixed_historic(self):
        payment = self._advance("mixed", payment_type="outbound", revalorize=False)
        invoice = self._invoice_bs(move_type="in_invoice")
        wizard = self._open_wizard(invoice, payment)
        self.assertTrue(wizard.show_revalorized and wizard.show_historic)
        cross = self._apply(invoice, payment, choice="historic")
        self._assert_cross_entry(cross, 11.25, D_ADV)

    def test_29a_vef_against_vef_no_wizard(self):
        """VEF contra VEF no hay revalorización: ni wizard ni fecha distinta en el cruce."""
        payment = self._advance("active")
        # Factura en Bs: fixture de datos (no es lo que se prueba), por eso se crea directo
        invoice = self.env["account.move"].create({
            "move_type": "out_invoice", "partner_id": self.partner.id, "journal_id": self.sale_journal.id,
            "invoice_date": D_INV, "currency_id": self.vef.id,
            "invoice_line_ids": [Command.create({"product_id": self.product.id, "quantity": 1, "price_unit": 20000.0})],
        })
        invoice.with_context(move_action_post_alert=True).action_post()
        widget = invoice.invoice_outstanding_credits_debits_widget_advance_payment
        content = next(c for c in widget["content"] if c["payment_id"] == payment.id)
        self.assertFalse(content["revalorize_wizard"])
        invoice.js_assign_outstanding_line(content["id"])
        cross = self.env["account.move"].search(
            [("origin_payment_advanced_payment_id", "=", payment.id), ("is_advance_move", "=", True)])
        self.assertEqual(len(cross), 1)
        self.assertEqual(str(cross.date), D_ADV, "VEF contra VEF: el cruce conserva la fecha del anticipo")

    def test_29_usd_advance_no_wizard(self):
        payment = self._advance("active", amount=11.25, journal=self.bank["USD"])
        invoice = self._invoice_bs()
        widget = invoice.invoice_outstanding_credits_debits_widget_advance_payment
        content = next(c for c in widget["content"] if c["payment_id"] == payment.id)
        self.assertFalse(content["revalorize_wizard"], "Solo VEF: un anticipo en USD no abre el wizard")

    def test_30_plain_credit_no_wizard(self):
        line = self._outstanding_line(self.bank["VEF"], 10000.0, self.vef, D_ADV)
        invoice = self._invoice_bs()
        widget = invoice.invoice_outstanding_credits_debits_widget or {}
        self.assertTrue(any(c["id"] == line.id for c in widget.get("content", [])))
        advance = invoice.invoice_outstanding_credits_debits_widget_advance_payment
        self.assertFalse(advance and any(c["id"] == line.id for c in advance["content"]))

    # --- F. Anticipos estáticos, desaplicar y cambios de configuración (31-37) ------------------------
    def test_31_advance_bs_static_only_alter_changes(self):
        """Los Bs del anticipo no cambian con la tasa del día; solo cambia su equivalente revalorizado."""
        payment = self._advance("active")
        line = self._advance_line(payment)
        self.assertAlmostEqual(abs(line.amount_residual), 10000.0, 2)
        invoice = self._invoice_bs()
        before = self._open_wizard(invoice, payment)
        self.assertAlmostEqual(before.amount_bs, 10000.0, 2)
        self.assertAlmostEqual(before.amount_revalorized, 10.82, 2)
        # Cambia la tasa del día siguiente: ni los Bs ni el revalorizado a la Fecha de tasa de la factura se mueven
        set_rate(self.env, self.usd, fields.Date.to_date(D_NEXT), self.company, 950.0)
        after = self._open_wizard(invoice, payment)
        self.assertAlmostEqual(after.amount_bs, 10000.0, 2)
        self.assertAlmostEqual(after.amount_revalorized, 10.82, 2)
        self.assertAlmostEqual(after.amount_historic, 11.25, 2)

    def test_34_revalorized_rate_is_invoice_rate_date(self):
        """El revalorizado usa la tasa de la «Fecha de tasa» de la factura (924,3534 -> 10,82), no la del día
        de aplicación (926,3592 -> 10,79)."""
        payment = self._advance("active")
        wizard = self._open_wizard(self._invoice_bs(), payment)
        self.assertEqual(str(wizard.invoice_date), D_INV)
        self.assertAlmostEqual(wizard.invoice_rate, R_INV, 4)
        self.assertAlmostEqual(wizard.amount_revalorized, 10.82, 2)
        self.assertNotAlmostEqual(wizard.amount_revalorized, 10.79, 2)

    def test_35_unapply_restores_invoice_and_advance(self):
        payment = self._advance("active")
        invoice = self._invoice_bs()
        cross = self._apply(invoice, payment)
        self.assertAlmostEqual(invoice.amount_residual, 10.82, 2)
        rp_line = invoice.line_ids.filtered(lambda l: l.account_type in ("asset_receivable", "liability_payable"))
        partial = rp_line.matched_credit_ids | rp_line.matched_debit_ids
        self.assertTrue(partial)
        invoice.js_remove_outstanding_partial(partial[:1].id)
        self.assertAlmostEqual(invoice.amount_residual, 21.64, 2)
        self.assertEqual(invoice.payment_state, "not_paid")
        self.assertEqual(cross.state, "cancel", "El asiento de cruce se cancela al desaplicar")
        self.assertFalse(self._advance_line(payment).reconciled)
        self.assertAlmostEqual(abs(self._advance_line(payment).amount_residual), 10000.0, 2)

    def test_36_config_change_before_applying_uses_current_mode(self):
        """Anticipo creado en Mixto (histórico); se cambia a Activo y luego se aplica: el wizard muestra solo el
        revalorizado (configuración vigente al aplicar)."""
        payment = self._advance("mixed", revalorize=False)
        self.company.revalorize_alter_mode = "active"
        wizard = self._open_wizard(self._invoice_bs(), payment)
        self.assertTrue(wizard.show_revalorized)
        self.assertFalse(wizard.show_historic)
        self.assertEqual(wizard.choice, "revalorized")

    def test_37_config_change_after_applying_keeps_application(self):
        payment = self._advance("active")
        invoice = self._invoice_bs()
        cross = self._apply(invoice, payment)
        self.company.revalorize_alter_mode = "inactive"
        invoice.invalidate_recordset()
        self.assertAlmostEqual(invoice.amount_residual, 10.82, 2)
        self._assert_cross_entry(cross, 10.82, D_INV)

    # --- Asientos alternos y de diferencial cambiario (nativo y alterno), también con parciales a fechas distintas ---
    def _chain_moves(self, invoice, payments):
        """Asientos del pago, del cruce y los de diferencial ligados por conciliación."""
        moves = invoice | sum((p.move_id for p in payments), self.env["account.move"])
        moves |= self.env["account.move"].search(
            [("origin_payment_advanced_payment_id", "in", [p.id for p in payments]), ("is_advance_move", "=", True)])
        for _i in range(3):
            lines = moves.mapped("line_ids")
            moves |= lines.mapped("matched_debit_ids.debit_move_id.move_id")
            moves |= lines.mapped("matched_credit_ids.credit_move_id.move_id")
            moves |= lines.mapped("matched_debit_ids.exchange_move_id")
            moves |= lines.mapped("matched_credit_ids.exchange_move_id")
        return moves

    def _assert_advance_account_balanced(self, invoice, payments):
        """La cuenta de anticipo queda en cero y conciliada en Bs Y en moneda alterna: lo que difiere entre el anticipo
        y su cruce lo absorbe el asiento de diferencial cambiario ALTERNO."""
        moves = self._chain_moves(invoice, payments)
        lines = moves.mapped("line_ids").filtered(lambda l: l.account_id == self.adv_customer)
        self.assertAlmostEqual(sum(lines.mapped("balance")), 0.0, 2)
        self.assertAlmostEqual(sum(lines.mapped("foreign_balance")), 0.0, 2, "alterno de la cuenta de anticipo")
        self.assertTrue(all(lines.mapped("reconciled")))
        for move in moves:
            self.assertAlmostEqual(sum(move.line_ids.mapped("balance")), 0.0, 2, move.name)
            self.assertAlmostEqual(sum(move.line_ids.mapped("foreign_balance")), 0.0, 2, move.name)

    def _assert_invoice_residuals_consistent(self, invoice, usd_expected):
        """El saldo en USD de la factura es el esperado y su saldo en Bs es ese USD a la tasa de la factura."""
        self.assertAlmostEqual(invoice.amount_residual, usd_expected, 2)
        self.assertAlmostEqual(abs(invoice.amount_residual_signed), usd_expected * R_INV, delta=2.0)

    def test_40a_alt_entries_revalorized(self):
        payment = self._advance("active")
        invoice = self._invoice_bs()
        self._apply(invoice, payment)
        self._assert_advance_account_balanced(invoice, [payment])
        self._assert_invoice_residuals_consistent(invoice, 10.82)
        alt_diff = self._chain_moves(invoice, [payment]).filtered(lambda m: m.journal_id.code == "EXCHW")
        self.assertEqual(len(alt_diff), 1, "Un diferencial alterno: 11,25 - 10,82 = 0,43")
        adv_alt = [l.foreign_balance for l in alt_diff.line_ids if l.account_id == self.adv_customer]
        self.assertAlmostEqual(abs(sum(adv_alt)), 0.43, 2)
        self.assertAlmostEqual(sum(alt_diff.line_ids.mapped("balance")), 0.0, 2)
        self.assertTrue(all(abs(l.balance) < 0.01 for l in alt_diff.line_ids), "El diferencial alterno no mueve Bs")

    def test_40b_alt_entries_historic_native_difference(self):
        payment = self._advance("inactive")
        invoice = self._invoice_bs()
        self._apply(invoice, payment)
        self._assert_advance_account_balanced(invoice, [payment])
        self._assert_invoice_residuals_consistent(invoice, 10.39)
        diffs = self._chain_moves(invoice, [payment]).filtered(lambda m: m.journal_id.code == "EXCHW")
        self.assertEqual(len(diffs), 1, "Un diferencial NATIVO: los 11,25 USD de la factura valen más Bs que los 10.000 aplicados")
        self.assertAlmostEqual(sum(abs(l.balance) for l in diffs.line_ids) / 2, 398.98, delta=1.0)
        self.assertTrue(all(abs(l.foreign_balance) < 0.01 for l in diffs.line_ids), "El diferencial nativo no mueve moneda alterna")

    def test_40c_alt_entries_partials_different_dates_revalorized(self):
        set_rate(self.env, self.usd, fields.Date.to_date("2026-11-10"), self.company, 905.0)
        p1 = self._advance("mixed", amount=4000.0, revalorize=True)
        p2 = self._advance("mixed", amount=6000.0, revalorize=True, date="2026-11-10")
        invoice = self._invoice_bs()
        c1 = self._apply(invoice, p1, choice="revalorized")
        c2 = self._apply(invoice, p2, choice="revalorized")
        self._assert_cross_entry(c1, 4.33, D_INV, bs=4000.0)
        self._assert_cross_entry(c2, 6.49, D_INV, bs=6000.0)
        self._assert_advance_account_balanced(invoice, [p1, p2])
        self._assert_invoice_residuals_consistent(invoice, 10.82)
        diffs = self._chain_moves(invoice, [p1, p2]).filtered(lambda m: m.journal_id.code == "EXCHW")
        self.assertEqual(len(diffs), 2, "Un diferencial alterno por parcial: 4,50-4,33 y 6,63-6,49")
        amounts = sorted(round(abs(l.foreign_balance), 2) for m in diffs for l in m.line_ids
                         if l.account_id == self.adv_customer)
        self.assertEqual(amounts, [0.14, 0.17])

    def test_40d_alt_entries_partials_different_dates_historic(self):
        set_rate(self.env, self.usd, fields.Date.to_date("2026-11-10"), self.company, 905.0)
        p1 = self._advance("mixed", amount=4000.0, revalorize=False)
        p2 = self._advance("mixed", amount=6000.0, revalorize=False, date="2026-11-10")
        invoice = self._invoice_bs()
        c1 = self._apply(invoice, p1, choice="historic")
        c2 = self._apply(invoice, p2, choice="historic")
        self._assert_cross_entry(c1, 4.50, D_ADV, bs=4000.0)
        self._assert_cross_entry(c2, 6.63, "2026-11-10", bs=6000.0)
        self._assert_advance_account_balanced(invoice, [p1, p2])
        self._assert_invoice_residuals_consistent(invoice, 10.51)
        diffs = self._chain_moves(invoice, [p1, p2]).filtered(lambda m: m.journal_id.code == "EXCHW")
        self.assertEqual(len(diffs), 2, "Un diferencial NATIVO por parcial")
        self.assertTrue(all(abs(l.foreign_balance) < 0.01 for m in diffs for l in m.line_ids))

    # --- H. Impresión de la factura (casos 38-40) -------------------------------------------------
    def _printed(self, invoice):
        """Texto del PDF «Factura libre»: se renderiza la plantilla real y se devuelve el HTML como texto."""
        invoice.invalidate_recordset()
        html, _kind = self.env["ir.actions.report"]._render_qweb_html(
            "l10n_ve_invoice.template_invoice_free_form_l10n_ve_invoice", invoice.ids)
        return " ".join(html.decode().split())

    def _invoice_fiscal(self, rate_date, fiscal_date):
        """Factura USD con Fecha de tasa `rate_date` y fecha fiscal (de la factura) `fiscal_date`."""
        invoice = self._invoice_bs(date=rate_date)
        invoice.button_draft()
        invoice.invoice_date_display = fiscal_date
        invoice.with_context(move_action_post_alert=True).action_post()
        return invoice

    def _print_facts(self, text):
        """Lo que el caso 40 exige que no cambie: fecha de emisión, tasa de la coletilla y los totales."""
        emision = re.search(r"Fecha de emisión:</strong> (\d\d/\d\d/\d{4})", text)
        totales = re.findall(r'class="o_total">.*?<td class="text-end"> <span>([^<]*)</span>', text)
        rate = re.search(r"por <strong><span class=\"oe_currency_value\">([^<]*)</span>|por <strong>([\d.,]+) ", text)
        return emision and emision.group(1), totales, rate and (rate.group(1) or rate.group(2))

    def _es(self, rate):
        """La tasa como la muestra la plantilla (4 decimales); el PDF del test sale en el idioma del cliente."""
        return f"{rate:.4f}"

    def test_38_print_shows_rate_of_fecha_de_tasa_not_print_day(self):
        """Caso 38: hoy hay tasa más nueva que la Fecha de tasa de la factura; el PDF usa la de la Fecha de tasa."""
        invoice = self._invoice_fiscal(D_INV, D_INV)
        self.assertAlmostEqual(invoice.foreign_rate, R_INV, 4)
        self.assertEqual(str(invoice.invoice_date_display), D_INV)
        text = self._printed(invoice)
        self.assertIn(self._es(R_INV), text, "El PDF debe mostrar la tasa de la Fecha de tasa")
        self.assertNotIn(self._es(R_NEXT), text, "El PDF no debe mostrar la tasa del día de impresión")
        self.assertAlmostEqual(invoice.amount_total, 21.64, 2)

    def test_39_print_with_fecha_de_tasa_different_from_invoice_date(self):
        """Caso 39: fecha de factura 26/11 y Fecha de tasa 25/11 (tasa 922,5637): fecha y tasa salen cada una de su origen."""
        d_rate, r_rate = "2026-11-25", 922.5637
        set_rate(self.env, self.usd, fields.Date.to_date(d_rate), self.company, r_rate)
        invoice = self._invoice_fiscal(d_rate, D_INV)
        self.assertEqual(str(invoice.invoice_date), d_rate)
        self.assertEqual(str(invoice.invoice_date_display), D_INV)
        self.assertAlmostEqual(invoice.foreign_rate, r_rate, 4)
        text = self._printed(invoice)
        self.assertIn(self._es(r_rate), text)
        self.assertNotIn(self._es(R_INV), text)
        self.assertNotIn(self._es(R_NEXT), text)

    def test_40_reprint_after_applying_advance_does_not_change(self):
        """Caso 40: aplicar el anticipo (cualquier opción) no cambia fecha, tasa ni totales del PDF."""
        for mode in ("active", "inactive"):
            with self.subTest(mode=mode):
                payment = self._advance(mode)
                invoice = self._invoice_fiscal(D_INV, D_INV)
                before = self._printed(invoice)
                self._apply(invoice, payment)
                after = self._printed(invoice)
                self.assertEqual(str(invoice.invoice_date_display), D_INV)
                self.assertAlmostEqual(invoice.foreign_rate, R_INV, 4)
                self.assertAlmostEqual(invoice.amount_total, 21.64, 2)
                self.assertIn(self._es(R_INV), after)
                self.assertNotIn(self._es(R_NEXT), after)
                self.assertEqual(self._print_facts(before), self._print_facts(after))
                self.assertEqual(self._print_facts(after)[0], '26/11/2026')
