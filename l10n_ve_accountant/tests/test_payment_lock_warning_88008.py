"""TA-88008: pago en borrador con fecha en un período bloqueado. Lo que avisa el formulario (fecha de bloqueo,
fecha contable y monto) es lo que hace Odoo al publicar, según los permisos del usuario. Todo con `Form`."""
from datetime import timedelta

from odoo import Command, fields
from odoo.tests import Form, TransactionCase, tagged
from odoo.tools import date_utils

from .common_rates import set_rate

CONFIRM = {"l10n_ve_confirm_lock_date": True}  # lo pasa el botón «Confirmar» del formulario
RATE_D1, RATE_TODAY = 380.0, 390.2944


@tagged("post_install", "-at_install", "payment_lock_88008")
class TestPaymentLockWarning88008(TransactionCase):

    def setUp(self):
        super().setUp()
        self.company = self.env.ref("base.main_company")
        self.vef = self.env.ref("base.VEF")
        self.usd = self.env.ref("base.USD")
        self.vef.active = True
        self.usd.active = True
        self.company.write({"currency_id": self.vef.id, "foreign_currency_id": self.usd.id})
        self.today = fields.Date.context_today(self.env.user)
        self.d1 = self.today - timedelta(days=1)
        for date, rate in ((self.d1, RATE_D1), (self.today, RATE_TODAY)):
            set_rate(self.env, self.usd, date, self.company, rate)
        ids = [Command.set([self.company.id])]
        self.partner = self.env["res.partner"].create({"name": "Cliente bloqueo 88008"})
        self.bank = {}
        for currency, code in ((self.vef, "BL88V"), (self.usd, "BL88U")):
            account = self.env["account.account"].create({
                "name": f"Banco {code}", "code": f"10{code[-1]}88", "account_type": "asset_cash", "company_ids": ids,
                "currency_id": currency.id if currency != self.vef else False})
            journal = self.env["account.journal"].with_context(chart_template_load=True).create({
                "name": f"Banco {code}", "code": code, "type": "bank", "company_id": self.company.id,
                "default_account_id": account.id, "currency_id": currency.id})
            for line in journal.inbound_payment_method_line_ids | journal.outbound_payment_method_line_ids:
                line.payment_account_id = account
            self.bank[currency.name] = journal

    def _draft(self, date, currency="USD", amount=100.0):
        with Form(self.env["account.payment"].with_context(
                default_payment_type="inbound", default_partner_type="customer")) as form:
            form.partner_id = self.partner
            form.journal_id = self.bank[currency]
            form.amount = amount
            form.date = date
        return form.record

    def _lock(self, date, field="fiscalyear_lock_date"):
        self.company.sudo().write({field: date})

    def _exception(self, date):
        self.env["account.lock_exception"].create({
            "company_id": self.company.id, "user_id": self.env.user.id,
            "lock_date_field": "fiscalyear_lock_date", "lock_date": date,
            "end_datetime": fields.Datetime.now() + timedelta(hours=1),
        })

    def _confirm(self, payment):
        """Pulsa «Confirmar»; si sale el diálogo, lo acepta con su `Form`. Devuelve si salió el diálogo."""
        action = payment.with_context(**CONFIRM).action_post()
        if isinstance(action, dict) and action.get("res_model") == "l10n_ve.payment.lock.confirm":
            self.assertEqual(payment.state, "draft", "El diálogo no publica nada")
            with Form(self.env[action["res_model"]].with_context(action["context"])) as form:
                self.assertIn(payment.l10n_ve_date_message, form.message)
            form.record.action_confirm()
            return True
        return False

    def _notes(self, payment):
        return payment.message_ids.filtered(lambda m: "the period was locked" in (m.body or "")
                                            or "estaba bloqueado" in (m.body or ""))

    def _liquidity_balance(self, payment):
        return abs(sum(payment._seek_for_lines()[0].mapped("balance")))

    def test_01_free_date_no_warning(self):
        payment = self._draft(self.d1)
        self.assertFalse(payment.l10n_ve_date_message)
        self.assertEqual(payment.l10n_ve_posting_date, self.d1)
        self.assertFalse(self._confirm(payment), "Sin bloqueo no hay diálogo")
        self.assertEqual(payment.move_id.date, self.d1)
        self.assertFalse(self._notes(payment))

    def test_02_locked_warning_dialog_and_note(self):
        """Bloqueo fiscal al día del pago: el aviso dice bloqueo, fecha contable y monto; «Confirmar» abre el
        diálogo; al aceptar se publica en la fecha anunciada, con los Bs anunciados, y queda la nota."""
        self._lock(self.d1)
        payment = self._draft(self.d1)
        self.assertEqual(payment.l10n_ve_posting_date, self.today)
        message = payment.l10n_ve_date_message
        self.assertTrue(message)
        self.assertIn(fields.Date.to_string(self.today)[:4], message)
        announced_bs = 100.0 * RATE_D1
        self.assertIn("38,000.00", message.replace("38.000,00", "38,000.00"), "Monto en Bs a la tasa del pago")
        self.assertTrue(self._confirm(payment), "Fecha bloqueada: sale el diálogo")
        self.assertEqual(payment.move_id.date, self.today, "Fecha anunciada")
        self.assertAlmostEqual(self._liquidity_balance(payment), announced_bs, 2, "Monto anunciado")
        self.assertTrue(self._notes(payment), "Queda la nota en el chatter")
        self.assertFalse(payment.l10n_ve_date_message, "Publicado, ya no avisa")

    def test_03_go_back_posts_nothing(self):
        self._lock(self.d1)
        payment = self._draft(self.d1)
        action = payment.with_context(**CONFIRM).action_post()
        self.assertEqual(action["res_model"], "l10n_ve.payment.lock.confirm")
        # «Volver y cambiar la fecha» cierra el diálogo: se cambia la fecha en el formulario
        with Form(payment) as form:
            form.date = self.today
            self.assertFalse(form.l10n_ve_date_message, "Con fecha libre el aviso desaparece")
        self.assertFalse(self._confirm(payment))
        self.assertEqual(payment.move_id.date, self.today)
        self.assertFalse(self._notes(payment))

    def test_04_user_exception_keeps_date(self):
        """Con una excepción de bloqueo vigente para el usuario, la fecha no cambia: no hay aviso."""
        self._lock(self.d1)
        self._exception(self.d1 - timedelta(days=1))
        payment = self._draft(self.d1)
        self.assertFalse(payment.l10n_ve_date_message)
        self.assertFalse(self._confirm(payment))
        self.assertEqual(payment.move_id.date, self.d1)

    def test_05_hard_lock_has_no_exception(self):
        """El bloqueo definitivo avisa a todos, aunque el usuario tenga excepción del bloqueo fiscal."""
        self._lock(self.d1)
        self._exception(self.d1 - timedelta(days=1))
        self._lock(self.d1, "hard_lock_date")
        payment = self._draft(self.d1)
        self.assertTrue(payment.l10n_ve_date_message)
        self.assertTrue(self._confirm(payment))
        self.assertEqual(payment.move_id.date, self.today)

    def test_06_code_call_posts_without_dialog_but_notes(self):
        """Por código (sin el contexto del botón) se publica como siempre, y queda la nota."""
        self._lock(self.d1)
        payment = self._draft(self.d1)
        payment.action_post()
        self.assertEqual(payment.move_id.date, self.today)
        self.assertTrue(self._notes(payment))

    def test_07_previous_month_goes_to_end_of_that_month(self):
        """Regla de la secuencia: bloqueo en un mes anterior y hoy en un mes posterior -> último día del mes del
        primer día libre."""
        first_day = date_utils.start_of(self.today, "month")
        pay_date = first_day - timedelta(days=10)
        set_rate(self.env, self.usd, pay_date, self.company, 370.0)
        self._lock(pay_date)
        payment = self._draft(pay_date, currency="VEF", amount=1000.0)
        expected = date_utils.end_of(pay_date + timedelta(days=1), "month")
        set_rate(self.env, self.usd, expected, self.company, 375.0)  # l10n_ve pide la tasa del día contable
        self.assertEqual(payment.l10n_ve_posting_date, expected)
        self.assertTrue(self._confirm(payment))
        self.assertEqual(payment.move_id.date, expected, "Lo que anunció el aviso")
