import importlib.util
import os

from odoo.tests import TransactionCase, tagged

MIGRATION_FILE = "pre-10-keep_fiscal_code_field.py"


@tagged("post_install", "-at_install", "l10n_ve_account_mf")
class TestMigrationFiscalCodeField(TransactionCase):
    """The pre-migration that keeps account.tax.fiscal_code: the script of 19 runs when a database
    comes from an older 19, and the one of 20 in a database that is already in 20. A clean install
    never runs them."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.migrations = {
            version: cls._load_migration(version) for version in ("19.0.1.4.2", "20.0.1.0.2")
        }
        cls.field_id = cls.env["ir.model.fields"]._get("account.tax", "fiscal_code").id

    @classmethod
    def _load_migration(cls, version):
        path = os.path.join(os.path.dirname(__file__), "..", "migrations", version, MIGRATION_FILE)
        spec = importlib.util.spec_from_file_location("l10n_ve_keep_fiscal_code_field", path)
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        return migration

    def _base_xmlids(self):
        self.env.cr.execute(
            """
            SELECT id, model, res_id, noupdate
              FROM ir_model_data
             WHERE module = 'l10n_ve_mf_base' AND name = 'field_account_tax__fiscal_code'
            """
        )
        return self.env.cr.fetchall()

    def test_01_creates_the_missing_xmlid(self):
        """l10n_ve_mf_base was not updated yet: the field gets its xmlid."""
        self.env.flush_all()
        for version, migration in self.migrations.items():
            with self.subTest(version=version):
                self.env.cr.execute(
                    """
                    DELETE FROM ir_model_data
                          WHERE module = 'l10n_ve_mf_base'
                            AND name = 'field_account_tax__fiscal_code'
                    """
                )
                migration.migrate(self.env.cr, version)
                self.assertEqual(
                    [row[1:] for row in self._base_xmlids()],
                    [("ir.model.fields", self.field_id, False)],
                )

    def test_02_keeps_the_existing_xmlid(self):
        """Running them again changes nothing."""
        self.env.flush_all()
        before = self._base_xmlids()
        self.assertEqual(len(before), 1)
        for version, migration in self.migrations.items():
            with self.subTest(version=version):
                migration.migrate(self.env.cr, version)
                self.assertEqual(self._base_xmlids(), before)
