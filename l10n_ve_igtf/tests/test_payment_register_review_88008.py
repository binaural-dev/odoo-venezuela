"""TA-88008: lo que el wizard «Registrar pago» de la factura dice ANTES de crear el pago (fecha de publicación y
diferencial cambiario) es lo que de verdad pasa, en todo el flujo:

pagar (de más / de menos; diferencia abierta / a una cuenta de diferencia; con / sin IGTF) -> conciliar ->
desconciliar -> volver a conciliar.

Todo se maneja con `Form` para correr los onchange del wizard como en la pantalla. El botón «Crear pago» de la
vista pasa `l10n_ve_payment_review` en el contexto; aquí se pasa igual."""
from datetime import timedelta

from freezegun import freeze_time

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import Form, tagged
from odoo.tools import format_date

from odoo.addons.l10n_ve_accountant.tests.common_external import external_sender
from odoo.addons.l10n_ve_accountant.tests.common_rates import set_rate

from .form_helpers import set_payment_amount
from .test_igtf_common_partner_formal_VEF import IGTFTestCommon

INVOICE_USD = 1000.0
RATE_D2, RATE_D1, RATE_TODAY = 370.0, 380.0, 390.2944
REVIEW = {"l10n_ve_payment_review": True}


# Midday, so the user's day and the UTC day are the same and every rate asked for exists.
@freeze_time("2026-08-20 15:00:00")
@tagged("l10n_ve_igtf", "-at_install", "post_install", "payment_review_88008")
class TestPaymentRegisterReview88008(IGTFTestCommon):

    def setUp(self):
        super().setUp()
        self.today = fields.Date.context_today(self.env.user)
        self.d1 = self.today - timedelta(days=1)
        self.d2 = self.today - timedelta(days=2)
        set_rate(self.env, self.currency_usd, self.d2, self.company, RATE_D2)
        ids = [Command.set([self.company.id])]
        self.acc_gain = self.Account.create({
            "name": "Ganancia cambiaria 88008", "code": "7601R88", "account_type": "income_other", "company_ids": ids})
        self.acc_loss = self.Account.create({
            "name": "Pérdida cambiaria 88008", "code": "6601R88", "account_type": "expense", "company_ids": ids})
        self.acc_writeoff = self.Account.create({
            "name": "Diferencia en pago 88008", "code": "6602R88", "account_type": "expense", "company_ids": ids})
        self.company.write({
            "income_currency_exchange_account_id": self.acc_gain.id,
            "expense_currency_exchange_account_id": self.acc_loss.id,
            "currency_exchange_journal_id": self.Journal.create({
                "name": "Diferencial 88008", "type": "general", "code": "DIF88", "company_id": self.company.id}).id,
        })
        # Banco en USD SIN IGTF (el de la base, `bank_journal_usd`, cobra IGTF)
        account = self.get_or_create_account("1004R88", "asset_cash", "Banco USD sin IGTF 88008")
        lines = {}
        for kind, method in (("inbound", "account.account_payment_method_manual_in"),
                             ("outbound", "account.account_payment_method_manual_out")):
            lines[kind] = self.env["account.payment.method.line"].create({
                "name": f"Manual {kind} USD sin IGTF", "payment_method_id": self.env.ref(method).id,
                "payment_type": kind, "payment_account_id": account.id})
        self.bank_usd_no_igtf = self.Journal.create({
            "name": "Banco USD sin IGTF", "code": "BUNI", "type": "bank", "currency_id": self.currency_usd.id,
            "company_id": self.company.id, "is_igtf": False, "default_account_id": account.id,
            "inbound_payment_method_line_ids": [Command.set(lines["inbound"].ids)],
            "outbound_payment_method_line_ids": [Command.set(lines["outbound"].ids)],
        })

    # --- ayudantes ------------------------------------------------------------------------------
    def _posted_invoice(self, date, price=INVOICE_USD):
        invoice = self._create_invoice_usd(price, date=date)
        invoice.with_context(move_action_post_alert=True).action_post()
        return invoice

    def _open_register(self, invoice, journal, total, date, handling=None, writeoff=False):
        """Llena el wizard como el usuario: diario, fecha, monto y qué hacer con la diferencia."""
        action = invoice.action_register_payment()
        with Form(self.env["account.payment.register"].with_context(action["context"])) as form:
            form.journal_id = journal
            form.payment_date = date
            set_payment_amount(form, total)
            if handling:
                form.payment_difference_handling = handling
                if writeoff:
                    form.writeoff_account_id = self.acc_writeoff
                    form.writeoff_label = "Diferencia 88008"
        return form.record

    def _max_ids(self):
        self.env.flush_all()
        self.env.cr.execute("SELECT COALESCE(MAX(id), 0) FROM account_move")
        return self.env.cr.fetchone()[0]

    def _exchange_since(self, max_move):
        """Diferencial REAL desde `max_move`, contado por fuera del código del wizard: líneas de las cuentas de
        ganancia/pérdida cambiaria de los asientos nuevos (positivo = ganancia)."""
        lines = self.env["account.move.line"].search([
            ("move_id", ">", max_move), ("account_id", "in", (self.acc_gain | self.acc_loss).ids),
            ("parent_state", "=", "posted")])
        native = sum(lines.mapped("credit")) - sum(lines.mapped("debit"))
        foreign = sum(lines.mapped("foreign_credit")) - sum(lines.mapped("foreign_debit"))
        return round(native, 2), round(foreign, 2), sorted(set(lines.move_id.mapped("date")))

    def _payments(self):
        return self.env["account.payment"].search([("partner_id", "=", self.partner.id)])

    def _create_reviewed(self, wizard, invoice, expect_review=True):
        """Pulsa «Crear pago»: si hay algo que avisar, el wizard vuelve con el detalle y NADA guardado; se lee con
        el `Form` y se pulsa «Confirmar pago». Devuelve lo que dijo el wizard y el pago."""
        predicted_posting = wizard.l10n_ve_posting_date
        max_move = self._max_ids()
        action = wizard.with_context(**REVIEW).action_create_payments()
        said = {"posting": predicted_posting, "native": 0.0, "foreign": 0.0, "date": False, "date_message": False}
        if action.get("res_model") == "account.payment.register":
            self.assertTrue(expect_review, "No había nada que avisar y el wizard volvió a abrirse")
            self.assertEqual(action["res_id"], wizard.id)
            self.assertFalse(self._payments(), "La revisión no deja pagos")
            self.assertEqual(self._max_ids(), max_move, "La revisión no deja asientos")
            self.assertAlmostEqual(invoice.amount_residual, INVOICE_USD, 2, "La factura sigue sin pagar")
            with Form(wizard) as form:
                self.assertTrue(form.l10n_ve_review_needed)
                said.update({
                    "native": form.l10n_ve_exchange_native, "foreign": form.l10n_ve_exchange_foreign,
                    "date": fields.Date.to_date(form.l10n_ve_exchange_date),
                    "posted": fields.Date.to_date(form.l10n_ve_review_posted_date),
                    "amount": form.l10n_ve_review_amount,
                    "date_message": form.l10n_ve_review_date_message,
                })
            action = wizard.with_context(**REVIEW, l10n_ve_payment_confirm=True).action_create_payments()
        else:
            self.assertFalse(expect_review, "Había diferencial y el pago se creó sin avisar: %s" % (
                self._exchange_since(max_move),))
            # Sin aviso: de verdad no hubo diferencial ni cambio de fecha.
            self.assertEqual(self._exchange_since(max_move)[:2], (0.0, 0.0), "Diferencial sin aviso")
            self.assertEqual(self._payments().move_id.date, wizard.payment_date, "Cambio de fecha sin aviso")
        self.assertEqual(action.get("res_model"), "account.payment", "Al confirmar se crea el pago")
        return said, self._payments(), max_move

    def _assert_said_is_real(self, said, max_move, label):
        native, foreign, dates = self._exchange_since(max_move)
        self.assertAlmostEqual(native, said["native"], 2, f"{label}: diferencial nativo")
        self.assertAlmostEqual(foreign, said["foreign"], 2, f"{label}: diferencial alterno")
        if said["date"]:
            self.assertEqual(dates, [said["date"]], f"{label}: fecha del diferencial")
        return native, foreign

    def _unreconcile(self, invoice, payment):
        """Quita el pago de la factura desde el widget, como el usuario (con el aviso de IGTF si sale)."""
        payment_moves = payment.move_id | payment.advanced_move_ids
        partials = invoice.line_ids.matched_credit_ids.filtered(lambda p: p.credit_move_id.move_id in payment_moves)
        self.assertTrue(partials, "La factura tiene el pago conciliado")
        for partial in partials:
            if not partial.exists():
                continue
            # Como el widget: sin el contexto de la acción de facturas (`default_move_type`).
            action = invoice.with_context({}).js_remove_outstanding_partial(partial.id)
            if isinstance(action, dict) and action.get("res_model") == "move.action.cancel.advance.payment.wizard":
                with Form(self.env[action["res_model"]].with_context(action["context"])) as form:
                    pass
                form.record.action_confirm()

    def _reconcile_again(self, invoice, payment):
        """Vuelve a aplicar lo que quedó pendiente del pago desde el widget de la factura."""
        payment_moves = payment.move_id | payment.advanced_move_ids
        for _i in range(4):
            if invoice.payment_state in ("paid", "in_payment"):
                break
            lines = self.env["account.move.line"].search([
                ("move_id", "in", payment_moves.ids), ("parent_state", "=", "posted"),
                ("account_id", "in", (self.acc_receivable | self.advance_cust_acc).ids),
                ("reconciled", "=", False), ("credit", ">", 0)])
            if not lines:
                break
            invoice.with_context({}).js_assign_outstanding_line(lines[0].id)

    def _roles(self, move):
        """Monto en USD por papel de las líneas del asiento del pago."""
        roles = {"banco": 0.0, "cxc": 0.0, "anticipo": 0.0, "igtf": 0.0, "diferencia": 0.0}
        for line in move.line_ids:
            key = {self.acc_receivable: "cxc", self.advance_cust_acc: "anticipo", self.acc_igtf_cli: "igtf",
                   self.acc_writeoff: "diferencia"}.get(line.account_id, "banco")
            roles[key] += line.amount_currency
        return {k: round(v, 2) for k, v in roles.items()}

    def _assert_became_advance(self, payment, before):
        """Regla de la desconciliación con IGTF (`remove_igtf_from_account_move`, TA-88006): se borra la línea
        de IGTF, su monto se suma a la de CxC y esa línea pasa a la cuenta de anticipo. Banco y cuenta de
        diferencia no cambian."""
        after = self._roles(payment.move_id)
        self.assertEqual(after["igtf"], 0.0, "El IGTF sale del pago")
        self.assertEqual(after["cxc"], 0.0, "La CxC pasa a anticipo")
        self.assertAlmostEqual(after["anticipo"], before["cxc"] + before["igtf"], 2, "Anticipo = CxC + IGTF")
        self.assertAlmostEqual(after["banco"], before["banco"], 2, "El banco no cambia")
        self.assertAlmostEqual(after["diferencia"], before["diferencia"], 2, "La cuenta de diferencia no cambia")
        self.assertAlmostEqual(sum(payment.move_id.line_ids.mapped("balance")), 0.0, 2)
        return -after["anticipo"]

    def _assert_advance_applied(self, payment, advance):
        """Regla del cruce de anticipos con IGTF (`_create_advance_payment_move`): el anticipo trae el IGTF
        incluido y se consume principal + IGTF, con principal = anticipo / 1,03 hasta lo que debe la factura."""
        principal = min(INVOICE_USD, round(advance / 1.03, 2))
        cross = payment.advanced_move_ids.filtered(lambda m: m.state == "posted" and any(
            l.account_id == self.acc_igtf_cli for l in m.line_ids))
        self.assertTrue(cross, "El cruce del anticipo lleva IGTF")
        roles = self._roles(cross[-1])
        self.assertAlmostEqual(-roles["cxc"], principal, 2, "Principal aplicado = anticipo / 1,03")
        self.assertAlmostEqual(-roles["igtf"], round(principal * 0.03, 2), delta=0.011, msg="IGTF = 3 % del principal")
        return principal

    # --- flujo completo -------------------------------------------------------------------------
    def _full_flow(self, journal, total, handling, writeoff, expected_state, expect_exchange=True):
        invoice = self._posted_invoice(self.d1)
        wizard = self._open_register(invoice, journal, total, self.today, handling, writeoff)
        self.assertEqual(wizard.l10n_ve_posting_date, self.today, "Sin bloqueo: se publica en la fecha del pago")
        self.assertFalse(wizard.l10n_ve_date_message)

        # 1. Pagar: lo que dijo el wizard es lo que se creó
        said, payment, max_move = self._create_reviewed(wizard, invoice, expect_review=expect_exchange)
        self.assertEqual(len(payment), 1)
        self.assertEqual(payment.move_id.date, said["posting"], "Fecha de publicación anunciada")
        if expect_exchange:
            self.assertEqual(said["posted"], said["posting"])
        native, foreign = self._assert_said_is_real(said, max_move, "pago")
        if expect_exchange and journal.currency_id == self.currency_usd:
            applied = INVOICE_USD - invoice.amount_residual
            self.assertAlmostEqual(native, applied * (RATE_TODAY - RATE_D1), delta=0.05,
                                   msg="El diferencial es lo aplicado por la diferencia de tasas")
        self.assertEqual(invoice.payment_state, expected_state)
        residual = invoice.amount_residual

        # 2. Desconciliar: el diferencial se deshace completo
        max_unrec = self._max_ids()
        before = self._roles(payment.move_id)
        igtf = bool(before["igtf"]) and not payment.advanced_move_ids
        self._unreconcile(invoice, payment)
        if igtf:
            advance = self._assert_became_advance(payment, before)
        self.assertEqual(invoice.payment_state, "not_paid")
        self.assertAlmostEqual(invoice.amount_residual, INVOICE_USD, 2)
        total_native, total_foreign, _d = self._exchange_since(max_move)
        self.assertAlmostEqual(total_native, 0.0, 2, "Tras desconciliar no queda diferencial nativo")
        self.assertAlmostEqual(total_foreign, 0.0, 2, "Tras desconciliar no queda diferencial alterno")
        if expect_exchange:
            self.assertTrue(self._exchange_since(max_unrec)[0], "La reversión del diferencial es un asiento nuevo")

        # 3. Volver a conciliar: mismo diferencial y misma fecha que anunció el wizard
        max_rec = self._max_ids()
        self._reconcile_again(invoice, payment)
        if not igtf:
            self._assert_said_is_real(said, max_rec, "reconciliación")
            self.assertEqual(invoice.payment_state, expected_state)
            self.assertAlmostEqual(invoice.amount_residual, residual, 2)
            return
        # Con IGTF el pago ya es un anticipo: se aplica con la regla de anticipos, no con la del pago.
        principal = self._assert_advance_applied(payment, advance)
        self.assertAlmostEqual(invoice.amount_residual, INVOICE_USD - principal, 2)
        # Diferencial: el de lo que se vuelve a aplicar; lo que antes cubría y ahora no, queda pendiente
        # (y sale del diferencial a la tasa del cruce).
        pending = (INVOICE_USD - principal) - residual
        native, _foreign, _dates = self._exchange_since(max_rec)
        self.assertAlmostEqual(native, said["native"] - pending * (RATE_TODAY - RATE_D1), 2)

    # Sin IGTF
    def test_01_no_igtf_overpay_open(self):
        self._full_flow(self.bank_usd_no_igtf, 1100.0, "open", False, "paid")

    def test_02_no_igtf_underpay_open(self):
        self._full_flow(self.bank_usd_no_igtf, 900.0, "open", False, "partial")

    def test_03_no_igtf_overpay_writeoff(self):
        self._full_flow(self.bank_usd_no_igtf, 1100.0, "reconcile", True, "paid")

    def test_04_no_igtf_underpay_writeoff(self):
        self._full_flow(self.bank_usd_no_igtf, 900.0, "reconcile", True, "paid")

    # Pago en Bs de la factura en USD (banco en Bs, sin IGTF): 1.000 USD de ayer valen 380.000 Bs ayer
    # y 390.294,40 Bs hoy
    def test_04a_bs_overpay_open(self):
        self._full_flow(self.bank_journal_bs, 400000.0, "open", False, "paid")

    def test_04b_bs_underpay_open(self):
        self._full_flow(self.bank_journal_bs, 350000.0, "open", False, "partial")

    def test_04c_bs_overpay_writeoff(self):
        self._full_flow(self.bank_journal_bs, 400000.0, "reconcile", True, "paid")

    def test_04d_bs_underpay_writeoff(self):
        self._full_flow(self.bank_journal_bs, 350000.0, "reconcile", True, "paid")

    # Con IGTF (3 %): el total escrito incluye el IGTF
    def test_05_igtf_overpay_open(self):
        self._full_flow(self.bank_journal_usd, 1200.0, "open", False, "paid")

    def test_06_igtf_underpay_open(self):
        self._full_flow(self.bank_journal_usd, 800.0, "open", False, "partial")

    def test_07_igtf_overpay_writeoff(self):
        # Con IGTF y la diferencia a una cuenta, el wizard no pide revisión. El pago en divisa es
        # indexado: se convierte a la tasa del pago, no a la de la factura.
        self._full_flow(self.bank_journal_usd, 1200.0, "reconcile", True, "paid", expect_exchange=False)

    def test_08_igtf_underpay_writeoff(self):
        # Pago de 800: principal 776,70 + IGTF 23,30, y 223,30 a la cuenta de diferencia (CxC 1.000). Al
        # desconciliar, el pago pasa a anticipo de 1.023,30 (CxC + IGTF); al volver a aplicarlo como anticipo,
        # se consume principal 993,50 + IGTF 29,80 y la factura queda con 6,50 USD pendientes.
        self._full_flow(self.bank_journal_usd, 800.0, "reconcile", True, "paid", expect_exchange=False)

    # --- período bloqueado ----------------------------------------------------------------------
    def _lock_case(self, journal, with_exception):
        invoice = self._posted_invoice(self.d2)
        self.company.fiscalyear_lock_date = self.d1
        if with_exception:
            self.env["account.lock_exception"].create({
                "company_id": self.company.id, "user_id": self.env.user.id,
                "lock_date_field": "fiscalyear_lock_date", "lock_date": self.d2,
                # Core checks it against the database clock, which the frozen date does not move.
                "end_datetime": self.env.cr.now() + timedelta(hours=1),
            })
        wizard = self._open_register(invoice, journal, 1100.0 if journal == self.bank_usd_no_igtf else 1200.0,
                                     self.d1, "open")
        expected = self.d1 if with_exception else self.today
        self.assertEqual(wizard.l10n_ve_posting_date, expected, "Fecha de publicación anunciada en vivo")
        self.assertEqual(bool(wizard.l10n_ve_date_message), not with_exception)
        said, payment, max_move = self._create_reviewed(wizard, invoice)
        self.assertEqual(said["posted"], expected, "Lo que dice la revisión")
        if with_exception:
            self.assertFalse(said["date_message"], "Con la excepción no se mueve ninguna fecha")
        else:
            self.assertIn(format_date(self.env, self.d1), said["date_message"])
            self.assertIn(format_date(self.env, self.today), said["date_message"])
            self.assertIn(self.bank_usd_no_igtf.name if journal == self.bank_usd_no_igtf else journal.name,
                          said["date_message"], "Nombra el diario del asiento que se mueve")
        self.assertEqual(payment.move_id.date, expected, "Lo que hace Odoo al publicar")
        self.assertAlmostEqual(abs(sum(payment._seek_for_lines()[0].mapped("balance"))), said["amount"], 2,
                               "Monto en Bs anunciado en la revisión")
        self._assert_said_is_real(said, max_move, "pago con bloqueo")
        return invoice, payment

    def test_09_locked_period_moves_payment_date(self):
        self._lock_case(self.bank_usd_no_igtf, with_exception=False)

    def test_10_locked_period_with_user_exception_keeps_date(self):
        self._lock_case(self.bank_usd_no_igtf, with_exception=True)

    def test_11_locked_period_igtf(self):
        self._lock_case(self.bank_journal_usd, with_exception=False)

    def test_11b_amount_changed_after_review_is_shown_again(self):
        """Confirming accepts what was on screen: a different amount is reviewed again."""
        invoice = self._posted_invoice(self.d2)
        self.company.fiscalyear_lock_date = self.d1
        wizard = self._open_register(invoice, self.bank_usd_no_igtf, 1100.0, self.d1, "open")
        wizard.with_context(**REVIEW).action_create_payments()
        self.assertTrue(wizard.l10n_ve_review_needed)
        with Form(wizard) as form:
            set_payment_amount(form, 500.0)
        action = wizard.with_context(**REVIEW, l10n_ve_payment_confirm=True).action_create_payments()
        self.assertEqual(action.get("res_model"), wizard._name, "Another amount was saved without review")
        self.assertTrue(wizard.l10n_ve_review_changed)
        self.assertFalse(self._payments())

    # --- pago múltiple desde la lista de facturas --------------------------------------------------
    def _batch(self, group):
        invoices = self._posted_invoice(self.d1) | self._posted_invoice(self.d1)
        action = invoices.action_register_payment()
        with Form(self.env["account.payment.register"].with_context(action["context"])) as form:
            form.journal_id = self.bank_usd_no_igtf
            form.payment_date = self.today
            if form.can_group_payments:
                form.group_payment = group
        wizard = form.record
        said, payments, max_move = self._create_reviewed(wizard, invoices[0])
        self.assertEqual(len(payments), 1 if group else 2)
        self.assertTrue(all(inv.payment_state in ("paid", "in_payment") for inv in invoices))
        self._assert_said_is_real(said, max_move, "lote")
        self.assertAlmostEqual(said["native"], 2 * INVOICE_USD * (RATE_TODAY - RATE_D1), delta=0.05,
                               msg="Total del lote: las dos facturas")
        self.assertAlmostEqual(sum(abs(sum(p._seek_for_lines()[0].mapped("balance"))) for p in payments),
                               said["amount"], 2, "Monto del lote en Bs")

    def test_14_batch_grouped(self):
        self._batch(group=True)

    def test_15_batch_one_payment_per_invoice(self):
        self._batch(group=False)

    # --- «Agregar» en la factura -------------------------------------------------------------------
    def _standalone_payment(self, journal, amount, date, advance=False):
        """Pago (o anticipo) publicado desde el formulario de Pagos, sin factura."""
        ctx = {"default_payment_type": "inbound", "default_partner_type": "customer"}
        if advance:
            ctx["default_is_advance_payment"] = True
        with Form(self.env["account.payment"].with_context(**ctx)) as form:
            form.partner_id = self.partner
            form.journal_id = journal
            form.amount = amount
            form.date = date
        payment = form.record
        payment.action_post()
        return payment

    def _credit_line(self, payment):
        return payment.move_id.line_ids.filtered(
            lambda l: l.account_id in (self.acc_receivable | self.advance_cust_acc) and l.credit and not l.reconciled)

    def _add(self, invoice, payment, expect_review=True):
        """Pulsa «Agregar» en el widget (mismo método que llama el JS). Con diferencial vuelve el wizard sin haber
        guardado nada; se marca la casilla con su `Form` y se aplica. Devuelve lo que dijo y desde dónde medir."""
        line = self._credit_line(payment)
        self.assertTrue(line, "El pago tiene crédito pendiente")
        max_move = self._max_ids()
        result = invoice.with_context({}).l10n_ve_assign_outstanding_reviewed(line[0].id)
        said = {"native": 0.0, "foreign": 0.0, "date": False}
        if isinstance(result, dict) and result.get("res_model") == "l10n_ve.exchange.review.wizard":
            self.assertTrue(expect_review, "Sin diferencial no debe abrir el wizard")
            self.assertEqual(self._max_ids(), max_move, "La revisión no deja asientos")
            self.assertAlmostEqual(invoice.amount_residual, INVOICE_USD, 2, "La factura sigue sin pagar")
            wizard = self.env[result["res_model"]].browse(result["res_id"])
            with Form(wizard) as form:
                said = {"native": form.native, "foreign": form.foreign, "date": fields.Date.to_date(form.date)}
                form.acknowledged = True
            close = wizard.action_apply()
            self.assertEqual(close.get("type"), "ir.actions.act_window_close")
        else:
            self.assertFalse(expect_review, "Había diferencial y se cruzó sin avisar: %s" % (
                self._exchange_since(max_move),))
            self.assertEqual(self._exchange_since(max_move)[:2], (0.0, 0.0))
        return said, max_move

    def test_16_add_outstanding_payment(self):
        """Pago de 1.000 USD de hoy (sin IGTF) aplicado con «Agregar» a la factura de ayer."""
        invoice = self._posted_invoice(self.d1)
        payment = self._standalone_payment(self.bank_usd_no_igtf, 1000.0, self.today)
        said, max_move = self._add(invoice, payment)
        self.assertEqual(invoice.payment_state, "paid")
        native, _f = self._assert_said_is_real(said, max_move, "agregar")
        self.assertAlmostEqual(native, INVOICE_USD * (RATE_TODAY - RATE_D1), delta=0.05)

    def test_17_add_advance_with_igtf(self):
        """Anticipo de 1.030 USD de hoy con IGTF aplicado con «Agregar» a la factura de ayer."""
        invoice = self._posted_invoice(self.d1)
        advance = self._standalone_payment(self.bank_journal_usd, 1030.0, self.today, advance=True)
        said, max_move = self._add(invoice, advance)
        self.assertEqual(invoice.payment_state, "paid")
        self._assert_said_is_real(said, max_move, "agregar anticipo")

    def test_18_add_same_day_applies_directly(self):
        invoice = self._posted_invoice(self.today)
        payment = self._standalone_payment(self.bank_usd_no_igtf, 1000.0, self.today)
        self._add(invoice, payment, expect_review=False)
        self.assertEqual(invoice.payment_state, "paid")

    def test_19_add_requires_acknowledgement(self):
        invoice = self._posted_invoice(self.d1)
        payment = self._standalone_payment(self.bank_usd_no_igtf, 1000.0, self.today)
        result = invoice.with_context({}).l10n_ve_assign_outstanding_reviewed(self._credit_line(payment).id)
        wizard = self.env[result["res_model"]].browse(result["res_id"])
        with self.assertRaises(UserError):
            wizard.action_apply()
        self.assertEqual(invoice.payment_state, "not_paid")

    def test_20_add_changed_since_shown(self):
        """Mientras el wizard está abierto, otro usuario aplica 400 USD del mismo pago a otra factura: al aplicar el
        diferencial ya no es el mostrado, no se guarda y se vuelve a mostrar con el nuevo monto."""
        invoice = self._posted_invoice(self.d1)
        payment = self._standalone_payment(self.bank_usd_no_igtf, 1000.0, self.today)
        result = invoice.with_context({}).l10n_ve_assign_outstanding_reviewed(self._credit_line(payment).id)
        wizard = self.env[result["res_model"]].browse(result["res_id"])
        with Form(wizard) as form:
            shown = form.native
            form.acknowledged = True

        other = self._posted_invoice(self.d1, price=400.0)
        other.with_context({}).js_assign_outstanding_line(self._credit_line(payment).id)
        self.assertEqual(other.payment_state, "paid")

        again = wizard.action_apply()
        self.assertEqual(again.get("res_model"), "l10n_ve.exchange.review.wizard")
        reshown = self.env[again["res_model"]].browse(again["res_id"])
        self.assertTrue(reshown.changed)
        self.assertAlmostEqual(reshown.native, 600.0 * (RATE_TODAY - RATE_D1), delta=0.05)
        self.assertNotAlmostEqual(reshown.native, shown, 2)
        self.assertEqual(invoice.payment_state, "not_paid")

    # --- fechas que Odoo mueve en los asientos del cruce -------------------------------------------
    def _add_review(self, invoice, payment):
        """«Agregar»: debe volver la revisión sin guardar nada. Devuelve lo que dice y desde dónde medir."""
        max_move = self._max_ids()
        result = invoice.with_context({}).l10n_ve_assign_outstanding_reviewed(self._credit_line(payment).id)
        self.assertEqual(result.get("res_model"), "l10n_ve.exchange.review.wizard")
        self.assertEqual(self._max_ids(), max_move, "La revisión no deja asientos")
        wizard = self.env[result["res_model"]].browse(result["res_id"])
        with Form(wizard) as form:
            said = {"native": form.native, "date": fields.Date.to_date(form.date), "date_message": form.date_message}
            form.acknowledged = True
        wizard.action_apply()
        self.assertEqual(invoice.payment_state, "paid")
        return said, max_move

    def test_23_add_past_documents_locked_period_nothing_moves(self):
        """Factura y pago de un mes pasado, con ese período bloqueado después de publicarlos: «Agregar» cruza con
        un asiento de HOY (el cruce del pago), así que el diferencial también va hoy, no se mueve ninguna fecha y
        la revisión no trae aviso de fecha. Lo que muestra es lo que queda."""
        first = self.today.replace(day=1)
        m_inv = first - timedelta(days=20)
        m_pay = m_inv + timedelta(days=5)
        for day, rate in ((m_inv, 360.0), (m_pay, 365.0), (first - timedelta(days=1), 366.0)):
            set_rate(self.env, self.currency_usd, day, self.company, rate)
        invoice = self._posted_invoice(m_inv)
        payment = self._standalone_payment(self.bank_usd_no_igtf, 1000.0, m_pay)
        self.company.sudo().fiscalyear_lock_date = first - timedelta(days=1)
        said, max_move = self._add_review(invoice, payment)
        self.assertFalse(said["date_message"], "Ninguna fecha se mueve: no hay aviso de fecha")
        native, _foreign, dates = self._exchange_since(max_move)
        self.assertEqual(dates, [said["date"]], "La fecha mostrada es la del asiento de diferencial")
        self.assertGreater(said["date"], first - timedelta(days=1), "Nada queda en el período bloqueado")
        self.assertAlmostEqual(native, said["native"], 2)

    # --- conciliación bancaria (enterprise) -------------------------------------------------------
    def test_21_bank_reconciliation(self):
        """Línea del extracto de hoy (1.000 USD) cruzada con la factura de ayer desde la conciliación bancaria: el
        wizard avisa el diferencial sin guardar nada, y al aplicar es el que se crea."""
        invoice = self._posted_invoice(self.d1)
        st_line = self.env["account.bank.statement.line"].create({
            "journal_id": self.bank_usd_no_igtf.id, "date": self.today, "amount": 1000.0,
            "partner_id": self.partner.id, "payment_ref": "Cobro 88008"})
        inv_line = invoice.line_ids.filtered(lambda l: l.account_id == self.acc_receivable)
        max_move = self._max_ids()
        result = st_line.l10n_ve_set_line_reviewed(inv_line.ids)
        self.assertEqual(result.get("res_model"), "l10n_ve.exchange.review.wizard")
        self.assertEqual(self._max_ids(), max_move, "La revisión no deja asientos")
        self.assertEqual(invoice.payment_state, "not_paid")
        self.assertFalse(st_line.is_reconciled)
        wizard = self.env[result["res_model"]].browse(result["res_id"])
        with Form(wizard) as form:
            said = {"native": form.native, "foreign": form.foreign, "date": fields.Date.to_date(form.date)}
            form.acknowledged = True
        wizard.action_apply()
        self.assertTrue(st_line.is_reconciled)
        self.assertEqual(invoice.payment_state, "paid")
        native, _f = self._assert_said_is_real(said, max_move, "conciliación bancaria")
        self.assertAlmostEqual(native, INVOICE_USD * (RATE_TODAY - RATE_D1), delta=0.05)

    def test_22_bank_reconciliation_same_day_direct(self):
        invoice = self._posted_invoice(self.today)
        st_line = self.env["account.bank.statement.line"].create({
            "journal_id": self.bank_usd_no_igtf.id, "date": self.today, "amount": 1000.0,
            "partner_id": self.partner.id, "payment_ref": "Cobro 88008 mismo día"})
        inv_line = invoice.line_ids.filtered(lambda l: l.account_id == self.acc_receivable)
        result = st_line.l10n_ve_set_line_reviewed(inv_line.ids)
        self.assertFalse(isinstance(result, dict) and result.get("res_model"), "Sin diferencial cruza directo")
        self.assertTrue(st_line.is_reconciled)

    # --- sin diferencial: no se molesta al usuario ------------------------------------------------
    def test_12_same_rate_no_review(self):
        """Factura y pago del mismo día (misma tasa) en USD: no hay diferencial ni cambio de fecha, el pago se crea
        al primer clic."""
        invoice = self._posted_invoice(self.today)
        wizard = self._open_register(invoice, self.bank_usd_no_igtf, 1000.0, self.today)
        _said, payment, max_move = self._create_reviewed(wizard, invoice, expect_review=False)
        self.assertEqual(invoice.payment_state, "paid")
        self.assertEqual(self._exchange_since(max_move)[:2], (0.0, 0.0))

    def test_13_without_review_context_unchanged(self):
        """Llamadas por código (sin el contexto del botón): el pago se crea como siempre."""
        invoice = self._posted_invoice(self.d1)
        wizard = self._open_register(invoice, self.bank_usd_no_igtf, 1000.0, self.today)
        action = wizard.action_create_payments()
        self.assertEqual(action.get("res_model"), "account.payment")
        self.assertEqual(invoice.payment_state, "paid")

    # --- Modules that send to another system (`_l10n_ve_skip_external`) ----------------------
    def _max_partial(self):
        self.env.flush_all()
        self.env.cr.execute("SELECT COALESCE(MAX(id), 0) FROM account_partial_reconcile")
        return self.env.cr.fetchone()[0]

    def _assert_sent_once(self, record, max_partial):
        """What was sent outside is exactly what was kept in Odoo: nothing from a rolled back rehearsal."""
        kept = self.env["account.partial.reconcile"].search([("id", ">", max_partial)])
        self.assertTrue(kept)
        self.assertEqual(sorted(record["sent"]), sorted(kept.ids))
        return kept

    def test_50_external_payment_without_review_sends_once(self):
        """Nothing to warn about, so the rehearsal would be kept, but the module skipped its call: it is
        rolled back and run for real, so everything is sent once."""
        invoice = self._posted_invoice(self.today)
        wizard = self._open_register(invoice, self.bank_usd_no_igtf, 1000.0, self.today)
        max_partial = self._max_partial()
        with external_sender(self.env) as record:
            self._create_reviewed(wizard, invoice, expect_review=False)
        kept = self._assert_sent_once(record, max_partial)
        self.assertEqual(len(record["created"]), 2 * len(kept), "Rehearsal and real run")
        self.assertEqual(invoice.payment_state, "paid")

    def test_51_external_payment_with_review_sends_once(self):
        """With an exchange difference: neither the rehearsal that shows the review nor the one on
        confirmation sends anything; only the real run does."""
        invoice = self._posted_invoice(self.d1)
        wizard = self._open_register(invoice, self.bank_journal_usd, 1030.0, self.today)
        max_partial = self._max_partial()
        with external_sender(self.env) as record:
            said, _payments, max_move = self._create_reviewed(wizard, invoice)
        self._assert_sent_once(record, max_partial)
        self._assert_said_is_real(said, max_move, "payment with an external module")

    def test_52_external_add_sends_once(self):
        invoice = self._posted_invoice(self.d1)
        payment = self._standalone_payment(self.bank_usd_no_igtf, 1000.0, self.today)
        max_partial = self._max_partial()
        with external_sender(self.env) as record:
            said, max_move = self._add(invoice, payment)
        self._assert_sent_once(record, max_partial)
        self._assert_said_is_real(said, max_move, "add with an external module")

    def test_53_external_bank_reconciliation_sends_once(self):
        invoice = self._posted_invoice(self.d1)
        st_line = self.env["account.bank.statement.line"].create({
            "journal_id": self.bank_usd_no_igtf.id, "date": self.today, "amount": 1000.0,
            "partner_id": self.partner.id, "payment_ref": "External collection 88008"})
        inv_line = invoice.line_ids.filtered(lambda l: l.account_id == self.acc_receivable)
        max_partial = self._max_partial()
        with external_sender(self.env) as record:
            result = st_line.l10n_ve_set_line_reviewed(inv_line.ids)
            self.assertFalse(record["sent"], "The review sends nothing")
            wizard = self.env[result["res_model"]].browse(result["res_id"])
            with Form(wizard) as form:
                form.acknowledged = True
            wizard.action_apply()
        self._assert_sent_once(record, max_partial)
        self.assertTrue(st_line.is_reconciled)

    def test_54_without_external_modules_runs_once(self):
        """If no module skips a call, the kept rehearsal is the real run: it is not repeated."""
        invoice = self._posted_invoice(self.today)
        wizard = self._open_register(invoice, self.bank_usd_no_igtf, 1000.0, self.today)
        max_partial = self._max_partial()
        with external_sender(self.env, asks_flag=False) as record:
            self._create_reviewed(wizard, invoice, expect_review=False)
        kept = self._assert_sent_once(record, max_partial)
        self.assertEqual(sorted(record["created"]), sorted(kept.ids))
