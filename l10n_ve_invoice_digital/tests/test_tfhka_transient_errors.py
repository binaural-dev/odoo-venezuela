import json
from unittest.mock import MagicMock, patch

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.l10n_ve_invoice_digital.models.tfhka_digitalization_mixin import MAX_CONNECTION_RETRIES

from . import test_tfhka_digitalization_mixin as mixin_tests

POST = "odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.requests.post"


def _response(status, body):
    response = MagicMock(status_code=status)
    if isinstance(body, dict):
        response.text = json.dumps(body)
        response.json.return_value = body
    else:
        response.text = body
        response.json.side_effect = ValueError("not json")
    return response


HTML_502 = _response(502, "<html><body>502 Bad Gateway</body></html>")


class FakeTfhka:
    """Imprenta simulada. ``emision`` es la cola de respuestas de /Emision;
    agotada, responde éxito. ``last`` es lo que devuelve /UltimoDocumento y
    ``docs`` lo que devuelve /EstadoDocumento. Con ``echo=False`` la imprenta
    no dice de qué transacción es un documento."""

    def __init__(self, emision=(), accepts_before_failing=False, echo=True):
        self.emision = list(emision)
        self.accepts_before_failing = accepts_before_failing
        self.echo = echo
        self.last = 100
        self.sent = []
        self.docs = {}
        self.last_queries = 0

    def accept(self, number, transaction_id):
        self.last = number
        self.docs[number] = {
            "numeroControl": "00-%s" % number,
            "transaccionId": transaction_id if self.echo else "",
        }

    def __call__(self, url, json=None, **kwargs):
        if url.endswith("/ConsultaNumeraciones"):
            return _response(200, {"codigo": "200", "numeraciones": [
                {"serie": "NO APLICA", "correlativo": "1", "hasta": "100000"}]})
        if url.endswith("/UltimoDocumento"):
            self.last_queries += 1
            return _response(200, {"codigo": "200", "numeroDocumento": self.last})
        if url.endswith("/EstadoDocumento"):
            state = self.docs.get(int(json["numeroDocumento"]))
            if not state:
                return _response(200, {"codigo": "203", "mensaje": "No existe"})
            return _response(200, {"codigo": "200", "estado": state})
        if url.endswith("/Emision"):
            identification = json["documentoElectronico"]["encabezado"]["identificacionDocumento"]
            number = int(identification["numeroDocumento"])
            self.sent.append(number)
            if self.emision:
                if self.accepts_before_failing:
                    self.accept(number, identification["transaccionId"])
                return self.emision.pop(0)
            if number in self.docs:
                return _response(200, {"codigo": "201", "mensaje": "Documento duplicado"})
            self.accept(number, identification["transaccionId"])
            return _response(200, {"codigo": "200", "resultado": {"numeroControl": "00-%s" % number}})
        return _response(200, {"codigo": "200"})


@tagged("post_install", "-at_install", "tfhka_transient")
class TestTfhkaTransientErrors(TransactionCase):

    _create_draft_or_posted = mixin_tests.TestTfhkaDigitalizationMixin._create_invoice

    def _create_invoice(self, journal=None):
        """Factura confirmada de verdad: en un diario digital, action_post()
        puede devolver la alerta previa y dejarla en borrador."""
        invoice = self._create_draft_or_posted(journal=journal)
        if invoice.state != "posted":
            self.env["move.action.post.alert.wizard"].create({"move_id": invoice.id}).action_confirm()
        self.assertEqual(invoice.state, "posted")
        return invoice

    def setUp(self):
        super().setUp()
        self.env.user.tz = "America/Caracas"
        self.company = self.env.ref("base.main_company")
        self.company.write({
            "invoice_digital_tfhka": True,
            "url_tfhka": "https://api.tfhka.com",
            "token_auth_tfhka": "token_fake",
            "country_id": self.env.ref("base.ve").id,
        })

        seq = self.env["ir.sequence"].create({"name": "Sec Test", "prefix": "INV/", "padding": 4})
        self.journal = self.env["account.journal"].create({
            "name": "Diario Digital Test",
            "code": "DDT",
            "type": "sale",
            "company_id": self.company.id,
            "digital_invoice": True,
            "sequence_id": seq.id,
        })
        # Segundo diario digital, para probar que el encolado por diario
        # (HD-15734) no deja que un error en uno frene al otro.
        seq2 = self.env["ir.sequence"].create({"name": "Sec Test 2", "prefix": "INV2/", "padding": 4})
        self.journal2 = self.env["account.journal"].create({
            "name": "Diario Digital Test 2",
            "code": "DDT2",
            "type": "sale",
            "company_id": self.company.id,
            "digital_invoice": True,
            "sequence_id": seq2.id,
        })
        self.partner = self.env["res.partner"].create({
            "name": "Cliente Test",
            "vat": "J12345678",
            "prefix_vat": "J",
            "is_company": True,
            "country_id": self.env.ref("base.ve").id,
            "phone": "04141234567",
            "email": "test@test.com",
            "street": "Calle Test",
        })
        self.tax_group = self.env["account.tax.group"].create({"name": "IVA 16%"})
        self.tax_iva16 = self.env["account.tax"].create({
            "name": "IVA 16%",
            "amount": 16,
            "amount_type": "percent",
            "type_tax_use": "sale",
            "tax_group_id": self.tax_group.id,
        })
        self.acc_income = self.env["account.account"].create({
            "name": "Ingresos",
            "code": "4001",
            "account_type": "income",
            "company_ids": [Command.link(self.company.id)],
        })
        self.company.write({
            "digitalization_with_payment_tfhka": False,
            "notify_email_tfhka": True,
            "group_sales_invoicing_series": False,
        })
        # La consulta de números ya tomados lee tfhka.api.log, que se escribe en un cursor aparte: sin
        # el modo test del registro, la transacción del test no lo ve.
        self.registry_enter_test_mode()

    def _queued_invoice(self):
        invoice = self._create_invoice()
        invoice._tfhka_enqueue_digitalization()
        return invoice

    def _tick(self):
        self.env["account.move"]._tfhka_cron_process_queue_multi(["account.move"])

    def test_a_single_502_then_success(self):
        invoice = self._queued_invoice()
        fake = FakeTfhka([HTML_502])
        with patch(POST, fake):
            self._tick()
            self.assertEqual(invoice.tfhka_digitalization_state, "queued")
            self.assertEqual(invoice.tfhka_connection_retry_count, 1)
            self._tick()
        self.assertEqual(invoice.tfhka_digitalization_state, "success")
        self.assertEqual(invoice.tfhka_connection_retry_count, 0)
        self.assertEqual(fake.sent, [101, 101])

    def test_a_503_and_504_are_retried(self):
        fake = FakeTfhka()
        for status in (503, 504):
            invoice = self._queued_invoice()
            fake.emision = [_response(status, "gateway")]
            with patch(POST, fake):
                self._tick()
                self.assertEqual(invoice.tfhka_digitalization_state, "queued", status)
                self._tick()
            self.assertEqual(invoice.tfhka_digitalization_state, "success", status)

    def test_b_persistent_502_ends_in_error(self):
        invoice = self._queued_invoice()
        waiting = self._queued_invoice()
        fake = FakeTfhka([HTML_502] * 10)
        with patch(POST, fake):
            for attempt in range(1, MAX_CONNECTION_RETRIES):
                self._tick()
                self.assertEqual(invoice.tfhka_digitalization_state, "queued")
                self.assertEqual(invoice.tfhka_connection_retry_count, attempt)
            self._tick()
            self.assertEqual(invoice.tfhka_digitalization_state, "error")
            self._tick()
        self.assertEqual(len(fake.sent), MAX_CONNECTION_RETRIES)
        self.assertEqual(waiting.tfhka_digitalization_state, "queued")
        alerts = self.env["account.move"]._tfhka_digitalization_alert_data(["account.move"])
        self.assertIn(invoice.display_name, [alert["name"] for alert in alerts])

    def test_c_business_code_is_never_retried(self):
        for status, code, state in ((502, "203", "data_error"), (400, "205", "data_error"),
                                    (502, "201", "error"), (200, "203", "data_error")):
            invoice = self._queued_invoice()
            fake = FakeTfhka([_response(status, {"codigo": code, "mensaje": "x", "validaciones": []})])
            with patch(POST, fake):
                self._tick()
            self.assertEqual(invoice.tfhka_digitalization_state, state, (status, code))
            self.assertEqual(invoice.tfhka_connection_retry_count, 0)
            self.assertEqual(len(fake.sent), 1)
            invoice.write({"tfhka_digitalization_state": "none"})

    def test_d_502_after_tfhka_accepted_is_registered_without_resending(self):
        invoice = self._queued_invoice()
        waiting = self._queued_invoice()
        fake = FakeTfhka([HTML_502], accepts_before_failing=True)
        with patch(POST, fake):
            self._tick()
            self.assertEqual(invoice.tfhka_sent_number, "101")
            self._tick()
        self.assertEqual(invoice.tfhka_digitalization_state, "success")
        self.assertEqual(invoice.correlative, "00-101")
        self.assertFalse(invoice.tfhka_sent_number)
        self.assertEqual(waiting.tfhka_digitalization_state, "success")
        self.assertEqual(fake.sent, [101, 102])

    def test_duplicate_code_of_own_document_is_registered(self):
        invoice = self._queued_invoice()
        fake = FakeTfhka([_response(200, {"codigo": "201", "mensaje": "Documento duplicado"})],
                         accepts_before_failing=True)
        with patch(POST, fake):
            self._tick()
        self.assertEqual(invoice.tfhka_digitalization_state, "success")
        self.assertEqual(invoice.correlative, "00-101")
        self.assertEqual(fake.sent, [101])

    def test_authentication_502_is_retried(self):
        self.company.write({"username_tfhka": "u", "password_tfhka": "p"})
        invoice = self._queued_invoice()
        fake = FakeTfhka()
        down = [True]

        def post(url, json=None, **kwargs):
            if url.endswith("/Autenticacion"):
                if down[0]:
                    return HTML_502
                return _response(200, {"codigo": 200, "token": "new_token"})
            if down[0]:
                return _response(401, "unauthorized")
            return fake(url, json=json, **kwargs)

        with patch(POST, post):
            self._tick()
            self.assertEqual(invoice.tfhka_digitalization_state, "queued")
            self.assertEqual(invoice.tfhka_connection_retry_count, 1)
            down[0] = False
            self._tick()
        self.assertEqual(invoice.tfhka_digitalization_state, "success")

    def test_500_and_read_timeout_are_retried(self):
        fake = FakeTfhka()
        for failure in (_response(500, "boom"), _response(520, "boom")):
            invoice = self._queued_invoice()
            fake.emision = [failure]
            with patch(POST, fake):
                self._tick()
                self.assertEqual(invoice.tfhka_digitalization_state, "queued")
                self._tick()
            self.assertEqual(invoice.tfhka_digitalization_state, "success")

    # ------------------------------------------------------------------
    # Numeración compartida entre diarios
    # ------------------------------------------------------------------

    def test_e_number_taken_by_another_journal_does_not_block(self):
        first = self._queued_invoice()
        other = self._create_invoice(journal=self.journal2)
        other._tfhka_enqueue_digitalization()
        fake = FakeTfhka([HTML_502])
        with patch(POST, fake):
            self._tick()
            self.assertEqual(other.tfhka_digitalization_state, "success")
            self._tick()
        self.assertEqual(first.tfhka_digitalization_state, "success")
        self.assertEqual(fake.sent, [101, 101, 102])

    # ------------------------------------------------------------------
    # Salida de un documento sin confirmar
    # ------------------------------------------------------------------

    def _blocked_by_guard(self):
        invoice = self._queued_invoice()
        waiting = self._queued_invoice()
        fake = FakeTfhka([HTML_502], accepts_before_failing=True, echo=False)
        with patch(POST, fake):
            self._tick()
            self._tick()
        self.assertEqual(invoice.tfhka_digitalization_state, "error")
        self.assertEqual(invoice.tfhka_sent_number, "101")
        return invoice, waiting, fake

    def test_f_not_issued_sends_it_again(self):
        invoice, waiting, fake = self._blocked_by_guard()
        with patch(POST, fake):
            invoice.action_tfhka_confirm_not_issued()
            self.assertEqual(invoice.tfhka_digitalization_state, "queued")
            self._tick()
        self.assertEqual(invoice.tfhka_digitalization_state, "success")
        self.assertEqual(waiting.tfhka_digitalization_state, "success")
        self.assertEqual(fake.sent, [101, 102, 103])

    def test_g_issued_is_registered_without_sending(self):
        invoice, waiting, fake = self._blocked_by_guard()
        action = invoice.action_tfhka_open_issued_wizard()
        wizard = self.env["tfhka.issued.wizard"].with_context(**action["context"]).create(
            {"control_number": "00-00000101"}
        )
        with patch(POST, fake):
            wizard.action_confirm()
            self.assertEqual(invoice.tfhka_digitalization_state, "success")
            self.assertTrue(invoice.is_digitalized)
            self.assertEqual(invoice.correlative, "00-00000101")
            self.assertFalse(invoice.tfhka_sent_number)
            self._tick()
        self.assertEqual(waiting.tfhka_digitalization_state, "success")
        self.assertEqual(fake.sent, [101, 102])

    def test_h_resolving_requires_accounting_administrator(self):
        invoice, _waiting, _fake = self._blocked_by_guard()
        user = new_test_user(self.env, login="tfhka_clerk", groups="account.group_account_invoice")
        with self.assertRaises(AccessError):
            invoice.with_user(user).action_tfhka_confirm_not_issued()
        with self.assertRaises(AccessError):
            invoice.with_user(user).action_tfhka_open_issued_wizard()

    def test_i_cancelled_document_releases_the_queue(self):
        invoice = self._queued_invoice()
        waiting = self._queued_invoice()
        fake = FakeTfhka([_response(200, {"codigo": "203", "mensaje": "x"})])
        with patch(POST, fake):
            self._tick()
            invoice.button_draft()
            invoice.button_cancel()
            self._tick()
        self.assertEqual(waiting.tfhka_digitalization_state, "success")

    def test_unconfirmed_document_cannot_be_edited_or_cancelled(self):
        invoice, _waiting, _fake = self._blocked_by_guard()
        with self.assertRaises(UserError):
            invoice.button_draft()
        with self.assertRaises(UserError):
            invoice.button_cancel()
        invoice.action_tfhka_confirm_not_issued()
        self.assertFalse(invoice.tfhka_sent_number)

    def test_resend_queries_last_document_only_once(self):
        invoice = self._queued_invoice()
        fake = FakeTfhka([HTML_502])
        with patch(POST, fake):
            self._tick()
            fake.last_queries = 0
            self._tick()
        self.assertEqual(invoice.tfhka_digitalization_state, "success")
        self.assertEqual(fake.last_queries, 1)

    def test_internal_failure_after_accepting_is_not_sent_twice(self):
        fake = FakeTfhka(accepts_before_failing=True)
        for status, body in ((200, {"codigo": "500"}), (200, {"codigo": "99"}), (429, "slow down")):
            invoice = self._queued_invoice()
            fake.emision = [_response(status, body)]
            sent = len(fake.sent)
            with patch(POST, fake):
                self._tick()
                self.assertEqual(invoice.tfhka_digitalization_state, "queued", body)
                self._tick()
            self.assertEqual(invoice.tfhka_digitalization_state, "success", body)
            self.assertEqual(len(fake.sent), sent + 1, body)

    def test_upgrade_backfills_and_never_trusts_a_foreign_document(self):
        invoice = self._queued_invoice()
        fake = FakeTfhka([HTML_502], accepts_before_failing=True)
        with patch(POST, fake):
            self._tick()
            # Como quedaba antes de actualizar: sin número ni transacción.
            invoice.write({"tfhka_sent_number": False, "tfhka_transaction_id": False})
            self.env["account.move"]._tfhka_backfill_sent_number()
            self.assertEqual(invoice.tfhka_sent_number, "101")
            self._tick()
        self.assertEqual(invoice.tfhka_digitalization_state, "error")
        self.assertEqual(fake.sent, [101])

    def test_failed_registration_leaves_nothing_half_done(self):
        invoice = self._queued_invoice()
        with self.assertRaises(AttributeError):
            # Sin "resultado": falla después de marcarla digitalizada.
            self.env["tfhka.document.service"]._register_success(invoice, {}, "999")
        self.assertFalse(invoice.is_digitalized)

    def _shared_numbering_queue(self):
        """Dos diarios con la misma numeración: dos facturas en el segundo
        diario y una posterior en el primero, que la cola procesa antes."""
        self.journal2.sequence_id = self.journal.sequence_id
        self.journal.sequence_id.number_next_actual = 10
        first = self._create_invoice(journal=self.journal2)
        waiting = self._create_invoice(journal=self.journal2)
        other = self._create_invoice()
        self.assertEqual(waiting.sequence_number, first.sequence_number + 1)
        fake = FakeTfhka()
        fake.last = first.sequence_number - 1
        return first, waiting, other, fake

    def test_shared_numbering_does_not_stick_on_a_taken_name(self):
        """TFHKA asigna a una factura el número que en Odoo tiene otra del
        mismo diario que aún no se ha emitido."""
        first, waiting, other, fake = self._shared_numbering_queue()
        for invoice in (first, waiting, other):
            invoice._tfhka_enqueue_digitalization()
        with patch(POST, fake):
            self._tick()
            self._tick()
        documents = first | waiting | other
        self.assertEqual(documents.mapped("tfhka_digitalization_state"), ["success"] * 3)
        for invoice, number in ((other, 10), (first, 11), (waiting, 12)):
            self.assertEqual(invoice.sequence_number, number)
            self.assertEqual(invoice.correlative, "00-%s" % number)
        # "first" tomó el nombre que tenía "waiting": se intercambiaron.
        self.assertIn("Renamed from", " ".join(waiting.message_ids.mapped("body")))

    def test_shared_numbering_next_invoice_while_others_wait(self):
        first, waiting, other, fake = self._shared_numbering_queue()
        other._tfhka_enqueue_digitalization()
        with patch(POST, fake):
            self._tick()
        self.assertEqual(other.tfhka_digitalization_state, "success")
        later = self._create_invoice(journal=self.journal2)
        self.assertEqual(later.state, "posted")
        self.assertNotIn(later.name, (first.name, waiting.name))

    def test_late_recovery_does_not_move_the_sequence_back(self):
        """Una factura emitida sin respuesta se recupera cuando otro diario ya
        usó números más altos: la secuencia no puede volver atrás."""
        first, waiting, other, fake = self._shared_numbering_queue()
        fake.emision = [_response(502, "<html>502</html>")]
        fake.accepts_before_failing = True
        for invoice in (first, waiting, other):
            invoice._tfhka_enqueue_digitalization()
        with patch(POST, fake):
            self._tick()
            self._tick()
        documents = first | waiting | other
        self.assertEqual(documents.mapped("tfhka_digitalization_state"), ["success"] * 3)
        self.assertEqual(sorted(documents.mapped("sequence_number")), [10, 11, 12])
        later = self._create_invoice(journal=self.journal2)
        self.assertEqual(later.state, "posted")
        self.assertEqual(later.sequence_number, 13)

    def test_j_answered_rejection_and_null_code(self):
        rejected = self._queued_invoice()
        fake = FakeTfhka([_response(502, {"codigo": "203", "mensaje": "x"})])
        with patch(POST, fake):
            self._tick()
            fake.last = 101
            rejected.action_tfhka_retry_digitalization()
            self._tick()
        self.assertEqual(rejected.tfhka_digitalization_state, "success")

        invoice = self._queued_invoice()
        with patch(POST, FakeTfhka([_response(502, {"codigo": None})])):
            self._tick()
        self.assertEqual(invoice.tfhka_digitalization_state, "queued")
