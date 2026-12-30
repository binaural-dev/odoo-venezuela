from unittest.mock import patch

from odoo import Command, _, fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged

REQUEST_PATCH = "odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request"
GET_SERIES_PATCH = (
    "odoo.addons.l10n_ve_invoice_digital.services.tfhka_document_service.TfhkaDocumentService._get_series"
)


def _mock_api(last_document_number=0):
    """Respuestas simuladas de TFHKA para ultimo_documento, asignar_numeraciones,
    consulta_numeraciones y emision (mismo estilo que test_account_move.mock_api)."""

    def _side_effect(company, endpoint_key, payload, *args, **kwargs):
        if endpoint_key == "ultimo_documento":
            # Sin documentos emitidos TFHKA responde 203 y _request devuelve 0.
            if not last_document_number:
                return 0
            return {"codigo": "200", "numeroDocumento": last_document_number}
        if endpoint_key == "asignar_numeraciones":
            detalle = payload["detalleAsignacion"][0]
            return {
                "codigo": "200",
                "mensaje": "Números de Control reservados exitosamente",
                "detallesReserva": [{
                    "numeroDocumentoInicio": int(detalle["numeroDocumentoInicio"]),
                    "numeroDocumentoFin": int(detalle["numeroDocumentoFin"]),
                    "serie": detalle["serie"],
                }],
            }
        if endpoint_key == "consulta_numeraciones":
            return {
                "codigo": "200",
                "numeraciones": [{"serie": "NO APLICA", "hasta": "100000", "correlativo": "1"}],
            }
        if endpoint_key == "emision":
            return {"codigo": "200", "resultado": {"numeroControl": "00-00000099"}}
        return None

    return _side_effect


def _calls(mock_request, endpoint_key):
    return [call for call in mock_request.call_args_list if call.args[1] == endpoint_key]


@tagged("post_install", "-at_install", "l10n_ve_invoice_digital", "tfhka_batch_service")
class TestTfhkaBatchService(TransactionCase):

    def setUp(self):
        super().setUp()
        self.env.user.tz = "America/Caracas"
        self.company = self.env.ref("base.main_company")
        self.currency_usd = self.env.ref("base.USD")
        self.currency_vef = self.env.ref("base.VEF")
        self.currency_vef.active = True
        self.company.write({
            "currency_id": self.currency_usd.id,
            "currency_foreign_id": self.currency_vef.id,
            "country_id": self.env.ref("base.ve").id,
            "invoice_digital_tfhka": True,
            "digitalization_with_payment_tfhka": True,
            "payment_mode_tfhka": "credit",
            "batch_invoicing_tfhka": True,
            "url_tfhka": "https://api.tfhka.com",
            "token_auth_tfhka": "token_fake",
        })
        self.env.user.company_id = self.company.id

        self.acc_income = self.env["account.account"].search(
            [("code", "=", "4001"), ("company_id", "=", self.company.id)], limit=1
        ) or self.env["account.account"].create({
            "name": "Ingresos",
            "code": "4001",
            "account_type": "income",
            "company_id": self.company.id,
        })
        sequence = self.env["ir.sequence"].create({
            "name": "Secuencia Factura Lote",
            "prefix": "LOT/",
            "padding": 8,
            "number_next_actual": 2,
        })
        refund_sequence = self.env["ir.sequence"].create({
            "name": "Nota de credito Lote",
            "prefix": "LNC/",
            "padding": 8,
            "number_next_actual": 2,
        })
        self.journal = self.env["account.journal"].create({
            "name": "Diario Ventas Lote",
            "code": "VLOT",
            "type": "sale",
            "sequence_id": sequence.id,
            "refund_sequence_id": refund_sequence.id,
            "company_id": self.company.id,
            "digital_invoice": True,
        })
        self.partner = self.env["res.partner"].create({
            "name": "Cliente Lote",
            "vat": "J12345678",
            "prefix_vat": "J",
            "country_id": self.env.ref("base.ve").id,
            "phone": "04141234567",
            "email": "cliente@lote.com",
            "street": "Calle Lote 123",
        })
        tax_group = self.env["account.tax.group"].create({"name": "IVA"})
        self.tax_iva16 = self.env["account.tax"].create({
            "name": "IVA 16% Lote",
            "amount": 16,
            "amount_type": "percent",
            "type_tax_use": "sale",
            "tax_group_id": tax_group.id,
        })
        self.product = self.env["product.product"].create({
            "name": "Producto Lote",
            "type": "service",
            "list_price": 100,
            "taxes_id": [Command.set([self.tax_iva16.id])],
        })
        self.batch_service = self.env["tfhka.batch.service"]

    def _create_invoice(self, post=True, journal=None, move_type="out_invoice"):
        journal = journal or self.journal
        invoice = self.env["account.move"].create({
            "name": journal.sequence_id.next_by_id(),
            "move_type": move_type,
            "partner_id": self.partner.id,
            "currency_id": self.currency_usd.id,
            "foreign_currency_id": self.currency_vef.id,
            "foreign_rate": 38,
            "foreign_inverse_rate": 38,
            "manually_set_rate": True,
            "invoice_date": fields.Date.context_today(self.env.user),
            "journal_id": journal.id,
            "correlative": 1,
            "invoice_line_ids": [Command.create({
                "product_id": self.product.id,
                "quantity": 1,
                "price_unit": 100,
                "tax_ids": [Command.set([self.tax_iva16.id])],
                "account_id": self.acc_income.id,
            })],
        })
        if post:
            invoice.with_context(move_action_post_alert=True).action_post()
        return invoice

    # ------------------------------------------------------------------
    # Caso feliz
    # ------------------------------------------------------------------

    @patch(REQUEST_PATCH)
    def test_01_create_batch_reserves_sequence_range_and_enqueues(self, mock_request):
        inv1 = self._create_invoice()
        inv2 = self._create_invoice()
        mock_request.side_effect = _mock_api(last_document_number=inv1.sequence_number - 1)

        result = self.batch_service.create_batch(inv1 + inv2)

        self.assertEqual(result["params"]["type"], "success")
        # En 17.0 el número reservado es el sequence_number de Odoo: es lo que
        # se manda a TFHKA en modo pago y el nombre de la factura no cambia.
        self.assertEqual(inv1.tfhka_batch_document_number, inv1.sequence_number)
        self.assertEqual(inv2.tfhka_batch_document_number, inv2.sequence_number)
        self.assertTrue(inv1.tfhka_batch_ref)
        self.assertEqual(inv1.tfhka_batch_ref, inv2.tfhka_batch_ref)
        self.assertEqual(
            inv1.tfhka_batch_ref, "01-NA-%s-%s" % (inv1.sequence_number, inv2.sequence_number)
        )
        self.assertEqual(inv1.tfhka_digitalization_state, "queued")
        self.assertEqual(inv2.tfhka_digitalization_state, "queued")

        assign_calls = _calls(mock_request, "asignar_numeraciones")
        self.assertEqual(len(assign_calls), 1)
        detalle = assign_calls[0].args[2]["detalleAsignacion"][0]
        self.assertEqual(detalle["numeroDocumentoInicio"], str(inv1.sequence_number))
        self.assertEqual(detalle["numeroDocumentoFin"], str(inv2.sequence_number))
        self.assertEqual(detalle["tipoDocumento"], "01")
        self.assertEqual(detalle["serie"], "")

    @patch(REQUEST_PATCH)
    def test_02_queue_order_follows_numbering_not_selection_order(self, mock_request):
        inv1 = self._create_invoice()
        inv2 = self._create_invoice()
        inv3 = self._create_invoice()
        mock_request.side_effect = _mock_api(last_document_number=inv1.sequence_number - 1)

        # Selección en desorden: el lote debe ordenar por numeración.
        self.batch_service.create_batch(inv3 + inv1 + inv2)

        self.assertLess(inv1.tfhka_queued_at, inv2.tfhka_queued_at)
        self.assertLess(inv2.tfhka_queued_at, inv3.tfhka_queued_at)
        queued = self.env["account.move"].search(
            [("id", "in", (inv1 + inv2 + inv3).ids), ("tfhka_digitalization_state", "=", "queued")],
            order="tfhka_queued_at asc, id asc",
        )
        self.assertEqual(queued, inv1 + inv2 + inv3)

    def test_03_create_batch_returns_false_for_empty_recordset(self):
        self.assertFalse(self.batch_service.create_batch(self.env["account.move"]))

    def test_04_action_on_account_move_delegates_to_service(self):
        inv = self._create_invoice()
        with patch(
            "odoo.addons.l10n_ve_invoice_digital.services.tfhka_batch_service."
            "TfhkaBatchService.create_batch",
            return_value={"ok": True},
        ) as mock_create:
            self.assertEqual(inv.action_tfhka_create_batch(), {"ok": True})
        mock_create.assert_called_once()

    # ------------------------------------------------------------------
    # Configuración de la compañía
    # ------------------------------------------------------------------

    @patch(REQUEST_PATCH)
    def test_05_rejects_when_batch_invoicing_disabled(self, mock_request):
        mock_request.side_effect = _mock_api()
        self.company.batch_invoicing_tfhka = False
        inv = self._create_invoice()
        with self.assertRaises(UserError):
            self.batch_service.create_batch(inv)
        self.assertFalse(_calls(mock_request, "asignar_numeraciones"))

    @patch(REQUEST_PATCH)
    def test_06_rejects_when_payment_mode_off_even_if_flag_forced(self, mock_request):
        mock_request.side_effect = _mock_api()
        inv = self._create_invoice()
        # El flag llega en True por una vía que no pasa por write() (SQL).
        self.env.cr.execute(
            "UPDATE res_company SET digitalization_with_payment_tfhka = false, "
            "batch_invoicing_tfhka = true WHERE id = %s",
            (self.company.id,),
        )
        self.company.invalidate_recordset()
        with self.assertRaises(UserError):
            self.batch_service.create_batch(inv)
        self.assertFalse(_calls(mock_request, "asignar_numeraciones"))

    @patch(REQUEST_PATCH)
    def test_07_rejects_when_digital_invoicing_off(self, mock_request):
        mock_request.side_effect = _mock_api()
        inv = self._create_invoice()
        self.env.cr.execute(
            "UPDATE res_company SET invoice_digital_tfhka = false WHERE id = %s",
            (self.company.id,),
        )
        self.company.invalidate_recordset()
        with self.assertRaises(UserError):
            self.batch_service.create_batch(inv)

    def test_08_company_write_turns_batch_off_with_its_requirements(self):
        self.company.digitalization_with_payment_tfhka = False
        self.assertFalse(self.company.batch_invoicing_tfhka)

        self.company.write({"digitalization_with_payment_tfhka": True, "batch_invoicing_tfhka": True})
        self.company.invoice_digital_tfhka = False
        self.assertFalse(self.company.batch_invoicing_tfhka)

    def test_09_settings_onchanges_turn_batch_off(self):
        settings = self.env["res.config.settings"].create({
            "company_id": self.company.id,
            "digitalization_with_payment_tfhka": True,
            "batch_invoicing_tfhka": True,
        })
        settings.digitalization_with_payment_tfhka = False
        settings._onchange_digitalization_with_payment_tfhka()
        self.assertFalse(settings.batch_invoicing_tfhka)

        settings.digitalization_with_payment_tfhka = True
        settings.batch_invoicing_tfhka = True
        settings.invoice_digital_tfhka = False
        settings._onchange_invoice_digital_tfhka()
        self.assertFalse(settings.batch_invoicing_tfhka)

    def test_10_company_onchange_turns_batch_off(self):
        company = self.env["res.company"].new({
            "digitalization_with_payment_tfhka": False,
            "batch_invoicing_tfhka": True,
            "payment_mode_tfhka": "cash",
        })
        company._onchange_digitalization_with_payment_tfhka()
        self.assertFalse(company.batch_invoicing_tfhka)
        self.assertEqual(company.payment_mode_tfhka, "credit")

    @patch(REQUEST_PATCH)
    def test_11_rejects_invoices_from_two_companies(self, mock_request):
        mock_request.side_effect = _mock_api()
        inv = self._create_invoice()
        other_company = self.env["res.company"].create({"name": "Otra compañía lote"})
        other_move = self.env["account.move"].new({"company_id": other_company.id})
        with self.assertRaises(UserError):
            self.batch_service._check_company(inv + other_move)

    # ------------------------------------------------------------------
    # Elegibilidad
    # ------------------------------------------------------------------

    def test_12_rejects_draft_invoice(self):
        inv = self._create_invoice(post=False)
        with self.assertRaises(UserError):
            self.batch_service.create_batch(inv)

    def test_13_rejects_already_digitalized_invoice(self):
        inv = self._create_invoice()
        inv.is_digitalized = True
        with self.assertRaises(UserError):
            self.batch_service.create_batch(inv)

    def test_14_rejects_invoice_already_in_queue(self):
        inv = self._create_invoice()
        inv._tfhka_enqueue_digitalization()
        with self.assertRaises(UserError):
            self.batch_service.create_batch(inv)

    def test_15_rejects_invoice_with_error_state(self):
        inv = self._create_invoice()
        inv.tfhka_digitalization_state = "error"
        with self.assertRaises(UserError):
            self.batch_service.create_batch(inv)

    def test_16_rejects_invoice_already_batched(self):
        inv = self._create_invoice()
        inv.tfhka_batch_ref = "01-NA-1-1"
        with self.assertRaises(UserError):
            self.batch_service.create_batch(inv)

    def test_17_rejects_invoice_in_non_digital_journal(self):
        inv = self._create_invoice()
        self.journal.digital_invoice = False
        with self.assertRaises(UserError):
            self.batch_service.create_batch(inv)

    def test_18_rejects_vendor_bill(self):
        bill = self.env["account.move"].new({
            "move_type": "in_invoice",
            "company_id": self.company.id,
        })
        with self.assertRaises(UserError):
            self.batch_service._check_eligibility(bill)

    @patch(REQUEST_PATCH)
    def test_19_cash_mode_rejects_unpaid_invoice_before_reserving(self, mock_request):
        mock_request.side_effect = _mock_api()
        self.company.payment_mode_tfhka = "cash"
        inv = self._create_invoice()
        with self.assertRaises(ValidationError):
            self.batch_service.create_batch(inv)
        self.assertFalse(_calls(mock_request, "asignar_numeraciones"))
        self.assertEqual(inv.tfhka_digitalization_state, "none")

    @patch(REQUEST_PATCH)
    def test_20_rejects_credit_note_without_reversal_link(self, mock_request):
        mock_request.side_effect = _mock_api()
        refund = self._create_invoice(move_type="out_refund")
        with self.assertRaises(UserError):
            self.batch_service._group_by_type_and_series(refund)

    # ------------------------------------------------------------------
    # Orden y numeración (fix FIFO del ticket 15557)
    # ------------------------------------------------------------------

    @patch(REQUEST_PATCH)
    def test_21_rejects_when_previous_invoice_never_queued(self, mock_request):
        mock_request.side_effect = _mock_api()
        inv_a = self._create_invoice()
        inv_b = self._create_invoice()

        with self.assertRaises(ValidationError) as error:
            self.batch_service.create_batch(inv_b)
        self.assertIn(inv_a.name, str(error.exception))
        self.assertEqual(inv_b.tfhka_digitalization_state, "none")
        self.assertFalse(inv_b.tfhka_batch_ref)
        self.assertFalse(_calls(mock_request, "asignar_numeraciones"))

    @patch(REQUEST_PATCH)
    def test_22_rejects_hole_inside_the_selection(self, mock_request):
        mock_request.side_effect = _mock_api()
        inv_a = self._create_invoice()
        inv_b = self._create_invoice()
        inv_c = self._create_invoice()

        with self.assertRaises(UserError) as error:
            self.batch_service.create_batch(inv_a + inv_c)
        self.assertIn(inv_b.name, str(error.exception))
        self.assertEqual(inv_a.tfhka_digitalization_state, "none")
        self.assertEqual(inv_c.tfhka_digitalization_state, "none")
        self.assertFalse(_calls(mock_request, "asignar_numeraciones"))

    @patch(REQUEST_PATCH)
    def test_23_rejects_numbering_gap_between_selected_invoices(self, mock_request):
        mock_request.side_effect = _mock_api()
        inv_a = self._create_invoice()
        inv_b = self._create_invoice()
        # Hueco local de numeración (p. ej. un número consumido) sin tocar el nombre.
        inv_b.sequence_number = inv_a.sequence_number + 2

        with self.assertRaises(ValidationError):
            self.batch_service.create_batch(inv_a + inv_b)
        self.assertFalse(_calls(mock_request, "asignar_numeraciones"))

    @patch(REQUEST_PATCH)
    def test_24_allows_when_previous_invoice_already_queued(self, mock_request):
        inv_a = self._create_invoice()
        inv_b = self._create_invoice()
        inv_a._tfhka_enqueue_digitalization()
        # inv_a sigue en cola, sin emitir: TFHKA todavía no la cuenta.
        mock_request.side_effect = _mock_api(last_document_number=inv_a.sequence_number - 1)

        self.batch_service.create_batch(inv_b)

        self.assertEqual(inv_b.tfhka_digitalization_state, "queued")
        self.assertEqual(inv_b.tfhka_batch_document_number, inv_b.sequence_number)

    @patch(REQUEST_PATCH)
    def test_25_second_batch_after_pending_reservation(self, mock_request):
        inv_a = self._create_invoice()
        inv_b = self._create_invoice()
        inv_c = self._create_invoice()
        # TFHKA no emitió nada todavía en ninguno de los dos lotes.
        mock_request.side_effect = _mock_api(last_document_number=inv_a.sequence_number - 1)

        self.batch_service.create_batch(inv_a + inv_b)
        self.batch_service.create_batch(inv_c)

        self.assertEqual(inv_c.tfhka_digitalization_state, "queued")
        assign_calls = _calls(mock_request, "asignar_numeraciones")
        self.assertEqual(len(assign_calls), 2)
        second = assign_calls[1].args[2]["detalleAsignacion"][0]
        self.assertEqual(second["numeroDocumentoInicio"], str(inv_c.sequence_number))
        self.assertEqual(second["numeroDocumentoFin"], str(inv_c.sequence_number))

    @patch(REQUEST_PATCH)
    def test_26_rejects_when_tfhka_already_emitted_the_range(self, mock_request):
        inv_a = self._create_invoice()
        inv_b = self._create_invoice()
        # TFHKA ya emitió hasta el número de inv_a: Odoo y TFHKA están
        # desfasados y reservar daría números distintos al nombre en Odoo.
        mock_request.side_effect = _mock_api(last_document_number=inv_a.sequence_number)

        with self.assertRaises(UserError) as error:
            self.batch_service.create_batch(inv_a + inv_b)
        self.assertIn("out of sync", str(error.exception))
        self.assertFalse(_calls(mock_request, "asignar_numeraciones"))
        self.assertFalse(inv_a.tfhka_batch_ref)
        self.assertEqual(inv_a.tfhka_digitalization_state, "none")

    @patch(REQUEST_PATCH)
    def test_27_rejects_when_previous_batch_reserved_the_range(self, mock_request):
        inv_a = self._create_invoice()
        mock_request.side_effect = _mock_api(last_document_number=inv_a.sequence_number - 1)
        # Una reserva anterior (pendiente de emitir) ya cubre este número.
        other = self._create_invoice()
        other.write({
            "tfhka_batch_ref": "01-NA-%s-%s" % (inv_a.sequence_number, other.sequence_number),
            "tfhka_batch_document_number": other.sequence_number,
        })
        with self.assertRaises(UserError):
            self.batch_service._get_batch_range(self.company, "01", "", inv_a)

    @patch(REQUEST_PATCH)
    def test_28_rejects_unreadable_last_document_number(self, mock_request):
        inv = self._create_invoice()

        def side_effect(company, endpoint_key, payload, *args, **kwargs):
            if endpoint_key == "ultimo_documento":
                return {"codigo": "200", "numeroDocumento": None, "mensaje": "raro"}
            return None

        mock_request.side_effect = side_effect
        with self.assertRaises(UserError):
            self.batch_service.create_batch(inv)
        self.assertFalse(_calls(mock_request, "asignar_numeraciones"))

    def test_29_rejects_non_consecutive_sequence_inside_a_group(self):
        inv_a = self._create_invoice()
        inv_b = self._create_invoice()
        inv_b.sequence_number = inv_a.sequence_number + 5
        with self.assertRaises(UserError):
            self.batch_service._get_batch_range(self.company, "01", "", inv_a + inv_b)

    def test_30_last_reserved_batch_number_scoped_by_type_and_series(self):
        inv_a = self._create_invoice()
        inv_a.write({"tfhka_batch_ref": "01-NA-7-7", "tfhka_batch_document_number": 7})
        inv_b = self._create_invoice()
        inv_b.write({"tfhka_batch_ref": "01-A-9-9", "tfhka_batch_document_number": 9})

        self.assertEqual(self.batch_service._last_reserved_batch_number(self.company, "01", ""), 7)
        self.assertEqual(self.batch_service._last_reserved_batch_number(self.company, "01", "A"), 9)
        self.assertEqual(self.batch_service._last_reserved_batch_number(self.company, "02", ""), 0)

    # ------------------------------------------------------------------
    # Varios grupos (tipo/serie) y falla parcial
    # ------------------------------------------------------------------

    @patch(REQUEST_PATCH)
    @patch(GET_SERIES_PATCH)
    def test_31_groups_by_series_and_reserves_in_numbering_order(self, mock_get_series, mock_request):
        inv_a = self._create_invoice()
        inv_b = self._create_invoice()
        mock_get_series.side_effect = lambda invoice: "A" if invoice.id == inv_a.id else "B"

        def side_effect(company, endpoint_key, payload, *args, **kwargs):
            if endpoint_key == "ultimo_documento":
                return 0
            if endpoint_key == "asignar_numeraciones":
                if payload["detalleAsignacion"][0]["serie"] == "B":
                    raise UserError(_("Range exhausted"))
                return {"codigo": "200"}
            return None

        mock_request.side_effect = side_effect

        with self.assertRaises(UserError):
            self.batch_service.create_batch(inv_b + inv_a)

        # Bajo test, _tfhka_commit() no confirma y el framework revierte al
        # propagarse el error; lo verificable es el orden y el contenido de
        # las reservas: el grupo "A" se reservó entero antes de que "B" fallara.
        assign_calls = _calls(mock_request, "asignar_numeraciones")
        self.assertEqual(len(assign_calls), 2)
        first = assign_calls[0].args[2]["detalleAsignacion"][0]
        self.assertEqual(first["serie"], "A")
        self.assertEqual(first["numeroDocumentoInicio"], str(inv_a.sequence_number))
        self.assertEqual(assign_calls[1].args[2]["detalleAsignacion"][0]["serie"], "B")

    # ------------------------------------------------------------------
    # Emisión de una factura del lote (tfhka.document.service)
    # ------------------------------------------------------------------

    @patch(REQUEST_PATCH)
    def test_32_send_document_uses_batch_number_and_es_lote(self, mock_request):
        inv = self._create_invoice()
        mock_request.side_effect = _mock_api(last_document_number=inv.sequence_number - 1)
        self.batch_service.create_batch(inv)
        name_before = inv.name

        self.env["tfhka.document.service"].send_document(inv)

        emision_calls = _calls(mock_request, "emision")
        self.assertEqual(len(emision_calls), 1)
        encabezado = emision_calls[0].args[2]["documentoElectronico"]["encabezado"]
        self.assertEqual(
            encabezado["identificacionDocumento"]["numeroDocumento"], str(inv.sequence_number)
        )
        self.assertEqual(encabezado["banderasAdicionales"], {"esLote": True})
        self.assertTrue(inv.is_digitalized)
        # Modo pago: el nombre de la factura no se toca al digitalizar.
        self.assertEqual(inv.name, name_before)

    @patch(REQUEST_PATCH)
    def test_33_standalone_invoice_payload_has_no_additional_flags(self, mock_request):
        mock_request.side_effect = _mock_api()
        inv = self._create_invoice()

        self.env["tfhka.document.service"].send_document(inv)

        encabezado = _calls(mock_request, "emision")[0].args[2]["documentoElectronico"]["encabezado"]
        self.assertNotIn("banderasAdicionales", encabezado)
        self.assertEqual(self.env["tfhka.document.service"]._prepare_additional_flags(inv), {})

    @patch(REQUEST_PATCH)
    def test_34_batch_number_wins_over_normal_mode_last_plus_one(self, mock_request):
        inv = self._create_invoice()
        inv.write({"tfhka_batch_ref": "01-NA-40-40", "tfhka_batch_document_number": 40})
        # Aunque la compañía estuviera en modo normal con validación de
        # secuencia, el número reservado no se recalcula con "último + 1".
        self.env.cr.execute(
            "UPDATE res_company SET digitalization_with_payment_tfhka = false, "
            "sequence_validation_tfhka = true WHERE id = %s",
            (self.company.id,),
        )
        self.company.invalidate_recordset()
        mock_request.side_effect = _mock_api(last_document_number=100)

        with patch(
            "odoo.addons.l10n_ve_invoice_digital.services.tfhka_document_service."
            "TfhkaDocumentService.generate_document_data"
        ) as mock_generate:
            self.env["tfhka.document.service"].send_document(inv)
        self.assertEqual(mock_generate.call_args.args[1], "40")
        self.assertFalse(_calls(mock_request, "ultimo_documento"))

    @patch(REQUEST_PATCH)
    def test_35_assign_numbering_posts_detail(self, mock_request):
        mock_request.return_value = {"codigo": "200"}
        detail = [{"serie": "", "tipoDocumento": "01", "numeroDocumentoInicio": "1", "numeroDocumentoFin": "2"}]
        self.env["tfhka.api.client"].assign_numbering(self.company, detail)
        mock_request.assert_called_once()
        self.assertEqual(mock_request.call_args.args[1], "asignar_numeraciones")
        self.assertEqual(mock_request.call_args.args[2], {"detalleAsignacion": detail})
