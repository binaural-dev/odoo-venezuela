"""Tarea 89433 (H-08): el diario sabe qué imprenta digital lo procesa.

TFHKA y otras imprentas (p. ej. Unidigital, ``binaural_unidigital``) comparten
``account.journal.digital_invoice``. ``binaural_unidigital`` NO está instalado
en estas pruebas, así que "el diario de otra imprenta" se simula con un diario
``digital_invoice=True`` cuyo proveedor, escrito por SQL (se salta la
restricción y la validación de la selección), es un valor que no es ``tfhka``:
es el mismo estado que verá TFHKA cuando el otro módulo agregue su opción.
"""

import importlib.util
import os
from unittest.mock import patch

from lxml import etree

from odoo import Command, fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged

from .common import seed_daily_rates

REQUEST_PATCH = "odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.TfhkaApiClient._request"
OTHER_PROVIDER = "other_printer"


@tagged("post_install", "-at_install", "l10n_ve_invoice_digital", "journal_provider")
class TestJournalProvider(TransactionCase):
    def setUp(self):
        super().setUp()
        self.env.user.tz = "America/Caracas"
        self.company = self.env.ref("base.main_company")
        self.currency_usd = self.env.ref("base.USD")
        self.currency_vef = self.env.ref("base.VEF")
        self.company.write({
            "currency_id": self.currency_usd.id,
            "foreign_currency_id": self.currency_vef.id,
            "invoice_digital_tfhka": True,
            "url_tfhka": "https://api.tfhka.com",
            "token_auth_tfhka": "token_fake",
            "country_id": self.env.ref("base.ve").id,
        })
        seed_daily_rates(self.env, self.company)
        self.tfhka_journal = self._create_journal("Diario TFHKA", "JTF")
        self.other_journal = self._create_journal("Diario otra imprenta", "JOT")
        self._set_provider_sql(self.other_journal, OTHER_PROVIDER)
        self.partner = self.env["res.partner"].create({
            "name": "Cliente Test",
            "vat": "J12345678",
            "prefix_vat": "J",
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

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _create_journal(self, name, code, **extra):
        seq = self.env["ir.sequence"].create({"name": "Sec %s" % code, "prefix": "%s/" % code, "padding": 4})
        vals = {
            "name": name,
            "code": code,
            "type": "sale",
            "company_id": self.company.id,
            "digital_invoice": True,
            "digital_invoice_provider": "tfhka",
            "sequence_id": seq.id,
        }
        vals.update(extra)
        return self.env["account.journal"].create(vals)

    def _set_provider_sql(self, journal, value):
        self.env.cr.execute(
            "UPDATE account_journal SET digital_invoice_provider = %s WHERE id = %s",
            (value, journal.id),
        )
        journal.invalidate_recordset(["digital_invoice_provider"])

    def _create_invoice(self, journal, post=False):
        prod = self.env["product.product"].create({
            "name": "Prod",
            "type": "service",
            "list_price": 100,
            "taxes_id": [Command.set([self.tax_iva16.id])],
        })
        inv = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": journal.id,
            "invoice_date": fields.Date.today(),
            "currency_id": self.currency_usd.id,
            "foreign_currency_id": self.currency_vef.id,
            "foreign_rate": 38,
            "foreign_inverse_rate": 38,
            "manually_set_rate": True,
            "invoice_line_ids": [(0, 0, {
                "product_id": prod.id,
                "quantity": 1,
                "price_unit": 100,
                "account_id": self.acc_income.id,
                "tax_ids": [Command.set([self.tax_iva16.id])],
            })],
        })
        if post:
            inv.with_context(move_action_post_alert=True).action_post()
        return inv

    def _confirm_wizard(self, inv, wizard_env=None):
        env = wizard_env or self.env
        wizard = env["move.action.post.alert.wizard"].create({"move_id": inv.id})
        return wizard.action_confirm()

    # ------------------------------------------------------------------
    # Campo y valor por defecto
    # ------------------------------------------------------------------

    def test_provider_default_is_the_only_option(self):
        field = self.env["account.journal"]._fields["digital_invoice_provider"]
        if len(field.get_values(self.env)) > 1:
            self.skipTest("hay más de una imprenta instalada: no hay opción única por defecto")
        self.assertEqual(field.get_values(self.env), ["tfhka"])
        self.assertEqual(self.env["account.journal"]._default_digital_invoice_provider(), "tfhka")
        self.assertEqual(self.tfhka_journal.digital_invoice_provider, "tfhka")

    def test_provider_default_false_with_several_options(self):
        with patch(
            "odoo.fields.Selection.get_values",
            return_value=["tfhka", OTHER_PROVIDER],
        ):
            self.assertFalse(self.env["account.journal"]._default_digital_invoice_provider())

    def test_is_tfhka_journal(self):
        self.assertTrue(self.tfhka_journal._is_tfhka_journal())
        self.assertFalse(self.other_journal._is_tfhka_journal())
        plain = self._create_journal("Plano", "JPL", digital_invoice=False)
        self.assertFalse(plain._is_tfhka_journal())

    def test_digital_warning_only_for_tfhka_journals(self):
        """Tarea 90435: TFHKA responde por sus diarios y solo si la compañía la
        tiene activa; un diario de otra imprenta o sin imprenta no avisa."""
        self.company.general_aliquot_sale = False
        plain = self._create_journal("Plano", "JPL", digital_invoice=False)
        self.assertIn("General Aliquot", self.tfhka_journal.digital_invoice_warning)
        self.assertFalse(self.other_journal.digital_invoice_warning)
        self.assertFalse(plain.digital_invoice_warning)

        self.company.invoice_digital_tfhka = False
        self.assertFalse(self.tfhka_journal.digital_invoice_warning)

    def test_digital_warning_for_payment_methods_without_account(self):
        """HT-06: el cobro de un método sin cuenta no llega a TFHKA."""
        cash = self._create_journal("Efectivo TFHKA", "EFT", type="cash")
        cash.inbound_payment_method_line_ids.payment_account_id = False
        self.assertIn("no payment account", cash.digital_invoice_warning)

        cash.write({"digital_invoice": False, "digital_invoice_provider": False})
        self.assertFalse(cash.digital_invoice_warning)

    def test_list_shows_the_tfhka_state_only_for_tfhka_journals(self):
        """Tarea 90435: la celda queda vacía en los diarios que no son de
        TFHKA, y hay un filtro para las ya digitalizadas."""
        arch = etree.fromstring(
            self.env["account.move"].get_view(
                self.env.ref("account.view_out_invoice_tree").id, "list"
            )["arch"]
        )
        state = arch.xpath("//field[@name='tfhka_digitalization_state']")[0]
        self.assertEqual(state.get("invisible"), "not journal_is_tfhka")
        self.assertTrue(arch.xpath("//field[@name='journal_is_tfhka']"))

        search = etree.fromstring(
            self.env["account.move"].get_view(
                self.env.ref("account.view_account_invoice_filter").id, "search"
            )["arch"]
        )
        self.assertEqual(
            search.xpath("//filter[@name='tfhka_digitized']")[0].get("domain"),
            "[('is_digitalized', '=', True)]",
        )

    def test_constraint_digital_without_provider(self):
        with self.assertRaises(ValidationError):
            self.tfhka_journal.digital_invoice_provider = False

    def test_constraint_not_enforced_when_not_digital(self):
        plain = self._create_journal("Plano", "JPL", digital_invoice=False)
        plain.digital_invoice_provider = False
        self.assertFalse(plain.digital_invoice_provider)

    def test_constraint_not_enforced_on_general_journals(self):
        general = self.env["account.journal"].create({
            "name": "General", "code": "GNL", "type": "general",
            "company_id": self.company.id, "digital_invoice": True,
            "digital_invoice_provider": False,
        })
        self.assertTrue(general.digital_invoice)

    # ------------------------------------------------------------------
    # Posteo / cola
    # ------------------------------------------------------------------

    def test_journal_of_a_company_that_left_tfhka_can_be_opened(self):
        """La migración deja sin imprenta el diario de una compañía con TFHKA
        apagado; si ya tenía facturas digitalizadas, abrirlo daba error."""
        self._create_invoice(self.tfhka_journal, post=True).is_digitalized = True
        self.company.invoice_digital_tfhka = False
        self.env.flush_all()
        self._set_provider_sql(self.tfhka_journal, None)
        self.tfhka_journal.invalidate_recordset()
        self.assertTrue(self.tfhka_journal.digital_invoice_lock)
        self.assertTrue(self.tfhka_journal.digital_invoice)

    def test_post_tfhka_journal_queues_invoice(self):
        inv = self._create_invoice(self.tfhka_journal)
        self._confirm_wizard(inv)
        self.assertEqual(inv.state, "posted")
        self.assertEqual(inv.tfhka_digitalization_state, "queued")

    def test_post_other_printer_journal_is_not_queued(self):
        """Reproducción H-08: con ambas banderas de compañía activas, la factura
        de un diario de otra imprenta no debe entrar a la cola de TFHKA."""
        inv = self._create_invoice(self.other_journal)
        self._confirm_wizard(inv)
        self.assertEqual(inv.state, "posted")
        self.assertNotIn(inv.tfhka_digitalization_state, ("queued", "processing"))
        self.assertEqual(inv.tfhka_digitalization_state, "not_applicable")
        self.assertFalse(inv.tfhka_queued_at)

    def test_other_printer_journal_does_not_raise_in_strict_mixed_invoicing(self):
        """Facturación mixta estricta: el error es para diarios NO digitales; un
        diario digital de otra imprenta es legítimo y no debe bloquear el posteo
        (el otro módulo es quien lo digitaliza)."""
        self.company.mix_invoicing_tfhka = False
        inv = self._create_invoice(self.other_journal)
        inv._tfhka_validate_mixed_invoicing()
        plain = self._create_journal("Plano", "JPL", digital_invoice=False)
        inv_plain = self._create_invoice(plain)
        with self.assertRaises(ValidationError):
            inv_plain._tfhka_validate_mixed_invoicing()

    def test_other_printer_invoice_not_eligible_for_tfhka(self):
        inv = self._create_invoice(self.other_journal)
        self.assertFalse(inv._is_eligible_for_tfhka())
        self.assertFalse(inv._tfhka_is_eligible_for_digitalization())
        self.assertTrue(self._create_invoice(self.tfhka_journal)._is_eligible_for_tfhka())

    def test_invoice_date_validation_ignores_other_printer_invoices(self):
        """La validación de fecha no debe aplicarse a una factura de otra
        imprenta ni mirar sus digitalizadas."""
        last = self._create_invoice(self.other_journal, post=True)
        last.is_digitalized = True
        last.invoice_date_display = fields.Date.today()
        inv = self._create_invoice(self.other_journal)
        inv.invoice_date_display = fields.Date.subtract(fields.Date.today(), days=5)
        inv._tfhka_validate_invoice_date()  # no lanza

    def test_wizard_uses_invoice_company_not_active_company(self):
        company_b = self.env["res.company"].create({
            "name": "Compañía B sin TFHKA",
            "invoice_digital_tfhka": False,
            "country_id": self.env.ref("base.ve").id,
        })
        self.env.user.company_ids = [Command.link(company_b.id)]
        # Compañía activa B (sin TFHKA), factura de la compañía A (con TFHKA).
        inv = self._create_invoice(self.tfhka_journal)
        env_b = self.env["move.action.post.alert.wizard"].with_company(company_b).env
        self.assertFalse(env_b.company.invoice_digital_tfhka)
        self._confirm_wizard(inv, wizard_env=env_b)
        self.assertEqual(inv.tfhka_digitalization_state, "queued")

    def test_wizard_invoice_of_company_without_tfhka_not_queued(self):
        """Compañía activa A (con TFHKA), factura de la compañía B (sin TFHKA)."""
        company_b = self.env["res.company"].create({
            "name": "Compañía B sin TFHKA",
            "invoice_digital_tfhka": False,
            "country_id": self.env.ref("base.ve").id,
        })
        self.env.user.company_ids = [Command.link(company_b.id)]
        acc_b = self.env["account.account"].create({
            "name": "Ingresos B", "code": "4002", "account_type": "income",
            "company_ids": [Command.link(company_b.id)],
        })
        group_b = self.env["account.tax.group"].create({
            "name": "IVA 16% B", "country_id": self.env.ref("base.ve").id,
        })
        tax_b = self.env["account.tax"].create({
            "name": "IVA 16% B", "amount": 16, "amount_type": "percent",
            "type_tax_use": "sale", "tax_group_id": group_b.id,
            "company_id": company_b.id,
            "country_id": self.env.ref("base.ve").id,
        })
        seq = self.env["ir.sequence"].create({"name": "Sec B", "prefix": "JB/", "padding": 4})
        journal_b = self.env["account.journal"].create({
            "name": "Diario B", "code": "JBB", "type": "sale",
            "company_id": company_b.id, "digital_invoice": True,
            "digital_invoice_provider": "tfhka",
            "sequence_id": seq.id,
        })
        self.assertEqual(journal_b.digital_invoice_provider, "tfhka")
        partner_b = self.env["res.partner"].create({"name": "Cliente B", "company_id": False})
        acc_recv_b = self.env["account.account"].create({
            "name": "CxC B", "code": "1101", "account_type": "asset_receivable",
            "reconcile": True, "company_ids": [Command.link(company_b.id)],
        })
        partner_b.with_company(company_b).property_account_receivable_id = acc_recv_b
        prod = self.env["product.product"].create({
            "name": "Prod B", "type": "service", "list_price": 100,
        })
        inv = self.env["account.move"].with_company(company_b).create({
            "move_type": "out_invoice",
            "partner_id": partner_b.id,
            "journal_id": journal_b.id,
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [(0, 0, {
                "product_id": prod.id, "quantity": 1, "price_unit": 100,
                "account_id": acc_b.id, "tax_ids": [Command.set([tax_b.id])],
            })],
        })
        self.assertEqual(inv.company_id, company_b)
        self.assertTrue(self.env.company.invoice_digital_tfhka)
        self._confirm_wizard(inv)
        self.assertNotIn(inv.tfhka_digitalization_state, ("queued", "processing"))
        self.assertFalse(inv.tfhka_queued_at)

    # ------------------------------------------------------------------
    # Facturas de otra imprenta que ya estaban en la cola
    # ------------------------------------------------------------------

    def _queue(self, inv, state="queued"):
        inv.write({
            "tfhka_digitalization_state": state,
            "tfhka_queued_at": fields.Datetime.now(),
        })

    def test_cron_releases_queued_invoice_of_other_printer(self):
        inv = self._create_invoice(self.other_journal, post=True)
        after = self._create_invoice(self.other_journal, post=True)
        self._queue(inv)
        self._queue(after)
        with patch(REQUEST_PATCH) as request:
            self.env["account.move"]._tfhka_cron_process_queue_multi(["account.move"])
        request.assert_not_called()
        # Las dos salen en la misma corrida: la primera no detiene el diario.
        self.assertEqual(inv.tfhka_digitalization_state, "not_applicable")
        self.assertEqual(after.tfhka_digitalization_state, "not_applicable")
        self.assertIn("TFHKA", inv.message_ids[0].body)

    def test_cron_still_sends_tfhka_invoice(self):
        inv = self._create_invoice(self.tfhka_journal, post=True)
        self._queue(inv)
        with patch.object(
            self.env.registry["account.move"], "generate_document_digital", autospec=True
        ) as generate:
            self.env["account.move"]._tfhka_cron_process_queue_multi(["account.move"])
        generate.assert_called_once()
        self.assertEqual(inv.tfhka_digitalization_state, "success")

    # ------------------------------------------------------------------
    # Entradas manuales
    # ------------------------------------------------------------------

    def test_generate_digital_rejects_other_printer_journal(self):
        self.company.digitalization_with_payment_tfhka = True
        inv = self._create_invoice(self.other_journal, post=True)
        with self.assertRaises(UserError):
            inv.action_tfhka_generate_digital()
        self.assertNotEqual(inv.tfhka_digitalization_state, "queued")

    def test_batch_service_rejects_other_printer_journal(self):
        self.company.write({
            "digitalization_with_payment_tfhka": True,
            "batch_invoicing_tfhka": True,
        })
        inv = self._create_invoice(self.other_journal, post=True)
        with self.assertRaises(UserError):
            self.env["tfhka.batch.service"].create_batch(inv)

    def test_retention_labels_name_the_printer(self):
        """Con las dos imprentas, la retención muestra los campos de ambas:
        los de TFHKA dicen su nombre, igual que en la factura (H-10)."""
        for retention_type in ("iva", "islr"):
            view = self.env.ref(
                f"l10n_ve_payment_extension.view_retention_{retention_type}_form_l10n_ve_payment_extension"
            )
            arch = etree.fromstring(
                self.env["account.retention"].get_view(view.id, "form")["arch"]
            )
            for name in ("is_digitalized", "tfhka_digitalization_state"):
                with self.subTest(retention_type=retention_type, field=name):
                    self.assertIn("TFHKA", arch.find(f".//field[@name='{name}']").get("string"))

    # ------------------------------------------------------------------
    # Multimoneda por un pago en divisa
    # ------------------------------------------------------------------

    def test_foreign_payment_does_not_mark_other_printer_invoices(self):
        """Un pago en divisa vuelve multimoneda la factura de TFHKA y la de un
        diario sin facturación digital, pero no la de otra imprenta: esa marca
        es la misma para todas y cada imprenta decide la de sus facturas."""
        plain_journal = self._create_journal("Plano", "JPL", digital_invoice=False)
        tfhka = self._create_invoice(self.tfhka_journal)
        plain = self._create_invoice(plain_journal)
        other = self._create_invoice(self.other_journal)
        moves = tfhka | plain | other
        with patch.object(
            self.env.registry["account.move"], "_has_usd_reconciled_payment", return_value=True
        ):
            moves.write({"show_payment_box": True})
            moves._compute_multi_currency_invoice_lock()
            self.assertEqual(moves.mapped("multi_currency_invoice"), [True, True, False])
            self.assertEqual(moves.mapped("multi_currency_invoice_lock"), [True, True, False])
            self.assertFalse(other.line_currency_id)

    # ------------------------------------------------------------------
    # Botones y campos
    # ------------------------------------------------------------------

    def test_buttons_hidden_for_other_printer_journal(self):
        inv_tfhka = self._create_invoice(self.tfhka_journal, post=True)
        inv_other = self._create_invoice(self.other_journal, post=True)
        (inv_tfhka | inv_other)._compute_invisible_check()
        self.assertFalse(inv_tfhka.show_digital_invoice)
        self.assertTrue(inv_other.show_digital_invoice)
        self.assertTrue(inv_tfhka.journal_is_tfhka)
        self.assertFalse(inv_other.journal_is_tfhka)

    # ------------------------------------------------------------------
    # Migración
    # ------------------------------------------------------------------

    def _load_migration(self):
        path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "migrations", "20.0.1.0.11", "post-migrate.py",
        )
        spec = importlib.util.spec_from_file_location("tfhka_post_migrate_20_0_1_0_5", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_migration_assigns_tfhka_to_unassigned_digital_journals(self):
        migration = self._load_migration()
        plain = self._create_journal("Plano", "JPL", digital_invoice=False)
        for journal in (self.tfhka_journal, self.other_journal, plain):
            self._set_provider_sql(journal, None)

        self.env.flush_all()
        migration.migrate(self.env.cr, "20.0.1.0.0")
        (self.tfhka_journal | self.other_journal | plain).invalidate_recordset()
        # Sin unidigital_serie_id (módulo no instalado) todo diario digital
        # de una compañía TFHKA pasa a TFHKA; el no digital se queda igual.
        self.assertEqual(self.tfhka_journal.digital_invoice_provider, "tfhka")
        self.assertEqual(self.other_journal.digital_invoice_provider, "tfhka")
        self.assertFalse(plain.digital_invoice_provider)

    def test_migration_skips_company_without_tfhka_and_existing_provider(self):
        migration = self._load_migration()
        self._set_provider_sql(self.tfhka_journal, None)
        self._set_provider_sql(self.other_journal, OTHER_PROVIDER)
        self.company.invoice_digital_tfhka = False
        self.env.flush_all()
        migration.migrate(self.env.cr, "20.0.1.0.0")
        self.tfhka_journal.invalidate_recordset()
        self.other_journal.invalidate_recordset()
        self.assertFalse(self.tfhka_journal.digital_invoice_provider)
        self.assertEqual(self.other_journal.digital_invoice_provider, OTHER_PROVIDER)

    def test_migration_skips_unidigital_journals(self):
        migration = self._load_migration()
        if "unidigital_serie_id" in self.env["account.journal"]._fields:
            self.skipTest("binaural_unidigital instalado: la columna es real, lo cubre su migración")
        self.env.cr.execute("ALTER TABLE account_journal ADD COLUMN unidigital_serie_id integer")
        self._set_provider_sql(self.tfhka_journal, None)
        self._set_provider_sql(self.other_journal, None)
        self.env.cr.execute(
            "UPDATE account_journal SET unidigital_serie_id = 1 WHERE id = %s",
            (self.other_journal.id,),
        )
        self.env.flush_all()
        migration.migrate(self.env.cr, "20.0.1.0.0")
        self.tfhka_journal.invalidate_recordset()
        self.other_journal.invalidate_recordset()
        self.assertEqual(self.tfhka_journal.digital_invoice_provider, "tfhka")
        self.assertFalse(self.other_journal.digital_invoice_provider)

    def test_migration_releases_queued_invoices_of_other_printer(self):
        migration = self._load_migration()
        states = ("queued", "processing", "error", "data_error")
        released = self.env["account.move"]
        for state in states:
            inv = self._create_invoice(self.other_journal, post=True)
            self._queue(inv, state)
            released |= inv
        # Interrumpida, pero el log dice que TFHKA la emitió: no se esconde.
        issued = self._create_invoice(self.other_journal, post=True)
        self._queue(issued, "processing")
        self.env["tfhka.api.log"].create({
            "endpoint": "/Emision",
            "company_id": self.company.id,
            "success": True,
            "res_model": "account.move",
            "res_id": issued.id,
        })
        done = self._create_invoice(self.other_journal, post=True)
        done.write({"tfhka_digitalization_state": "success", "is_digitalized": True})
        own = self._create_invoice(self.tfhka_journal, post=True)
        self._queue(own)
        self.env.flush_all()
        migration.migrate(self.env.cr, "20.0.1.0.0")
        (released | issued | done | own).invalidate_recordset()
        self.assertEqual(set(released.mapped("tfhka_digitalization_state")), {"not_applicable"})
        self.assertEqual(issued.tfhka_digitalization_state, "processing")
        self.assertEqual(done.tfhka_digitalization_state, "success")
        self.assertEqual(own.tfhka_digitalization_state, "queued")
