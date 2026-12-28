from odoo import Command
from odoo.tests import Form, tagged

from .common_currency import CurrencyFixtureCommon


@tagged("l10n_ve_igtf", "-at_install", "post_install", "revalorize_alter")
class TestRevalorizeAlterConfig(CurrencyFixtureCommon):
    """Tarea 88205, casos A (1-6) y B (7-15): la configuración «Revalorizar moneda alterna» y el
    campo del pago, con Form (onchange y modificadores como en pantalla)."""

    def setUp(self):
        super().setUp()
        # en una base nueva con más módulos VEF viene inactiva y no deja validar documentos
        self.vef.active = True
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
            form.keep_alter_value_vef = True

    # --- A. Configuración general (1-6) ---------------------------------------------------------
    def test_01_company_field_has_three_options(self):
        field = self.env["res.company"]._fields["revalorize_alter_mode"]
        self.assertEqual([k for k, _v in field.selection], ["active", "inactive", "mixed"])
        self.assertEqual(self.env["res.company"].default_get(["revalorize_alter_mode"])["revalorize_alter_mode"],
                         "inactive", "Por defecto igual que el check anterior (desmarcado)")

    def test_02_03_04_settings_save_each_option(self):
        # con el módulo operativo instalado, los ajustes exigen sus cuentas de diferencial en multimoneda
        operative = [name for name in self.company._fields
                     if name.startswith("operative_") and name.endswith("currency_exchange_account_id")]
        if operative:
            account = self.env["account.account"].create({
                "name": "Diferencial operativo 88205", "code": "4009O88", "account_type": "income",
                "company_ids": [Command.set([self.company.id])],
            })
            self.company.write({name: account.id for name in operative})
        for mode in ("active", "inactive", "mixed"):
            with Form(self.env["res.config.settings"]) as settings:
                settings.revalorize_alter_mode = mode
            self.env["res.config.settings"].create({"revalorize_alter_mode": mode}).execute()
            self.company.invalidate_recordset()
            self.assertEqual(self.company.revalorize_alter_mode, mode)

    def _recreate_mode_column(self, old_values=None):
        """Simula el update desde una base sin el campo nuevo: borra la columna del modo y, si se pasa
        `old_values` ({compañía: valor}), crea la columna del check anterior con esos valores; luego corre
        el `_auto_init` del modelo como lo hace el update del módulo."""
        cr = self.env.cr
        self.env.flush_all()
        cr.execute("ALTER TABLE res_company DROP COLUMN revalorize_alter_mode")
        cr.execute("ALTER TABLE res_company DROP COLUMN IF EXISTS revalorize_payments_vef")
        if old_values is not None:
            cr.execute("ALTER TABLE res_company ADD COLUMN revalorize_payments_vef boolean")
            for company, value in old_values.items():
                cr.execute("UPDATE res_company SET revalorize_payments_vef = %s WHERE id = %s", (value, company.id))
        self._run_auto_init()

    def _run_auto_init(self):
        """Lo que hace el update del módulo con el modelo (`_auto_init` + `init`)."""
        self.env.registry.init_models(self.env.cr, ["res.company"], {"module": "l10n_ve_igtf"}, install=False)
        self.env.invalidate_all()

    def test_05_auto_init_maps_old_check(self):
        """Check anterior marcado (conservaba el monto alterno histórico) -> Activo; desmarcado o vacío ->
        Desactivado. El pago conserva su check."""
        other = self.env["res.company"].create({"name": "Compañía 2 (88205)"})
        third = self.env["res.company"].create({"name": "Compañía 3 (88205)"})
        payment = self._form().save()
        keep = payment.keep_alter_value_vef
        self._recreate_mode_column({self.company: True, other: False, third: None})
        self.assertEqual(self.company.revalorize_alter_mode, "active")
        self.assertEqual(other.revalorize_alter_mode, "inactive")
        self.assertEqual(third.revalorize_alter_mode, "inactive")
        self.assertEqual(payment.keep_alter_value_vef, keep)

    def test_05b_auto_init_runs_only_once(self):
        """Con la columna ya creada, otro update no pisa lo que eligió el usuario."""
        self._recreate_mode_column({self.company: True})
        self.company.revalorize_alter_mode = "mixed"
        self.env.flush_all()
        self._run_auto_init()
        self.assertEqual(self.company.revalorize_alter_mode, "mixed")

    def test_05c_auto_init_without_old_column_uses_default(self):
        """Instalación nueva (sin el check anterior): todas las compañías quedan en Desactivado."""
        other = self.env["res.company"].create({"name": "Compañía 2 (88205)"})
        self._recreate_mode_column()
        self.assertEqual(self.company.revalorize_alter_mode, "inactive")
        self.assertEqual(other.revalorize_alter_mode, "inactive")

    def test_06_settings_need_accounting_rights(self):
        user = self.env["res.users"].create({
            "name": "Sin permisos 88205", "login": "sin_permisos_88205",
            "group_ids": [Command.set([self.env.ref("base.group_user").id])],
        })
        with self.assertRaises(Exception):
            self.env["res.config.settings"].with_user(user).create({"revalorize_alter_mode": "mixed"}).execute()

    # --- B. Campo en el pago (7-15) -------------------------------------------------------------
    def test_07_reuses_existing_payment_field(self):
        arch = self.env["account.payment"].get_view(self.env.ref("account.view_account_payment_form").id)["arch"]
        self.assertIn("keep_alter_value_vef", arch)
        self.assertNotIn("revalorize_alter_vef", self.env["account.payment"]._fields)
        self.assertEqual(self.env["account.payment"]._fields["keep_alter_value_vef"].string,
                         "Keep historic alternate amount")

    def _test_advance_checked_readonly(self, payment_type):
        self.company.revalorize_alter_mode = "active"
        form = self._form(payment_type)
        self.assertTrue(form.keep_alter_value_vef)
        with self.assertRaises(AssertionError):  # solo lectura
            form.keep_alter_value_vef = False
        self.assertTrue(form.save().keep_alter_value_vef)

    def test_08_active_customer_checked_readonly(self):
        self._test_advance_checked_readonly("inbound")

    def test_09_active_supplier_checked_readonly(self):
        self._test_advance_checked_readonly("outbound")

    def test_10_inactive_field_invisible(self):
        self.company.revalorize_alter_mode = "inactive"
        for payment_type in ("inbound", "outbound"):
            form = self._form(payment_type)
            self._assert_invisible(form)
            self.assertFalse(form.save().keep_alter_value_vef)

    def _test_mixed(self, payment_type):
        self.company.revalorize_alter_mode = "mixed"
        form = self._form(payment_type)
        self.assertTrue(form.keep_alter_value_vef, "Mixto nace histórico (marcado)")
        form.keep_alter_value_vef = False
        first = form.save()
        second = self._form(payment_type).save()
        self.assertFalse(first.keep_alter_value_vef)
        self.assertTrue(second.keep_alter_value_vef)

    def test_11_mixed_customer_default_and_edit(self):
        self._test_mixed("inbound")

    def test_12_mixed_supplier_default_and_edit(self):
        self._test_mixed("outbound")

    def test_13_not_advance_field_hidden(self):
        for mode in ("active", "inactive", "mixed"):
            self.company.revalorize_alter_mode = mode
            self._assert_invisible(self._form(advance=False))

    def test_13a_not_advance_always_born_unchecked(self):
        """Pago que NO es anticipo: el check no le sirve; nace en falso sin importar la configuración."""
        for mode in ("active", "inactive", "mixed"):
            with self.subTest(mode=mode):
                self.company.revalorize_alter_mode = mode
                self.assertFalse(self._form(advance=False).save().keep_alter_value_vef)

    def test_13d_payment_created_by_code_decides_from_its_own_values(self):
        """Pago creado por código (app móvil): sin contexto de formulario, el check sale de los valores del pago."""
        base = {
            "payment_type": "inbound", "partner_type": "customer", "partner_id": self.partner.id,
            "journal_id": self.bank["VEF"].id, "amount": 10000.0,
        }
        for mode, expected in (("active", True), ("mixed", True), ("inactive", False)):
            with self.subTest(mode=mode):
                self.company.revalorize_alter_mode = mode
                advance = self.env["account.payment"].create({**base, "is_advance_payment": True})
                self.assertEqual(advance.keep_alter_value_vef, expected)
                plain = self.env["account.payment"].create({**base, "is_advance_payment": False})
                self.assertFalse(plain.keep_alter_value_vef, "Un pago que no es anticipo nace desmarcado")
        self.company.revalorize_alter_mode = "mixed"
        explicit = self.env["account.payment"].create({**base, "is_advance_payment": False, "keep_alter_value_vef": True})
        self.assertTrue(explicit.keep_alter_value_vef, "Si el valor viene en los datos (retenciones) se respeta")

    def test_13c_toggle_advance_sets_default(self):
        self.company.revalorize_alter_mode = "active"
        form = self._form(advance=False)
        form.is_advance_payment = True
        self.assertTrue(form.keep_alter_value_vef)
        form.is_advance_payment = False
        self.assertFalse(form.keep_alter_value_vef)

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
        self.assertNotIn('name="keep_alter_value_vef"', arch)
        user.group_ids = [(4, group.id)]
        arch = payment_model.with_user(user).get_view(view_type="form")["arch"]
        self.assertIn('name="keep_alter_value_vef"', arch)

    def test_14_usd_journal_field_hidden(self):
        for mode in ("active", "mixed"):
            self.company.revalorize_alter_mode = mode
            form = self._form(journal=self.bank["USD"])
            self._assert_invisible(form)

    def test_15_change_journal_in_draft(self):
        self.company.revalorize_alter_mode = "mixed"
        form = self._form()
        form.keep_alter_value_vef = False
        form.journal_id = self.bank["USD"]
        self._assert_invisible(form)
        form.journal_id = self.bank["VEF"]
        form.keep_alter_value_vef = True  # vuelve a verse y a poder editarse
        self.assertTrue(form.save())
