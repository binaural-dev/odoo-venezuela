import importlib.util
import os

from odoo.tests import TransactionCase, tagged
from odoo.tools import sql

MIGRATION_FILE = "pre-add_public_entity_retention_columns.py"


@tagged("post_install", "-at_install", "public_entity_migration")
class TestMigrationPublicEntityColumns(TransactionCase):
    """The pre-migration of the public entity retentions on a database that does not have the
    columns yet: the script of 19 runs when a database comes from an older 19, and the one of 20 in
    a database that is already in 20. A clean install creates the columns from the models and never
    runs them, so only these tests and the update of an existing database exercise them."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.migrations = {
            version: cls._load_migration(version) for version in ("19.0.2.3.0", "20.0.1.0.5")
        }
        cls.columns = cls.migrations["20.0.1.0.5"].COLUMNS

    @classmethod
    def _load_migration(cls, version):
        path = os.path.join(os.path.dirname(__file__), "..", "migrations", version, MIGRATION_FILE)
        spec = importlib.util.spec_from_file_location("l10n_ve_public_entity_columns", path)
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        return migration

    def _column_types(self):
        return {
            table: {
                column: sql.table_columns(self.env.cr, table)[column]["udt_name"]
                for column in columns
            }
            for table, columns in self.columns.items()
        }

    def _drop_columns(self):
        for table, columns in self.columns.items():
            for column in columns:
                self.env.cr.execute(
                    sql.SQL(
                        "ALTER TABLE %s DROP COLUMN %s CASCADE",
                        sql.SQL.identifier(table),
                        sql.SQL.identifier(column),
                    )
                )

    def test_01_creates_the_columns_with_the_type_of_the_field(self):
        """The columns come back with the same type the models give them, so the update does not
        convert them afterwards."""
        self.env.flush_all()
        types_of_the_models = self._column_types()
        for version, migration in self.migrations.items():
            with self.subTest(version=version):
                self._drop_columns()
                migration.migrate(self.env.cr, version)
                self.assertEqual(self._column_types(), types_of_the_models)

    def test_02_keeps_the_columns_that_already_exist(self):
        """Running them again changes nothing."""
        self.env.flush_all()
        types_of_the_models = self._column_types()
        for version, migration in self.migrations.items():
            with self.subTest(version=version):
                migration.migrate(self.env.cr, version)
                self.assertEqual(self._column_types(), types_of_the_models)
