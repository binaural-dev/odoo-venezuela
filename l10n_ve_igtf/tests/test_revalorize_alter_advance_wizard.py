import re

from freezegun import freeze_time

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import Form, tagged
from odoo.tools import format_date

from odoo.addons.l10n_ve_accountant.tests.common_external import external_sender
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
        # en una base nueva con más módulos VEF viene inactiva y no deja validar documentos
        self.vef.active = True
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
            form.keep_alter_value_vef = not revalorize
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
        payment = self._advance("inactive")
        invoice = self._invoice_bs()
        action = invoice.action_open_revalorize_wizard(self._widget_line(invoice, payment)["id"])
        self.assertEqual(action["type"], "ir.actions.act_window")
        self.assertEqual(action["views"], [(False, "form")])
        self.assertEqual(action["target"], "new")

    def _apply(self, invoice, payment, choice=None):
        content = self._widget_line(invoice, payment)
        if content["revalorize_wizard"]:  # solo en Mixto
            wizard = self._open_wizard(invoice, payment)
            with Form(wizard) as form:
                if choice:
                    form.choice = choice
                if form.exchange_needed:
                    # TA-88008: el diferencial cambiario se confirma antes de aplicar.
                    form.exchange_acknowledged = True
            wizard.action_apply()
        else:  # sin el contexto de creación de la factura (default_move_type), como en el cliente web
            self.env["account.move"].browse(invoice.id).js_assign_outstanding_line(content["id"])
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
    def test_16_inactive_no_wizard_rate_of_later_date(self):
        payment = self._advance("inactive")
        invoice = self._invoice_bs()
        content = self._widget_line(invoice, payment)
        self.assertFalse(content["revalorize_wizard"], "Fuera de Mixto no hay wizard")
        self.assertAlmostEqual(content["amount"], 10.82, 2)
        self.assertEqual(str(content["date_to_convert"]), D_INV)

    def test_17_inactive_apply_later_rate(self):
        payment = self._advance("inactive")
        invoice = self._invoice_bs()
        cross = self._apply(invoice, payment)
        self.assertAlmostEqual(invoice.amount_residual, 10.82, 2)
        self._assert_cross_entry(cross, 10.82, D_INV)
        self.assertTrue(self._advance_line(payment).reconciled, "El anticipo queda totalmente aplicado")

    def test_18_active_no_wizard_historic(self):
        payment = self._advance("active")
        content = self._widget_line(self._invoice_bs(), payment)
        self.assertFalse(content["revalorize_wizard"])
        self.assertAlmostEqual(content["amount"], 11.25, 2)

    def test_19_active_apply_historic(self):
        payment = self._advance("active")
        invoice = self._invoice_bs()
        cross = self._apply(invoice, payment)
        self.assertAlmostEqual(invoice.amount_residual, 10.39, 2)
        self._assert_cross_entry(cross, 10.82, D_ADV)

    def test_20_cancel_wizard_applies_nothing(self):
        payment = self._advance("mixed")
        invoice = self._invoice_bs()
        self._open_wizard(invoice, payment)  # el usuario cancela: no se llama a action_apply
        self.assertAlmostEqual(invoice.amount_residual, 21.64, 2)
        self.assertFalse(self._advance_line(payment).reconciled)
        self.assertFalse(payment.advanced_move_ids)

    def test_21_advance_bigger_than_invoice(self):
        payment = self._advance("inactive")
        invoice = self._invoice_bs(price=5.41)
        self._apply(invoice, payment)
        self.assertEqual(invoice.payment_state, "paid")
        remnant = self._advance_line(payment)
        self.assertFalse(remnant.reconciled)
        self.assertAlmostEqual(abs(remnant.amount_residual), 5000.0, 2)

    # --- D. Mixto ----------------------------------------------------------------------------------
    def test_21b_mixed_preview_never_sends(self):
        """The preview of both options is always rolled back: a module that sends outside sends nothing
        when the wizard opens; on apply, it sends what is kept."""
        payment = self._advance("mixed", revalorize=False)
        invoice = self._invoice_bs()
        self.env.flush_all()
        self.env.cr.execute("SELECT COALESCE(MAX(id), 0) FROM account_partial_reconcile")
        max_partial = self.env.cr.fetchone()[0]
        with external_sender(self.env) as record:
            self._open_wizard(invoice, payment)
            self.assertTrue(record["created"], "The preview really reconciles")
            self.assertFalse(record["sent"], "The preview sends nothing")
            self._apply(invoice, payment, choice="historic")
        kept = self.env["account.partial.reconcile"].search([("id", ">", max_partial)])
        self.assertTrue(kept)
        self.assertEqual(sorted(record["sent"]), sorted(kept.ids))

    def test_22_mixed_two_options_historic_preselected(self):
        payment = self._advance("mixed", revalorize=False)
        wizard = self._open_wizard(self._invoice_bs(), payment)
        self.assertAlmostEqual(wizard.amount_revalorized, 10.82, 2)
        self.assertAlmostEqual(wizard.amount_historic, 11.25, 2)
        self.assertEqual(wizard.choice, "historic")

    def test_23_mixed_preselection_follows_payment(self):
        payment = self._advance("mixed", revalorize=True)
        wizard = self._open_wizard(self._invoice_bs(), payment)
        self.assertEqual(wizard.choice, "revalorized")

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
        self._assert_cross_entry(cross, 10.82, D_ADV)

    def test_26_mixed_two_advances_different_options(self):
        p1 = self._advance("mixed", amount=5000.0, revalorize=True)
        p2 = self._advance("mixed", amount=5000.0, revalorize=False)
        invoice = self._invoice_bs()
        c1 = self._apply(invoice, p1, choice="revalorized")
        c2 = self._apply(invoice, p2, choice="historic")
        self.assertAlmostEqual(invoice.amount_residual, 10.61, 2)
        self._assert_cross_entry(c1, 5.41, D_INV, bs=5000.0)
        self._assert_cross_entry(c2, 5.41, D_ADV, bs=5000.0)

    # --- E. Proveedor y fuera de la regla ------------------------------------------------------------
    def test_27_supplier_active(self):
        payment = self._advance("inactive", payment_type="outbound")
        invoice = self._invoice_bs(move_type="in_invoice")
        cross = self._apply(invoice, payment)
        self.assertAlmostEqual(invoice.amount_residual, 10.82, 2)
        self._assert_cross_entry(cross, 10.82, D_INV)

    def test_28_supplier_mixed_historic(self):
        payment = self._advance("mixed", payment_type="outbound", revalorize=False)
        invoice = self._invoice_bs(move_type="in_invoice")
        wizard = self._open_wizard(invoice, payment)
        cross = self._apply(invoice, payment, choice="historic")
        self._assert_cross_entry(cross, 10.82, D_ADV)

    def test_29a_vef_against_vef_no_wizard(self):
        """VEF contra VEF no hay revalorización: ni wizard ni fecha distinta en el cruce."""
        payment = self._advance("inactive")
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
        payment = self._advance("inactive", amount=11.25, journal=self.bank["USD"])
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

    def test_30b_plain_payment_same_as_before_the_task(self):
        """Pago en Bs que NO es anticipo: nace con el check en falso y el monto va a la fecha mayor entre pago y
        factura en cualquier modo. Solo si el pago lo trae marcado (las retenciones) conserva el monto del día
        del pago. Ni el modo ni el wizard intervienen."""
        for mode in ("inactive", "active", "mixed"):
            self.company.revalorize_alter_mode = mode
            line = self._outstanding_line(self.bank["VEF"], 10000.0, self.vef, D_ADV)
            invoice = self._invoice_bs()
            content = next(c for c in invoice.invoice_outstanding_credits_debits_widget["content"] if c["id"] == line.id)
            self.assertFalse(content.get("revalorize_wizard"), mode)
            self.assertAlmostEqual(content["amount"], 10.82, 2, mode)
            invoice.js_assign_outstanding_line(line.id)
            self.assertAlmostEqual(invoice.amount_residual, 10.82, 2, mode)

    def test_30c_retention_style_payment_keeps_its_own_check(self):
        """Pago creado con el check marcado (como las retenciones): conserva el monto del día del pago."""
        line = self._outstanding_line(self.bank["VEF"], 10000.0, self.vef, D_ADV)
        line.payment_id.keep_alter_value_vef = True
        invoice = self._invoice_bs()
        content = next(c for c in invoice.invoice_outstanding_credits_debits_widget["content"] if c["id"] == line.id)
        self.assertAlmostEqual(content["amount"], 11.25, 2)

    def test_30d_plain_payment_alternate_ledger_squares(self):
        """Pago normal en Bs (31/10, tasa menor) que cubre la factura en USD (26/11): el widget lo valora a la fecha
        mayor y cierra la factura; el alterno del pago (a su propia fecha) deja de sobrar: el neto de ambas líneas
        se cierra con un asiento solo alterno y el alterno de la cuenta por cobrar queda en cero."""
        self.company.l10n_ve_use_foreign_exchange_diff = True
        invoice = self._invoice_bs()
        line = self._outstanding_line(self.bank["VEF"], abs(invoice.amount_total_signed), self.vef, D_ADV)
        self.env["account.move"].browse(invoice.id).js_assign_outstanding_line(line.id)
        self.assertEqual(invoice.payment_state, "paid")
        rp = invoice.line_ids.filtered(lambda l: l.account_type == "asset_receivable")
        alt_entry = (rp.matched_debit_ids | rp.matched_credit_ids).exchange_move_id
        self.assertEqual(len(alt_entry), 1)
        self.assertTrue(all(l.balance == 0.0 for l in alt_entry.line_ids), "El libro en Bs no se toca")
        self.assertAlmostEqual(sum(alt_entry.line_ids.mapped("foreign_debit")), 0.85, 2)
        cxc = (rp + line + alt_entry.line_ids).filtered(lambda l: l.account_type == "asset_receivable")
        self.assertAlmostEqual(sum(cxc.mapped("foreign_balance")), 0.0, 2)

    # --- F. Anticipos estáticos, desaplicar y cambios de configuración (31-37) ------------------------
    def test_31_advance_bs_static_only_alter_changes(self):
        """Los Bs del anticipo no cambian con la tasa del día; solo cambia su equivalente revalorizado."""
        payment = self._advance("mixed")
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
        payment = self._advance("mixed")
        wizard = self._open_wizard(self._invoice_bs(), payment)
        self.assertEqual(str(wizard.invoice_date), D_INV)
        self.assertAlmostEqual(wizard.invoice_rate, R_INV, 4)
        self.assertAlmostEqual(wizard.amount_revalorized, 10.82, 2)
        self.assertNotAlmostEqual(wizard.amount_revalorized, 10.79, 2)

    def test_35_unapply_restores_invoice_and_advance(self):
        payment = self._advance("inactive")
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

    def test_36_config_change_before_applying_keeps_payment_check(self):
        """Anticipo creado en Mixto con el check marcado (histórico); se cambia a Desactivado y luego se aplica:
        sin wizard y con el histórico, porque al aplicar manda el check del pago, no la compañía."""
        payment = self._advance("mixed", revalorize=False)
        self.assertTrue(payment.keep_alter_value_vef)
        self.company.revalorize_alter_mode = "inactive"
        invoice = self._invoice_bs()
        content = self._widget_line(invoice, payment)
        self.assertFalse(content["revalorize_wizard"])
        self.assertAlmostEqual(content["amount"], 11.25, 2)
        cross = self._apply(invoice, payment)
        self.assertAlmostEqual(invoice.amount_residual, 10.39, 2)
        self._assert_cross_entry(cross, 10.82, D_ADV)

    def test_36b_old_advance_keeps_its_result_after_switching_to_active(self):
        """Anticipo registrado con la compañía en Desactivado (check desmarcado); la compañía pasa a Activo antes de
        aplicarlo: se sigue aplicando revalorizado, como cuando se registró. Solo los anticipos nuevos nacen con
        el check marcado."""
        payment = self._advance("inactive")
        self.assertFalse(payment.keep_alter_value_vef)
        self.company.revalorize_alter_mode = "active"
        invoice = self._invoice_bs()
        content = self._widget_line(invoice, payment)
        self.assertFalse(content["revalorize_wizard"])
        self.assertAlmostEqual(content["amount"], 10.82, 2)
        cross = self._apply(invoice, payment)
        self._assert_cross_entry(cross, 10.82, D_INV)
        new_payment = self._advance("active")
        self.assertTrue(new_payment.keep_alter_value_vef, "Los anticipos nuevos nacen con el check de la compañía")

    def test_36c_manual_check_against_company_default_is_respected(self):
        """Anticipo con el check cambiado a mano respecto del valor por defecto de la compañía (registros previos
        a la tarea): al aplicarlo manda el check del pago, en Activo y en Desactivado."""
        cases = (("inactive", True, 11.25, 10.39, D_ADV), ("active", False, 10.82, 10.82, D_INV))
        for mode, keep, offered, residual, date in cases:
            with self.subTest(mode=mode):
                payment = self._advance(mode)
                payment.keep_alter_value_vef = keep  # como lo dejó un usuario antes de la tarea
                invoice = self._invoice_bs()
                self.assertAlmostEqual(self._widget_line(invoice, payment)["amount"], offered, 2)
                cross = self._apply(invoice, payment)
                self.assertAlmostEqual(invoice.amount_residual, residual, 2)
                self._assert_cross_entry(cross, 10.82, date)

    def test_37_config_change_after_applying_keeps_application(self):
        payment = self._advance("inactive")
        invoice = self._invoice_bs()
        cross = self._apply(invoice, payment)
        self.company.revalorize_alter_mode = "active"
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
        payment = self._advance("inactive")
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
        payment = self._advance("active")
        invoice = self._invoice_bs()
        self._apply(invoice, payment)
        self._assert_advance_account_balanced(invoice, [payment])
        self._assert_invoice_residuals_consistent(invoice, 10.39)
        diffs = self._chain_moves(invoice, [payment]).filtered(lambda m: m.journal_id.code == "EXCHW")
        self.assertEqual(len(diffs), 2, "Un diferencial NATIVO (los 11,25 USD de la factura valen más Bs que los 10.000 aplicados) y su alterno")
        native = diffs.filtered(lambda m: any(l.balance for l in m.line_ids))
        self.assertAlmostEqual(sum(abs(l.balance) for l in native.line_ids) / 2, 398.98, delta=1.0)
        self.assertTrue(all(abs(abs(l.foreign_balance) - 0.43) < 0.011 for l in native.line_ids),
                        "El diferencial nativo lleva su alterno: 398,98 Bs a la tasa aplicada")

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
        self._assert_cross_entry(c1, 4.33, D_ADV, bs=4000.0)
        self._assert_cross_entry(c2, 6.49, "2026-11-10", bs=6000.0)
        self._assert_advance_account_balanced(invoice, [p1, p2])
        self._assert_invoice_residuals_consistent(invoice, 10.51)
        diffs = self._chain_moves(invoice, [p1, p2]).filtered(lambda m: m.journal_id.code == "EXCHW")
        native = diffs.filtered(lambda m: any(l.balance for l in m.line_ids))
        self.assertEqual(len(diffs), 4, "Por parcial: un diferencial NATIVO y su alterno")
        self.assertEqual(len(native), 2)
        self.assertTrue(all(abs(l.foreign_balance - l.balance / R_INV) < 0.011 for l in native.line_ids),
                        "El diferencial nativo lleva su alterno a la tasa aplicada")

    # --- TA-88008: vista previa del diferencial cambiario en el wizard ---------------------------
    def _real_exchange(self, invoice, payment):
        """Diferencial nativo y alterno que se creó de verdad (asientos del diario EXCHW de la cadena)."""
        diffs = self._chain_moves(invoice, [payment]).filtered(lambda m: m.journal_id.code == "EXCHW")
        accounts = self.company.income_currency_exchange_account_id | self.company.expense_currency_exchange_account_id
        lines = diffs.line_ids.filtered(lambda l: l.account_id in accounts)
        native = sum(lines.mapped("credit")) - sum(lines.mapped("debit"))
        foreign = sum(lines.mapped("foreign_credit")) - sum(lines.mapped("foreign_debit"))
        return native, foreign, diffs

    def test_88008_01_preview_revalorized_alternate_matches_real(self):
        """Mixto, Ajuste de Conversión: la vista previa muestra el diferencial ALTERNO de 0,43 y es el mismo que se
        crea al aplicar."""
        payment = self._advance("mixed", revalorize=True)
        invoice = self._invoice_bs()
        wizard = self._open_wizard(invoice, payment)
        self.assertEqual(wizard.choice, "revalorized")
        self.assertTrue(wizard.exchange_needed)
        self.assertFalse(wizard.preview_error)
        self.assertAlmostEqual(abs(wizard.exchange_foreign), 0.43, 2)
        self.assertAlmostEqual(wizard.exchange_native, 0.0, 2)
        preview = (wizard.exchange_native, wizard.exchange_foreign, wizard.exchange_date)
        self._apply(invoice, payment, "revalorized")
        native, foreign, diffs = self._real_exchange(invoice, payment)
        self.assertAlmostEqual(native, preview[0], 2)
        self.assertAlmostEqual(foreign, preview[1], 2)
        self.assertEqual(diffs.date, preview[2])

    def test_88008_02_preview_historic_native_matches_real(self):
        """Mixto, Histórico: la vista previa muestra el diferencial NATIVO (~398,98 Bs) y es el mismo que se crea."""
        payment = self._advance("mixed", revalorize=False)
        invoice = self._invoice_bs()
        wizard = self._open_wizard(invoice, payment)
        self.assertEqual(wizard.choice, "historic")
        self.assertTrue(wizard.exchange_needed)
        self.assertAlmostEqual(abs(wizard.exchange_native), 398.98, delta=1.0)
        preview = (wizard.exchange_native, wizard.exchange_foreign)
        self._apply(invoice, payment, "historic")
        native, foreign, _diffs = self._real_exchange(invoice, payment)
        self.assertAlmostEqual(native, preview[0], 2)
        self.assertAlmostEqual(foreign, preview[1], 2)

    def test_88008_03_mixed_preview_per_option(self):
        """Mixto: cada opción tiene su vista previa, sin recalcular al cambiar de opción."""
        payment = self._advance("mixed", revalorize=False)
        invoice = self._invoice_bs()
        wizard = self._open_wizard(invoice, payment)
        self.assertAlmostEqual(abs(wizard.preview_foreign_revalorized), 0.43, 2)
        self.assertAlmostEqual(abs(wizard.preview_native_historic), 398.98, delta=1.0)
        with Form(wizard) as form:
            form.choice = "revalorized"
            self.assertAlmostEqual(abs(form.exchange_foreign), 0.43, 2)
            form.choice = "historic"
            self.assertAlmostEqual(abs(form.exchange_native), 398.98, delta=1.0)
            form.exchange_acknowledged = True

    def test_88008_04_preview_saves_nothing(self):
        """Abrir el wizard no deja asientos, parciales, números de secuencia ni colas en el cursor, y no borra
        los precommit que la transacción ya tenía."""
        payment = self._advance("mixed", revalorize=True)
        invoice = self._invoice_bs()
        marker = lambda: None  # noqa: E731
        self.env.cr.precommit.add(marker)
        self.addCleanup(lambda: self.env.cr.precommit._funcs.remove(marker)
                        if marker in self.env.cr.precommit._funcs else None)
        moves = self.env["account.move"].search_count([])
        partials = self.env["account.partial.reconcile"].search_count([])
        self._open_wizard(invoice, payment)
        self.assertEqual(self.env["account.move"].search_count([]), moves)
        self.assertEqual(self.env["account.partial.reconcile"].search_count([]), partials)
        self.assertFalse(self.env["account.move"].search_count([("name", "=like", "PREVIEW/%")]))
        self.assertFalse(self._advance_line(payment).reconciled)
        self.assertAlmostEqual(invoice.amount_residual, 21.64, 2)
        self.assertIn(marker, self.env.cr.precommit._funcs)
        self.assertIsNone(getattr(self.env.cr, "_l10n_ve_exchange_preview", None))
        self.assertFalse(getattr(self.env.cr, "_l10n_ve_foreign_exchange_pending", None))

    def test_88008_05_apply_requires_acknowledgement(self):
        """Con diferencial, «Aplicar» no hace nada sin la casilla."""
        payment = self._advance("mixed", revalorize=True)
        invoice = self._invoice_bs()
        wizard = self._open_wizard(invoice, payment)
        self.assertFalse(wizard.exchange_acknowledged)
        with self.assertRaises(UserError):
            wizard.action_apply()
        self.assertFalse(self._advance_line(payment).reconciled)

    def test_88008_06_guard_when_real_differs_from_preview(self):
        """Mientras el wizard está abierto, otro usuario aplica parte del mismo anticipo a otra factura: al aplicar,
        el diferencial real ya no es el mostrado y no se guarda nada."""
        payment = self._advance("mixed", revalorize=True)
        invoice = self._invoice_bs()
        wizard = self._open_wizard(invoice, payment)
        with Form(wizard) as form:
            form.exchange_acknowledged = True

        other = self._invoice_bs(price=5.0)
        other_wizard = self._open_wizard(other, payment)
        with Form(other_wizard) as form:
            form.exchange_acknowledged = True
        other_wizard.action_apply()
        self.assertTrue(self._advance_line(payment).matched_debit_ids | self._advance_line(payment).matched_credit_ids)

        with self.assertRaises(UserError):
            wizard.action_apply()
        self.assertAlmostEqual(invoice.amount_residual, 21.64, 2)

    def test_88008_07_preview_does_not_consume_sequence(self):
        """La vista previa no pide número: el cruce real toma el primero del diario."""
        payment = self._advance("mixed", revalorize=True)
        invoice = self._invoice_bs()
        cross = self._apply(invoice, payment)
        self.assertFalse(cross.name.startswith("PREVIEW"))
        self.assertEqual(cross.sequence_number, 1)

    def _add_reviewed(self, invoice, payment):
        """«Agregar» en Activo o Desactivado (sin wizard de anticipos): el widget llama a
        `l10n_ve_assign_outstanding_reviewed`, que con diferencial no guarda nada y devuelve la revisión."""
        content = self._widget_line(invoice, payment)
        self.assertFalse(content["revalorize_wizard"], "Fuera de Mixto el anticipo se aplica directo")
        moves = self.env["account.move"].search_count([])
        result = self.env["account.move"].browse(invoice.id).l10n_ve_assign_outstanding_reviewed(content["id"])
        self.assertEqual(result.get("res_model"), "l10n_ve.exchange.review.wizard")
        self.assertEqual(self.env["account.move"].search_count([]), moves, "La revisión no deja asientos")
        self.assertAlmostEqual(invoice.amount_residual, 21.64, 2)
        review = self.env[result["res_model"]].browse(result["res_id"])
        with Form(review) as form:
            shown = (form.native, form.foreign)
            form.acknowledged = True
        self.assertEqual(review.action_apply().get("type"), "ir.actions.act_window_close")
        return shown

    def test_88008_08_add_active_reviewed(self):
        """Activo (histórico): «Agregar» muestra el diferencial y el que se crea es el mostrado."""
        payment = self._advance("active")
        invoice = self._invoice_bs()
        shown = self._add_reviewed(invoice, payment)
        native, foreign, _diffs = self._real_exchange(invoice, payment)
        self.assertTrue(native or foreign, "Hay diferencial que avisar")
        self.assertAlmostEqual(native, shown[0], 2)
        self.assertAlmostEqual(foreign, shown[1], 2)

    def test_88008_09_add_inactive_reviewed(self):
        """Desactivado (tasa mayor): «Agregar» muestra el diferencial y el que se crea es el mostrado."""
        payment = self._advance("inactive")
        invoice = self._invoice_bs()
        shown = self._add_reviewed(invoice, payment)
        native, foreign, _diffs = self._real_exchange(invoice, payment)
        self.assertTrue(native or foreign, "Hay diferencial que avisar")
        self.assertAlmostEqual(native, shown[0], 2)
        self.assertAlmostEqual(foreign, shown[1], 2)

    def test_88008_10_mixed_locked_period_moves_entries(self):
        """Mixto con el período de la factura bloqueado DESPUÉS de publicarla: el wizard avisa a qué fecha
        mueve Odoo los asientos del cruce, y los asientos quedan en esa fecha."""
        today = fields.Date.context_today(self.env.user)
        set_rate(self.env, self.usd, today, self.company, R_NEXT)
        payment = self._advance("mixed", revalorize=False)
        invoice = self._invoice_bs()
        self.company.sudo().fiscalyear_lock_date = fields.Date.to_date(D_INV)
        wizard = self._open_wizard(invoice, payment)
        self.assertTrue(wizard.exchange_date_message, "Avisa la fecha que se mueve")
        self.assertIn(format_date(self.env, fields.Date.to_date(D_INV)), wizard.exchange_date_message)
        shown_date = wizard.exchange_date
        last = self.env["account.move"].search([], order="id desc", limit=1).id
        self._apply(invoice, payment, "historic")
        new = self.env["account.move"].search([("id", ">", last)])
        self.assertTrue(new)
        self.assertTrue(all(m.date > fields.Date.to_date(D_INV) for m in new), "Ningún asiento en el período bloqueado")
        for move in new:
            self.assertTrue(
                move.date == shown_date or format_date(self.env, move.date) in wizard.exchange_date_message,
                "La fecha de %s (%s) se mostró" % (move.journal_id.code, move.date))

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

    @freeze_time(D_EOM)
    def test_40_reprint_after_applying_advance_does_not_change(self):
        """Caso 40: aplicar el anticipo (cualquier opción) no cambia fecha, tasa ni totales del PDF."""
        for mode in ("inactive", "active"):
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
