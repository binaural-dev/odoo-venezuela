import importlib.util
from pathlib import Path

from odoo.tests import TransactionCase, tagged
from odoo.tools.safe_eval import safe_eval


def _load_migration():
    """`migrations/19.0.3.0.5/` is not a valid package name (dots): the script
    is loaded from its path."""
    path = Path(__file__).parents[1] / "migrations" / "19.0.3.0.5" / "post-migration.py"
    spec = importlib.util.spec_from_file_location("l10n_ve_donation_migrate_19_0_3_0_5", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@tagged("post_install", "-at_install", "l10n_ve_donation")
class TestMigrationScrapActionDomain(TransactionCase):
    """migrations/19.0.3.0.5/post-migration.py empties the domain that version 17
    left on the native Scrap action.

    Covers: REQ-DON-036.
    """

    OLD_DOMAIN = "[('is_donation', '=', False)]"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.migration = _load_migration()
        cls.action = cls.env.ref("stock.action_stock_scrap")

    def _migrate(self):
        self.migration.migrate(self.env.cr, "19.0.3.0.4")

    def test_new_install_has_no_domain_on_the_scrap_action(self):
        # REQ-DON-036
        self.assertFalse(self.action.domain)
        self.assertNotIn("is_donation", self.env["stock.scrap"]._fields)

    def test_old_domain_is_emptied_and_the_action_opens(self):
        # REQ-DON-036
        self.action.domain = self.OLD_DOMAIN
        with self.assertRaisesRegex(ValueError, "is_donation"):
            self.env["stock.scrap"].search(safe_eval(self.action.domain))

        self._migrate()

        self.assertFalse(self.action.domain)
        self.env["stock.scrap"].web_search_read(
            safe_eval(self.action.domain or "[]"), {"name": {}}
        )

    def test_old_domain_with_list_leaf_is_emptied(self):
        # REQ-DON-036
        self.action.domain = '[["is_donation", "=", False]]'
        self._migrate()
        self.assertFalse(self.action.domain)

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
            [("module", "=", "stock"), ("name", "=", "action_stock_scrap")]
        ).unlink()
        self._migrate()
