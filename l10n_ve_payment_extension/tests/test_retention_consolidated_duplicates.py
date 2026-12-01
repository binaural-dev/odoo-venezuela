import logging

from odoo import Command, fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import Form, tagged

from .test_withholding_common_VEF import RetentionTestCommon

_logger = logging.getLogger(__name__)

IVA_FORM_VIEW = "l10n_ve_payment_extension.view_retention_iva_form_l10n_ve_payment_extension"


@tagged("post_install", "-at_install", "retention_consolidated_duplicates")
class TestRetentionConsolidatedDuplicates(RetentionTestCommon):
    """Ticket #15531 (caso #94): una factura consolidada en la retención A
    mientras su retención individual B sigue en borrador. `action_post` debe
    rechazar la emisión si la factura ya está en otro comprobante del mismo
    tipo (borrador o emitido), antes de las validaciones por
    concepto/alícuota/actividad."""

    def _post_invoice(self):
        inv = self._create_invoice_islr(
            500, self.partner_pnr_75, "in_invoice", self.purchase_journal,
        )
        self._prepare_invoice_for_retention(inv)
        inv.action_post()
        return inv

    def _line_command(self, inv, type_retention=None, **extra):
        vals = {
            "move_id": inv.id, "payment_concept_id": self.concept_one.id,
            "invoice_type": "in_invoice", "name": "Test",
            "invoice_amount": inv.amount_untaxed, "invoice_total": inv.amount_total,
            "retention_amount": 15.0,
        }
        if type_retention == "iva":
            vals["aliquot"] = 16.0  # an IVA line without aliquot is never created
        vals.update(extra)
        return Command.create(vals)

    def _create_retention(self, type_retention, invoices, partner=None, third_party=False, **line_extra):
        return self.env["account.retention"].create({
            "is_third_party_retention": third_party,
            "type_retention": type_retention, "type": "in_invoice",
            "company_id": self.company.id,
            "partner_id": (partner or self.partner_pnr_75).id,
            "date": fields.Date.today(), "date_accounting": fields.Date.today(),
            "retention_line_ids": [self._line_command(inv, type_retention, **line_extra) for inv in invoices],
        })

    def _create_activity(self, name, aliquot):
        country = self.env["res.country"].search([("code", "=", "TC14548")], limit=1) or \
            self.env["res.country"].create({"name": "Test Country 14548", "code": "TC14548"})
        state = self.env["res.country.state"].search([("code", "=", "TS14548")], limit=1) or \
            self.env["res.country.state"].create(
                {"name": "Test State 14548", "code": "TS14548", "country_id": country.id}
            )
        municipality = self.env["res.country.municipality"].search(
            [("code", "=", "MUN-14548")], limit=1
        ) or self.env["res.country.municipality"].create({
            "name": "Test Municipality 14548", "code": "MUN-14548",
            "country_id": country.id, "state_id": [Command.set([state.id])],
        })
        branch = self.env["economic.branch"].search([("name", "=", "Branch 14548")], limit=1) or \
            self.env["economic.branch"].create({"name": "Branch 14548", "status": "active"})
        return self.env["economic.activity"].create({
            "name": f"Activity {name}", "aliquot": aliquot,
            "municipality_id": municipality.id, "branch_id": branch.id,
            "description": "Test", "minimum_monthly": 0, "minimum_annual": 0,
        })

    def test_check_blocks_for_every_type_and_state(self):
        for type_retention in ("iva", "islr", "municipal"):
            for other_state in ("draft", "emitted"):
                with self.subTest(type_retention=type_retention, other_state=other_state):
                    inv = self._post_invoice()
                    other = self._create_retention(type_retention, inv)
                    if other_state == "emitted":
                        other.state = "emitted"
                    current = self._create_retention(type_retention, inv)

                    with self.assertRaises(UserError) as e:
                        current._check_duplicate_invoices_all_states()
                    self.assertIn(other.display_name, str(e.exception))
                    self.assertIn(inv.display_name, str(e.exception))

    def test_check_blocks_only_with_same_differentiator(self):
        """Misma factura, tipo y partner: solo bloquea si coincide el
        diferenciador (IVA alicuota, ISLR concepto, municipal actividad)."""
        concept_other = self.env["payment.concept"].create({"name": "Otro concepto 15531", "status": True})
        activity_1 = self._create_activity("A15531", 5.0)
        activity_2 = self._create_activity("B15531", 3.0)
        cases = {
            "iva": ({"aliquot": 16.0}, {"aliquot": 8.0}),
            "islr": ({"payment_concept_id": self.concept_one.id}, {"payment_concept_id": concept_other.id}),
            "municipal": (
                {"economic_activity_id": activity_1.id},
                {"economic_activity_id": activity_2.id},
            ),
        }
        for type_retention, (same, different) in cases.items():
            for other_state in ("draft", "emitted"):
                with self.subTest(type_retention=type_retention, other_state=other_state):
                    inv = self._post_invoice()
                    other = self._create_retention(type_retention, inv, **same)
                    other.state = other_state

                    different_ret = self._create_retention(type_retention, inv, **different)
                    different_ret._check_duplicate_invoices_all_states()

                    same_ret = self._create_retention(type_retention, inv, **same)
                    with self.assertRaises(UserError) as e:
                        same_ret._check_duplicate_invoices_all_states()
                    self.assertIn(other.display_name, str(e.exception))

    def test_check_blank_differentiator_is_not_a_wildcard(self):
        """Un diferenciador vacío (sin concepto o actividad) es
        un valor más: no bloquea contra otro distinto, en ningún sentido,
        pero sí contra otro igualmente vacío."""
        activity = self._create_activity("C15531", 5.0)
        cases = {
            "islr": ({"payment_concept_id": False}, {"payment_concept_id": self.concept_one.id}),
            "municipal": ({"economic_activity_id": False}, {"economic_activity_id": activity.id}),
        }
        for type_retention, (blank, valued) in cases.items():
            for first, second in ((blank, valued), (valued, blank)):
                with self.subTest(type_retention=type_retention, first=first):
                    inv = self._post_invoice()
                    self._create_retention(type_retention, inv, **first)
                    self._create_retention(type_retention, inv, **second)._check_duplicate_invoices_all_states()

            with self.subTest(type_retention=type_retention, both_blank=True):
                inv = self._post_invoice()
                other = self._create_retention(type_retention, inv, **blank)
                with self.assertRaises(UserError) as e:
                    self._create_retention(type_retention, inv, **blank)._check_duplicate_invoices_all_states()
                self.assertIn(other.display_name, str(e.exception))

    def _post_iva_invoice(self):
        inv = self._create_invoice_reten_iva(
            500, self.partner_pnr_75, "in_invoice", self.purchase_journal,
        )
        self._prepare_invoice_for_retention(inv)
        inv.action_post()
        return inv

    def _new_iva_retention_form(self):
        return Form(
            self.env["account.retention"].with_context(
                default_type="in_invoice", default_type_retention="iva",
            ),
            view=IVA_FORM_VIEW,
        )

    def test_iva_line_added_from_form_gets_the_invoice_aliquot(self):
        """"Agregar una línea" con una factura con IVA: la línea nace con la
        alícuota real de la factura, nunca en 0."""
        inv = self._post_iva_invoice()
        other = self._post_iva_invoice()
        retention = self._create_retention("iva", other)
        with Form(retention, view=IVA_FORM_VIEW) as retention_form:
            with retention_form.retention_line_ids.new() as line:
                line.move_id = inv
        retention = retention_form.save()
        added = retention.retention_line_ids.filtered(lambda l: l.move_id == inv)
        self.assertEqual(len(added), 1)
        self.assertEqual(added.aliquot, 16.0)

    def test_iva_line_without_aliquot_is_not_created(self):
        """No existe retención de IVA con alícuota 0: desde el formulario, una
        factura sin IVA no genera línea."""
        inv_ok = self._post_iva_invoice()
        inv_no_tax = self._post_invoice()  # factura ISLR: sin impuesto IVA
        retention = self._create_retention("iva", inv_ok)
        with Form(retention, view=IVA_FORM_VIEW) as retention_form:
            with retention_form.retention_line_ids.new() as line:
                line.move_id = inv_no_tax
        retention = retention_form.save()
        self.assertEqual(retention.retention_line_ids.move_id, inv_ok)

    def test_iva_line_manual_zero_aliquot_is_reverted(self):
        """Si el usuario escribe alícuota 0 en la línea, vuelve a la alícuota
        de la factura en vez de guardarse en 0."""
        inv = self._post_iva_invoice()
        other = self._post_iva_invoice()
        retention = self._create_retention("iva", other)
        with Form(retention, view=IVA_FORM_VIEW) as retention_form:
            with retention_form.retention_line_ids.new() as line:
                line.move_id = inv
                line.aliquot = 0.0
        retention = retention_form.save()
        added = retention.retention_line_ids.filtered(lambda l: l.move_id == inv)
        self.assertEqual(added.aliquot, 16.0)

    def test_iva_consolidating_with_add_a_line_keeps_blocking_duplicates(self):
        """Flujo del ticket #16055, todo desde el formulario: la factura B se
        trae a la consolidada A con "Agregar una línea" (incluso si el usuario
        deja la alícuota en 0) mientras su individual sigue en borrador."""
        inv_a = self._post_iva_invoice()
        inv_b = self._post_iva_invoice()
        ret_a = self._create_retention("iva", inv_a)
        ret_b = self._create_retention("iva", inv_b)

        with Form(ret_a, view=IVA_FORM_VIEW) as form_a:
            with form_a.retention_line_ids.new() as line:
                line.move_id = inv_b
                line.aliquot = 0.0
        ret_a = form_a.save()
        self.assertEqual(ret_a.retention_line_ids.move_id, inv_a | inv_b)
        self.assertTrue(all(ret_a.retention_line_ids.mapped("aliquot")))

        with self.assertRaises(UserError) as e:
            ret_a.action_post()
        self.assertIn(ret_b.display_name, str(e.exception))

    def test_available_invoices_offered_when_reopening_from_the_invoice(self):
        """Flujo del cliente: la retención de A (creada al confirmar su factura)
        se abre de nuevo y "Agregar una línea" ofrece la factura B, que aún no
        tiene retención; al guardar, la línea nace con la alícuota real."""
        inv_a = self._post_iva_invoice()
        inv_b = self._post_iva_invoice()
        ret_a = self._create_retention("iva", inv_a)
        self.assertIn(inv_b, ret_a.available_invoice_ids)
        self.assertIn(inv_a, ret_a.available_invoice_ids)

        with Form(ret_a, view=IVA_FORM_VIEW) as form_a:
            with form_a.retention_line_ids.new() as line:
                line.move_id = inv_b
        ret_a = form_a.save()
        self.assertEqual(ret_a.retention_line_ids.move_id, inv_a | inv_b)
        self.assertEqual(set(ret_a.retention_line_ids.mapped("aliquot")), {16.0})

    def test_available_invoices_exclude_invoice_with_its_own_retention(self):
        """B con su retención individual en borrador no se ofrece en A (A ya
        existía o B ya está retenida); al eliminar esa retención vuelve a verse
        sin tocar nada más, porque el campo se recalcula al abrir."""
        inv_a = self._post_iva_invoice()
        inv_b = self._post_iva_invoice()
        ret_a = self._create_retention("iva", inv_a)
        ret_b = self._create_retention("iva", inv_b)

        with Form(ret_a, view=IVA_FORM_VIEW):
            pass
        self.assertNotIn(inv_b, ret_a.available_invoice_ids)
        self.assertIn(inv_a, ret_a.available_invoice_ids)  # no se quita a sí misma
        # simétrico: A tampoco se ofrece en la retención de B
        self.assertNotIn(inv_a, ret_b.available_invoice_ids)

        ret_b.unlink()
        ret_a.invalidate_recordset()
        self.assertIn(inv_b, ret_a.available_invoice_ids)

    # --- Flujo real del cliente (facturas de venta, como en el ticket) -------

    def _post_sale_iva_invoice(self, generate_retention=True):
        """Factura de venta con IVA confirmada: con "¿Genera retención de IVA?"
        Odoo crea sola su retención en borrador (`action_post` ->
        `_create_retention`)."""
        inv = self._create_invoice_reten_iva(
            1000.0, self.partner_pnr_75, "out_invoice", self.sale_journal,
        )
        self._prepare_invoice_for_retention(inv)
        inv.generate_iva_retention = generate_retention
        inv.with_context(move_action_post_alert=True).action_post()
        self.assertEqual(inv.state, "posted")
        return inv

    def _retention_opened_from_invoice(self, invoice):
        """Abre la retención desde el botón de la factura, como el usuario."""
        action = invoice.with_context(retention_type="iva").action_view_retention()
        self.assertEqual(action["res_model"], "account.retention")
        return self.env["account.retention"].browse(action["res_id"])

    def _new_customer_iva_retention_form(self):
        return Form(
            self.env["account.retention"].with_context(
                default_type="out_invoice", default_type_retention="iva",
            ),
            view=IVA_FORM_VIEW,
        )

    def test_invoice_confirmation_creates_the_retention_and_the_selector_follows(self):
        """Dos facturas de venta que generan retención: cada una queda con su
        retención en borrador (alícuota 16) y, al abrirla desde la factura, el
        selector ofrece la propia factura y no la otra, que ya está retenida."""
        inv_a = self._post_sale_iva_invoice()
        inv_b = self._post_sale_iva_invoice()
        ret_a = self._retention_opened_from_invoice(inv_a)
        ret_b = self._retention_opened_from_invoice(inv_b)
        self.assertNotEqual(ret_a, ret_b)
        for ret, inv in ((ret_a, inv_a), (ret_b, inv_b)):
            self.assertEqual(ret.state, "draft")
            self.assertEqual(ret.retention_line_ids.move_id, inv)
            self.assertEqual(ret.retention_line_ids.mapped("aliquot"), [16.0])

        with Form(ret_a, view=IVA_FORM_VIEW):
            pass
        # reabrir la retención guardada recalcula la lista
        self.assertEqual(ret_a.available_invoice_ids & (inv_a | inv_b), inv_a)
        self.assertEqual(ret_b.available_invoice_ids & (inv_a | inv_b), inv_b)

    def test_ticket_flow_from_the_invoice_offers_the_invoice_without_retention(self):
        """Ticket #16055 desde la pantalla: A tiene su retención y C no tiene
        ninguna; abriendo la de A desde su factura, "Agregar una línea" ofrece
        C (y no B, que ya tiene la suya). Al agregar C, la línea nace con la
        alícuota real y C deja de ofrecerse en otras retenciones."""
        inv_a = self._post_sale_iva_invoice()
        inv_b = self._post_sale_iva_invoice()
        inv_c = self._post_sale_iva_invoice(generate_retention=False)
        self.assertFalse(inv_c.retention_iva_line_ids)
        ret_a = self._retention_opened_from_invoice(inv_a)
        ret_b = self._retention_opened_from_invoice(inv_b)

        offered = ret_a.available_invoice_ids
        self.assertIn(inv_c, offered)
        self.assertNotIn(inv_b, offered)

        with Form(ret_a, view=IVA_FORM_VIEW) as form_a:
            with form_a.retention_line_ids.new() as line:
                line.move_id = inv_c
        ret_a = form_a.save()
        self.assertEqual(ret_a.retention_line_ids.move_id, inv_a | inv_c)
        self.assertEqual(set(ret_a.retention_line_ids.mapped("aliquot")), {16.0})

        # C ya está retenida en A: no se ofrece en la retención de B, y A
        # sigue ofreciendo sus dos facturas
        ret_b.invalidate_recordset()
        self.assertNotIn(inv_c, ret_b.available_invoice_ids)
        self.assertEqual(ret_a.available_invoice_ids & (inv_a | inv_b | inv_c), inv_a | inv_c)

    def test_new_retention_form_loads_and_offers_only_eligible_invoices(self):
        """Retención nueva por Form: al elegir el cliente se cargan, y se
        ofrecen, exactamente las facturas sin retención; la que ya tiene una
        en borrador no aparece ni en las líneas ni en el selector."""
        inv_taken = self._post_sale_iva_invoice()  # ya tiene su retención
        inv_free_1 = self._post_sale_iva_invoice(generate_retention=False)
        inv_free_2 = self._post_sale_iva_invoice(generate_retention=False)
        mine = inv_taken | inv_free_1 | inv_free_2

        with self._new_customer_iva_retention_form() as form:
            form.partner_id = self.partner_pnr_75
            form.number = "12345678901234"
            form.date_accounting = fields.Date.today()
        retention = form.save()

        self.assertEqual(retention.retention_line_ids.move_id & mine, inv_free_1 | inv_free_2)
        self.assertEqual(retention.available_invoice_ids & mine, inv_free_1 | inv_free_2)
        self.assertEqual(set(retention.retention_line_ids.mapped("aliquot")), {16.0})
        # lo ofrecido es exactamente lo que la regla actual considera elegible
        self.assertEqual(
            retention.available_invoice_ids,
            retention._get_iva_available_invoices(),
        )

    def test_available_invoices_for_third_party_are_its_own_lines(self):
        inv = self._post_iva_invoice()
        other = self._post_iva_invoice()
        retention = self._create_retention("iva", inv, third_party=True)
        self.assertEqual(retention.available_invoice_ids, inv)
        self.assertNotIn(other, retention.available_invoice_ids)

    def test_available_invoices_not_offered_by_islr_nor_once_emitted(self):
        """Solo una retención de IVA en borrador ofrece facturas: ISLR (que usa
        `allowed_lines_move_ids`) y la retención emitida no, aunque haya
        facturas elegibles que el IVA sí ofrecería."""
        inv = self._post_iva_invoice()
        iva = self._create_retention("iva", self._post_iva_invoice())
        self.assertIn(inv, iva.available_invoice_ids)  # hay elegibles: no es vacío por defecto

        islr = self._create_retention("islr", self._post_invoice())
        self.assertFalse(islr.available_invoice_ids)

        iva.state = "emitted"
        iva.invalidate_recordset()
        self.assertFalse(iva.available_invoice_ids)

    def test_iva_post_rejects_zero_aliquot_line(self):
        """No existe retención de IVA con alícuota 0: aprobar una que la trae
        (por la vía que sea) da error claro, no se ignora la línea."""
        inv = self._post_iva_invoice()
        retention = self._create_retention("iva", inv, aliquot=0.0)
        with self.assertRaises(UserError) as e:
            retention.action_post()
        self.assertIn("0%", str(e.exception))
        self.assertIn(inv.display_name, str(e.exception))
        self.assertEqual(retention.state, "draft")

    def test_iva_post_zero_aliquot_in_automated_action_posts_note(self):
        inv = self._post_iva_invoice()
        retention = self._create_retention("iva", inv, aliquot=0.0)
        messages_before = len(retention.message_ids)
        self.assertFalse(retention.with_context(automated_action=True).action_post())
        self.assertEqual(retention.state, "draft")
        self.assertGreater(len(retention.message_ids), messages_before)

    def test_zero_aliquot_check_applies_only_to_iva(self):
        """ISLR/municipal no tienen alícuota de IVA: el chequeo no las toca."""
        inv = self._post_invoice()
        retention = self._create_retention("islr", inv)
        retention._check_iva_lines_have_aliquot()  # no levanta

    def test_check_ignores_cancelled_other_type_and_same_retention(self):
        inv = self._post_invoice()
        cancelled = self._create_retention("islr", inv)
        cancelled.action_cancel()
        self._create_retention("iva", inv)  # otro type_retention: no cuenta
        current = self._create_retention("islr", inv)

        current._check_duplicate_invoices_all_states()
        self.assertEqual(current.state, "draft")

    def test_check_ignores_retentions_of_other_partner(self):
        """Facturación a terceros (ta #65929): varios comprobantes de
        distintos terceros sobre la misma factura no se bloquean entre sí,
        para IVA, ISLR y municipal, en borrador o emitidos; el mismo partner
        sigue bloqueado."""
        other_partner = self.partner_pnr_75.copy({"name": "Third party 2", "prefix_vat": "J", "vat": "456"})
        for type_retention in ("iva", "islr", "municipal"):
            for other_state in ("draft", "emitted"):
                with self.subTest(type_retention=type_retention, other_state=other_state):
                    inv = self._post_invoice()
                    other = self._create_retention(
                        type_retention, inv, partner=other_partner, third_party=True,
                    )
                    other.state = other_state
                    current = self._create_retention(type_retention, inv)
                    current._check_duplicate_invoices_all_states()

                    same_partner = self._create_retention(
                        type_retention, inv, partner=other_partner, third_party=True,
                    )
                    with self.assertRaises(UserError):
                        same_partner._check_duplicate_invoices_all_states()

    def test_consolidated_invoice_cannot_be_retained_twice(self):
        inv_a = self._post_invoice()
        inv_b = self._post_invoice()
        ret_a = self._create_retention("islr", inv_a)
        ret_b = self._create_retention("islr", inv_b)

        # Consolidar la factura B dentro de la retención A.
        ret_a.write({"retention_line_ids": [self._line_command(inv_b)]})
        with self.assertRaises(UserError) as e:
            ret_a.action_post()  # B sigue en borrador con la misma factura
        self.assertIn(ret_b.display_name, str(e.exception))

        ret_b.action_cancel()
        ret_a.action_post()
        self.assertEqual(ret_a.state, "emitted")
        with self.assertRaises(UserError) as e:
            ret_b.action_post()
        self.assertIn(ret_a.display_name, str(e.exception))
        _logger.info("========= test_consolidated_invoice_cannot_be_retained_twice passed =========")

    def _post_customer_iva_invoice(self):
        inv = self._create_invoice_reten_iva(
            amount=200, partner=self.partner_pnr_75,
            out_invoice="out_invoice", journal=self.sale_journal,
        )
        self._prepare_invoice_for_retention(inv)
        inv.generate_iva_retention = True
        # l10n_ve_accountant devuelve un wizard de confirmacion en facturas de
        # cliente salvo que el contexto traiga move_action_post_alert.
        inv.with_context(move_action_post_alert=True).action_post()
        self.assertEqual(inv.state, "posted")
        return inv

    def _consolidate_b_into_a(self):
        """Caso #94: retenciones IVA de cliente autogeneradas al publicar las
        facturas A y B; la factura B se consolida en la retencion A."""
        inv_a = self._post_customer_iva_invoice()
        inv_b = self._post_customer_iva_invoice()
        ret_a = inv_a.retention_iva_line_ids.retention_id
        ret_b = inv_b.retention_iva_line_ids.retention_id
        self.assertEqual(ret_a.state, "draft")
        self.assertEqual(ret_b.state, "draft")
        line_b_vals = ret_b.retention_line_ids[0].copy_data()[0]
        line_b_vals.pop("retention_id", None)
        ret_a.write({
            "number": "01234567891234",
            "retention_line_ids": [Command.create(line_b_vals)],
        })
        ret_b.number = "01234567891235"
        # Las lineas autogeneradas de cliente nacen con monto 0 (lo carga el usuario).
        (ret_a.retention_line_ids | ret_b.retention_line_ids).retention_amount = 24.0
        return ret_a, ret_b, inv_b

    def test_case_94_customer_iva_autogenerated_retentions(self):
        ret_a, ret_b, inv_b = self._consolidate_b_into_a()

        with self.assertRaises(UserError) as e:
            ret_a.action_post()  # B sigue en borrador con la misma factura
        self.assertIn(ret_b.display_name, str(e.exception))
        self.assertIn(inv_b.display_name, str(e.exception))

        ret_b.action_cancel()
        ret_a.action_post()
        self.assertEqual(ret_a.state, "emitted")
        with self.assertRaises(UserError) as e:
            ret_b.action_post()
        self.assertIn(ret_a.display_name, str(e.exception))

    def test_duplicate_check_in_automated_action_posts_note_and_returns_false(self):
        """En acciones automatizadas/cron el resto de las validaciones de
        action_post deja nota en el chatter y devuelve False; esta tambien."""
        ret_a, ret_b, _inv_b = self._consolidate_b_into_a()
        for ctx in ({"automated_action": True}, {"cron_id": 1}):
            with self.subTest(ctx=ctx):
                messages_before = len(ret_a.message_ids)
                self.assertFalse(ret_a.with_context(**ctx).action_post())
                self.assertEqual(ret_a.state, "draft")
                self.assertGreater(len(ret_a.message_ids), messages_before)
                self.assertIn(ret_b.display_name, ret_a.message_ids[0].body)
