import importlib.util
import os

from odoo import Command
from odoo.tests import Form, tagged

from .common_currency import CurrencyFixtureCommon


@tagged("l10n_ve_igtf", "-at_install", "post_install", "revalorize_alter")
class TestRevalorizeAlterConfig(CurrencyFixtureCommon):
    """Tarea 88205, casos A (1-6) y B (7-15): la configuración «Revalorizar moneda alterna» y el
    campo del pago, con Form (onchange y modificadores como en pantalla)."""

    def setUp(self):
        super().setUp()
        adv_customer = self.env["account.account"].create({
            "name": "Anticipo cliente 88205", "code": "2301C88",
            "account_type": "liability_current", "reconcile": True, "is_advance_account": True,
            "company_ids": [Command.set([self.company.id])],
        })
        adv_supplier = self.env["account.account"].create({
            "name": "Anticipo proveedor 88205", "code": "1301P88",
            "account_type": "asset_current", "reconcile": True, "is_advance_account": True,
            "company_ids": [Command.set([self.company.id])],
        })
        self.partner.write({
            "default_advance_customer_account_id": adv_customer.id,
            "default_advance_supplier_account_id": adv_supplier.id,
        })

    def _form(self, payment_type="inbound", journal=None, advance=True):
        form = Form(self.env["account.payment"].with_context(
            default_payment_type=payment_type,
            default_partner_type="customer" if payment_type == "inbound" else "supplier",
            default_is_advance_payment=advance,
        ))
        form.partner_id = self.partner
        form.journal_id = journal or self.bank["VEF"]
        form.amount = 10000.0
        return form

    def _assert_invisible(self, form):
        with self.assertRaises(AssertionError):
            form.revalorize_alter_vef = True

    # --- A. Configuración general (1-6) ---------------------------------------------------------
    def test_01_company_field_has_three_options(self):
        field = self.env["res.company"]._fields["revalorize_alter_mode"]
        self.assertEqual([k for k, _v in field.selection], ["active", "inactive", "mixed"])
        self.assertEqual(self.company.revalorize_alter_mode, "active")

    def test_02_03_04_settings_save_each_option(self):
        for mode in ("active", "inactive", "mixed"):
            with Form(self.env["res.config.settings"]) as settings:
                settings.revalorize_alter_mode = mode
            self.env["res.config.settings"].create({"revalorize_alter_mode": mode}).execute()
            self.company.invalidate_recordset()
            self.assertEqual(self.company.revalorize_alter_mode, mode)

    def test_05_migration_maps_old_check(self):
        """Check anterior marcado (conservaba el monto alterno) -> Desactivado; desmarcado -> Activo.
        Cada pago: revalorize = NOT keep."""
        path = os.path.join(os.path.dirname(__file__), "..", "migrations", "19.0.1.2.41", "post-migration.py")
        spec = importlib.util.spec_from_file_location("post_migration_88205", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        other = self.env["res.company"].create({"name": "Compañía 2 (88205)"})
        self.company.revalorize_payments_vef = True
        other.revalorize_payments_vef = False
        payment = self._form().save()
        self.env.cr.execute(
            "UPDATE account_payment SET keep_alter_value_vef = true, revalorize_alter_vef = true WHERE id = %s",
            [payment.id])
        module.migrate(self.env.cr, "19.0.1.2.27")
        self.env.invalidate_all()
        self.assertEqual(self.company.revalorize_alter_mode, "inactive")
        self.assertEqual(other.revalorize_alter_mode, "active")
        self.assertFalse(payment.revalorize_alter_vef)

    def test_06_settings_need_accounting_rights(self):
        user = self.env["res.users"].create({
            "name": "Sin permisos 88205", "login": "sin_permisos_88205",
            "group_ids": [Command.set([self.env.ref("base.group_user").id])],
        })
        with self.assertRaises(Exception):
            self.env["res.config.settings"].with_user(user).create({"revalorize_alter_mode": "mixed"}).execute()

    # --- B. Campo en el pago (7-15) -------------------------------------------------------------
    def test_07_field_label_renamed(self):
        field = self.env["account.payment"]._fields["revalorize_alter_vef"]
        self.assertEqual(field.string, "Ajuste de Conversión de moneda alterna")
        arch = self.env["account.payment"].get_view(self.env.ref("account.view_account_payment_form").id)["arch"]
        self.assertIn("revalorize_alter_vef", arch)
        self.assertNotIn("keep_alter_value_vef", arch)

    def _test_advance_checked_readonly(self, payment_type):
        self.company.revalorize_alter_mode = "active"
        form = self._form(payment_type)
        self.assertTrue(form.revalorize_alter_vef)
        with self.assertRaises(AssertionError):  # solo lectura
            form.revalorize_alter_vef = False
        payment = form.save()
        self.assertTrue(payment.revalorize_alter_vef)
        self.assertFalse(payment.keep_alter_value_vef)

    def test_08_active_customer_checked_readonly(self):
        self._test_advance_checked_readonly("inbound")

    def test_09_active_supplier_checked_readonly(self):
        self._test_advance_checked_readonly("outbound")

    def test_10_inactive_field_invisible(self):
        self.company.revalorize_alter_mode = "inactive"
        for payment_type in ("inbound", "outbound"):
            form = self._form(payment_type)
            self._assert_invisible(form)
            self.assertFalse(form.save().revalorize_alter_vef)

    def _test_mixed(self, payment_type):
        self.company.revalorize_alter_mode = "mixed"
        form = self._form(payment_type)
        self.assertFalse(form.revalorize_alter_vef)
        form.revalorize_alter_vef = True
        first = form.save()
        second = self._form(payment_type).save()
        self.assertTrue(first.revalorize_alter_vef)
        self.assertFalse(first.keep_alter_value_vef)
        self.assertFalse(second.revalorize_alter_vef)
        self.assertTrue(second.keep_alter_value_vef)

    def test_11_mixed_customer_default_and_edit(self):
        self._test_mixed("inbound")

    def test_12_mixed_supplier_default_and_edit(self):
        self._test_mixed("outbound")

    def test_13_not_advance_field_hidden(self):
        for mode in ("active", "inactive", "mixed"):
            self.company.revalorize_alter_mode = mode
            form = self._form(advance=False)
            self._assert_invisible(form)

    def test_13a_not_advance_keeps_previous_default(self):
        """Pago que NO es anticipo: la opción no se ve y conserva el comportamiento previo: revalorizado (keep=False),
        salvo Desactivado, que equivale al check anterior marcado (keep=True). En Mixto NO nace histórico."""
        expected_keep = {"active": False, "mixed": False, "inactive": True}
        for mode, keep in expected_keep.items():
            with self.subTest(mode=mode):
                self.company.revalorize_alter_mode = mode
                payment = self._form(advance=False).save()
                self.assertEqual(payment.keep_alter_value_vef, keep)
                self.assertEqual(payment.revalorize_alter_vef, not keep)

    def test_13b_field_only_for_revalorizate_group(self):
        """El campo del pago solo lo ve quien está en el grupo «revalorizate_vef_group» (restricción previa a la tarea)."""
        group = self.env.ref("l10n_ve_igtf.revalorizate_vef_group")
        accountant = self.env.ref("account.group_account_invoice")
        user = self.env["res.users"].create({
            "name": "Contador sin grupo 88205", "login": "zz88205_nogroup",
            "company_id": self.company.id, "company_ids": [(6, 0, self.company.ids)],
            "group_ids": [(6, 0, accountant.ids)],
        })
        payment_model = self.env["account.payment"]
        arch = payment_model.with_user(user).get_view(view_type="form")["arch"]
        self.assertNotIn('name="revalorize_alter_vef"', arch)
        user.group_ids = [(4, group.id)]
        arch = payment_model.with_user(user).get_view(view_type="form")["arch"]
        self.assertIn('name="revalorize_alter_vef"', arch)

    def test_14_usd_journal_field_hidden(self):
        for mode in ("active", "mixed"):
            self.company.revalorize_alter_mode = mode
            form = self._form(journal=self.bank["USD"])
            self._assert_invisible(form)

    def test_15_change_journal_in_draft(self):
        self.company.revalorize_alter_mode = "mixed"
        form = self._form()
        form.revalorize_alter_vef = True
        form.journal_id = self.bank["USD"]
        self._assert_invisible(form)
        form.journal_id = self.bank["VEF"]
        form.revalorize_alter_vef = True  # vuelve a verse y a poder editarse
        self.assertTrue(form.save())
