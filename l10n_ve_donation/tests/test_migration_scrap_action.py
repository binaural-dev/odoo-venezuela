import importlib.util
from pathlib import Path

from odoo.tests import TransactionCase, tagged
from odoo.tools.safe_eval import safe_eval


def _load_migration(folder, name):
    """The migration folders are not valid package names (dots): the script is loaded from its path."""
    path = Path(__file__).parents[1] / "migrations" / folder / "post-migration.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@tagged("post_install", "-at_install", "l10n_ve_donation")
class TestMigrationScrapActionDomain(TransactionCase):
    """migrations/20.0.1.0.1/post-migration.py gives back its domain to the native Scrap action.

    The donation by scrap left the module: the domain that it wrote on the action (the donations
    out of the list of scraps) points to a field that no longer exists.

    Covers: REQ-DON-036.
    """

    OLD_DOMAIN = "[('is_scrap', '=', True), ('is_donation', '=', False)]"
    CORE_DOMAIN = "[('is_scrap', '=', True)]"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.migration = _load_migration("20.0.1.0.1", "l10n_ve_donation_migrate_20_0_1_0_1")
        cls.legacy_migration = _load_migration("19.0.3.0.5", "l10n_ve_donation_migrate_19_0_3_0_5")
        cls.action = cls.env.ref("stock.stock_scrapped_moves_action")

    def _migrate(self):
        self.migration.migrate(self.env.cr, "20.0.1.0.0")

    def test_new_install_has_the_domain_of_the_core_on_the_scrap_action(self):
        # REQ-DON-036
        self.assertEqual(self.action.domain, self.CORE_DOMAIN)
        self.assertNotIn("is_donation", self.env["stock.move"]._fields)

    def test_old_domain_is_reset_and_the_action_opens(self):
        # REQ-DON-036
        self.action.domain = self.OLD_DOMAIN
        with self.assertRaisesRegex(ValueError, "is_donation"):
            self.env["stock.move"].search(safe_eval(self.action.domain))

        self._migrate()

        self.assertEqual(self.action.domain, self.CORE_DOMAIN)
        self.env["stock.move"].web_search_read(safe_eval(self.action.domain), {"reference": {}})

    def test_old_domain_with_list_leaf_is_reset(self):
        # REQ-DON-036
        self.action.domain = '[["is_scrap", "=", true], ["is_donation", "=", false]]'
        self._migrate()
        self.assertEqual(self.action.domain, self.CORE_DOMAIN)

    def test_other_domain_is_left_alone(self):
        # REQ-DON-036
        domain = "[('state', '=', 'done')]"
        self.action.domain = domain
        self._migrate()
        self.assertEqual(self.action.domain, domain)

    def test_unreadable_domain_is_left_alone(self):
        # REQ-DON-036
        domain = "[('company_id', 'in', allowed_company_ids)]"
        self.action.domain = domain
        self._migrate()
        self.assertEqual(self.action.domain, domain)

    def test_without_the_action_nothing_fails(self):
        # REQ-DON-036
        self.env["ir.model.data"].search(
            [("module", "=", "stock"), ("name", "=", "stock_scrapped_moves_action")]
        ).unlink()
        self._migrate()

    def test_legacy_migration_without_the_old_action_nothing_fails(self):
        # REQ-DON-036: `stock.action_stock_scrap` does not exist in Odoo 20.
        self.legacy_migration.migrate(self.env.cr, "19.0.3.0.4")
