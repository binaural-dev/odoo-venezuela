import importlib.util
import os
from unittest.mock import patch

from odoo import upgrade
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from .. import hooks
from ..migrations import _common

_MODULE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_RETIRE_SCRIPT = os.path.join(
    _MODULE_DIR, "migrations", "19.0.1.0.3", "end-10-retire_operative_modules_without_successor.py",
)
_PRE_UPGRADE_SCRIPT = os.path.join(
    _MODULE_DIR, "upgrade_scripts", "pre-10-operative_to_homologated.py",
)


def _load_script(path, name):
    """The migrations/<version>/ and upgrade_scripts/ folders are not packages: load from the path."""
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_retire_script():
    return _load_script(_RETIRE_SCRIPT, "l10n_ve_base_end_10_retire")


class _UpgradeUtilStandIn:
    """The calls to odoo.upgrade.util of the conversion, for an environment without upgrade-util.

    The CI image does not ship upgrade-util, and the conversion only imports it to remove the
    views of the legacy modules and to fill the migration report.
    """

    def __init__(self, env):
        self.env = env

    def remove_view(self, cr, view_id=None, **kwargs):
        self.env["ir.ui.view"].browse(view_id).unlink()

    def add_to_migration_reports(self, message, **kwargs):
        return None


@tagged("post_install", "-at_install", "l10n_ve_base")
class TestOperativeBridge(TransactionCase):
    """Conversion of a database of the v17 operativa line, on made-up module names."""

    def setUp(self):
        super().setUp()
        if importlib.util.find_spec("odoo.upgrade.util") is None:
            patcher = patch.object(upgrade, "util", _UpgradeUtilStandIn(self.env), create=True)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _create_module(self, name, state="installed", version="17.0.1.0.5"):
        self.env.cr.execute(
            """
            INSERT INTO ir_module_module (name, state, latest_version, auto_install, demo)
                 VALUES (%s, %s, %s, false, false)
              RETURNING id
            """,
            [name, state, version],
        )
        (module_id,) = self.env.cr.fetchone()
        self.env.cr.execute(
            """
            INSERT INTO ir_model_data (module, name, model, res_id, noupdate)
                 VALUES ('base', %s, 'ir.module.module', %s, true)
            """,
            ["module_" + name, module_id],
        )
        return module_id

    def _module(self, name):
        self.env.cr.execute(
            "SELECT state, latest_version FROM ir_module_module WHERE name = %s", [name]
        )
        return self.env.cr.fetchone()

    def _create_xmlid(self, module, name, record):
        self.env["ir.model.data"].create(
            {"module": module, "name": name, "model": record._name, "res_id": record.id}
        )

    def _xmlid_record(self, module, name):
        self.env.cr.execute(
            "SELECT model, res_id FROM ir_model_data WHERE module = %s AND name = %s",
            [module, name],
        )
        row = self.env.cr.fetchone()
        return row and self.env[row[0]].browse(row[1])

    def _convert(self, pairs, xmlid_renames=None):
        self.env.flush_all()
        lines = _common.convert(self.env.cr, renamed_modules=pairs, xmlid_renames=xmlid_renames or {})
        self.env.invalidate_all()
        return lines

    def test_legacy_module_becomes_its_successor(self):
        self._create_module("x_legacy_rate")
        partner = self.env["res.partner"].create({"name": "Legacy Record"})
        self._create_xmlid("x_legacy_rate", "partner_binaural", partner)
        view = self.env["ir.ui.view"].create(
            {
                "name": "x.legacy.rate.view",
                "model": "res.partner",
                "arch": "<form><field name='name'/></form>",
            }
        )
        self._create_xmlid("x_legacy_rate", "view_legacy", view)

        lines = self._convert(
            (("x_legacy_rate", "x_new_rate"),),
            {"x_legacy_rate": {"partner_binaural": "partner_l10n_ve"}},
        )

        self.assertFalse(self._module("x_legacy_rate"))
        self.assertEqual(self._module("x_new_rate"), ("to upgrade", "17.0.1.0.5"))
        self.assertEqual(self._xmlid_record("x_new_rate", "partner_l10n_ve"), partner)
        self.assertFalse(self._xmlid_record("x_new_rate", "partner_binaural"))
        self.assertFalse(view.exists())
        self.assertFalse(self._xmlid_record("base", "module_x_legacy_rate"))
        self.assertTrue(self._xmlid_record("base", "module_x_new_rate"))
        self.assertTrue(any("x_legacy_rate -> x_new_rate (renamed)" in line for line in lines))

    def test_v16_successor_is_registered_as_v17(self):
        """The successor migrations only act from 17, so a v16 module is registered as one."""
        self._create_module("x_legacy_rate", version="16.0.4.17.19")

        self._convert((("x_legacy_rate", "x_new_rate"),))

        self.assertEqual(self._module("x_new_rate"), ("to upgrade", _common.BASE_V17_VERSION))

    def test_placeholder_of_the_successor_is_replaced(self):
        self._create_module("x_legacy_rate")
        self._create_module("x_new_rate", state="uninstalled", version=None)

        self._convert((("x_legacy_rate", "x_new_rate"),))

        self.env.cr.execute("SELECT count(*) FROM ir_module_module WHERE name = 'x_new_rate'")
        self.assertEqual(self.env.cr.fetchone()[0], 1)
        self.assertEqual(self._module("x_new_rate"), ("to upgrade", "17.0.1.0.5"))

    def test_legacy_module_is_merged_into_an_installed_successor(self):
        self._create_module("x_legacy_igtf")
        self._create_module("x_new_igtf", version="19.0.1.0.0")
        kept, duplicate, moved = self.env["res.partner"].create(
            [{"name": "Kept"}, {"name": "Duplicate"}, {"name": "Moved"}]
        )
        self._create_xmlid("x_new_igtf", "shared", kept)
        self._create_xmlid("x_legacy_igtf", "shared", duplicate)
        self._create_xmlid("x_legacy_igtf", "own", moved)

        lines = self._convert((("x_legacy_igtf", "x_new_igtf"),))

        self.assertFalse(self._module("x_legacy_igtf"))
        self.assertEqual(self._module("x_new_igtf"), ("to upgrade", "19.0.1.0.0"))
        self.assertEqual(self._xmlid_record("x_new_igtf", "shared"), kept)
        self.assertEqual(self._xmlid_record("x_new_igtf", "own"), moved)
        self.assertEqual(self._xmlid_record("x_new_igtf", "x_legacy_igtf_shared"), duplicate)
        self.assertTrue(any("x_legacy_igtf -> x_new_igtf (merged)" in line for line in lines))
        self.assertTrue(any("x_new_igtf.x_legacy_igtf_shared" in line for line in lines))

    def test_merge_drops_a_legacy_identifier_of_the_same_record(self):
        """A field both modules declare has one record and two identifiers: one is enough."""
        self._create_module("x_legacy_igtf")
        self._create_module("x_new_igtf", version="19.0.1.0.0")
        partner = self.env["res.partner"].create({"name": "Shared"})
        self._create_xmlid("x_new_igtf", "shared", partner)
        self._create_xmlid("x_legacy_igtf", "shared", partner)

        lines = self._convert((("x_legacy_igtf", "x_new_igtf"),))

        self.assertEqual(self._xmlid_record("x_new_igtf", "shared"), partner)
        self.assertFalse(self._xmlid_record("x_new_igtf", "x_legacy_igtf_shared"))
        self.assertFalse(any("kept under a new identifier" in line for line in lines))

    def test_merge_hands_constraints_and_relations_over(self):
        """Deleting the legacy module row would delete them in cascade, orphaning the tables."""
        legacy_id = self._create_module("x_legacy_igtf")
        successor_id = self._create_module("x_new_igtf", version="19.0.1.0.0")
        model_id = self.env["ir.model"]._get_id("res.partner")
        self.env.cr.execute(
            """
            INSERT INTO ir_model_constraint (name, model, module, type)
                 VALUES ('x_legacy_only_constraint', %(model)s, %(legacy)s, 'u'),
                        ('x_shared_constraint', %(model)s, %(legacy)s, 'u'),
                        ('x_shared_constraint', %(model)s, %(successor)s, 'u')
            """,
            {"model": model_id, "legacy": legacy_id, "successor": successor_id},
        )
        self.env.cr.execute(
            "INSERT INTO ir_model_relation (name, model, module) VALUES ('x_legacy_rel', %s, %s)",
            [model_id, legacy_id],
        )

        self._convert((("x_legacy_igtf", "x_new_igtf"),))

        self.env.cr.execute(
            """
            SELECT name, module
              FROM ir_model_constraint
             WHERE name IN ('x_legacy_only_constraint', 'x_shared_constraint')
          ORDER BY name
            """
        )
        self.assertEqual(
            self.env.cr.fetchall(),
            [("x_legacy_only_constraint", successor_id), ("x_shared_constraint", successor_id)],
        )
        self.env.cr.execute("SELECT module FROM ir_model_relation WHERE name = 'x_legacy_rel'")
        self.assertEqual(self.env.cr.fetchall(), [(successor_id,)])

    def test_dependents_follow_the_successor(self):
        self._create_module("x_legacy_rate")
        dependent_id = self._create_module("x_dependent")
        self.env.cr.execute(
            "INSERT INTO ir_module_module_dependency (module_id, name) VALUES (%s, 'x_legacy_rate')",
            [dependent_id],
        )

        self._convert((("x_legacy_rate", "x_new_rate"),))

        self.env.cr.execute(
            "SELECT name FROM ir_module_module_dependency WHERE module_id = %s", [dependent_id]
        )
        self.assertEqual([row[0] for row in self.env.cr.fetchall()], ["x_new_rate"])

    def test_database_without_legacy_modules_is_left_alone(self):
        self._create_module("x_legacy_rate", state="uninstalled")

        lines = self._convert((("x_legacy_rate", "x_new_rate"),))

        self.assertEqual(lines, [])
        self.assertFalse(self._module("x_new_rate"))
        self.assertEqual(self._module("x_legacy_rate"), ("uninstalled", "17.0.1.0.5"))

    def test_v17_flags_are_snapshotted_once(self):
        self._create_module("x_legacy_fiscal")
        partner = self.env["res.partner"].create({"name": "Flagged"})
        self._create_xmlid("x_legacy_fiscal", "field_res_partner__x_flag", partner)
        self.env.flush_all()
        self.env.cr.execute("ALTER TABLE res_partner ADD COLUMN x_flag boolean")
        self.env.cr.execute("UPDATE res_partner SET x_flag = true WHERE id = %s", [partner.id])
        snapshots = (
            ("x_v17_partner_flag", "res_partner", "id, x_flag", "x_flag",
             ("x_legacy_fiscal", "field_res_partner__x_flag")),
        )
        self.assertEqual(_common.missing_snapshots(self.env.cr, snapshots), ["x_v17_partner_flag"])

        created = _common.take_snapshots(self.env.cr, snapshots)

        self.assertEqual(created, ["x_v17_partner_flag"])
        self.env.cr.execute("SELECT id FROM x_v17_partner_flag WHERE x_flag")
        self.assertEqual(self.env.cr.fetchall(), [(partner.id,)])
        self.assertEqual(_common.take_snapshots(self.env.cr, snapshots), [])
        self.assertEqual(_common.missing_snapshots(self.env.cr, snapshots), [])

    def test_same_named_19_column_is_not_snapshotted(self):
        self.env.cr.execute("ALTER TABLE res_partner ADD COLUMN x_flag boolean")
        snapshots = (
            ("x_v17_partner_flag", "res_partner", "id, x_flag", "x_flag",
             ("x_legacy_fiscal", "field_res_partner__x_flag")),
        )

        self.assertEqual(_common.take_snapshots(self.env.cr, snapshots), [])

    def test_operativa_only_fields_are_backed_up(self):
        partner = self.env["res.partner"].create({"name": "Backed Up"})
        self.env.flush_all()
        self.env.cr.execute("ALTER TABLE res_partner ADD COLUMN x_legacy_flag boolean")
        self.env.cr.execute(
            "UPDATE res_partner SET x_legacy_flag = true WHERE id = %s", [partner.id]
        )
        fields = (
            ("x_legacy_rate", "res.partner", "res_partner", "x_legacy_flag", "x_legacy_flag IS TRUE"),
            ("x_other", "res.partner", "res_partner", "x_legacy_flag", "x_legacy_flag IS TRUE"),
            ("x_legacy_rate", "res.partner", "res_partner", "x_gone", "x_gone IS TRUE"),
        )

        counts = _common.backup_fields(self.env.cr, {"x_legacy_rate"}, "17.0.1.0.5", fields)

        self.assertEqual(counts, {"res_partner.x_legacy_flag": 1})
        self.env.cr.execute(
            f"SELECT model, res_id, field, value, source_version FROM {_common.BACKUP_TABLE} "
            "WHERE field = 'x_legacy_flag'"
        )
        self.assertEqual(
            self.env.cr.fetchall(),
            [("res.partner", partner.id, "x_legacy_flag", "true", "17.0.1.0.5")],
        )

    def test_installed_base_module_is_not_registered_again(self):
        before = self._module(_common.BASE_MODULE)

        self.assertFalse(_common.register_base_module(self.env.cr))

        self.assertEqual(self._module(_common.BASE_MODULE), before)

    def _create_journal_snapshot(self):
        self.env.cr.execute("SELECT to_regclass(%s)", [_common.JOURNAL_FISCAL_SNAPSHOT])
        if self.env.cr.fetchone()[0]:
            self.skipTest("this database already has the journal fiscal snapshot")
        self.env.cr.execute(
            "CREATE TABLE %s (journal_id integer, fiscal boolean)"
            % _common.JOURNAL_FISCAL_SNAPSHOT
        )

    def _depends(self, module_id, name):
        self.env.cr.execute(
            "INSERT INTO ir_module_module_dependency (module_id, name) VALUES (%s, %s)",
            [module_id, name],
        )

    def _install_operative(self, module):
        self.env.flush_all()
        lines = _common.install_operative_module(self.env, module=module)
        self.env.invalidate_all()
        return lines

    def test_operative_module_is_marked_to_install(self):
        self._create_journal_snapshot()
        self._create_module("x_operative", state="uninstalled", version=None)

        lines = self._install_operative("x_operative")

        self.assertEqual(self._module("x_operative")[0], "to install")
        self.assertTrue(lines)

    def test_operative_module_is_left_alone_without_snapshot(self):
        self.env.cr.execute("SELECT to_regclass(%s)", [_common.JOURNAL_FISCAL_SNAPSHOT])
        if self.env.cr.fetchone()[0]:
            self.skipTest("this database already has the journal fiscal snapshot")
        self._create_module("x_operative", state="uninstalled", version=None)

        self.assertEqual(self._install_operative("x_operative"), [])

        self.assertEqual(self._module("x_operative")[0], "uninstalled")

    def test_missing_operative_module_is_reported(self):
        self._create_journal_snapshot()

        lines = self._install_operative("x_operative_not_in_addons_path")

        self.assertEqual(len(lines), 1)
        self.assertIn("not in the addons path", lines[0])

    def test_operative_module_install_failure_marks_nothing(self):
        """button_install marks the dependencies before it raises: the savepoint undoes them."""
        self._create_journal_snapshot()
        operative = self._create_module("x_operative", state="uninstalled", version=None)
        self._create_module("x_operative_dep", state="uninstalled", version=None)
        self._depends(operative, "x_operative_dep")
        self._create_module("x_conflict", state="installed")
        self.env.cr.execute(
            "INSERT INTO ir_module_module_exclusion (module_id, name) VALUES (%s, 'x_conflict')",
            [operative],
        )

        lines = self._install_operative("x_operative")

        self.assertEqual(self._module("x_operative")[0], "uninstalled")
        self.assertEqual(self._module("x_operative_dep")[0], "uninstalled")
        self.assertIn("could not be marked", lines[0])

    def test_operative_module_report_names_only_its_modules(self):
        self._create_journal_snapshot()
        self._create_module("x_already_to_install", state="to install", version=None)
        self._create_module("x_operative", state="uninstalled", version=None)

        lines = self._install_operative("x_operative")

        self.assertIn("x_operative", lines[0])
        self.assertNotIn("x_already_to_install", lines[0])

    def test_upgrade_states_are_reset_but_base(self):
        self._create_module("x_from_upgrade_service", state="to upgrade")
        self.env.cr.execute("SELECT state FROM ir_module_module WHERE name = 'base'")
        (base_state,) = self.env.cr.fetchone()

        _common.reset_upgrade_states(self.env.cr)

        self.assertEqual(self._module("x_from_upgrade_service")[0], "installed")
        self.assertEqual(self._module("base")[0], base_state)

    def _retire(self, without_successor):
        self.env.flush_all()
        with patch.object(_common, "MODULES_WITHOUT_SUCCESSOR", without_successor):
            _load_retire_script().migrate(self.env.cr, "17.0.0.0.0")
        self.env.invalidate_all()

    def test_module_without_successor_is_retired(self):
        self._create_module("x_root", state="to upgrade", version="16.0.0.0.4")

        self._retire(("x_root",))

        self.assertEqual(self._module("x_root")[0], "to remove")

    def test_module_without_successor_is_kept_while_something_depends_on_it(self):
        """No cascade: a dependant out of the addons path would lose its tables."""
        self._create_module("x_root", state="to upgrade", version="16.0.0.0.4")
        child = self._create_module("x_child", state="installed")
        self._depends(child, "x_root")

        self._retire(("x_root",))

        self.assertEqual(self._module("x_root")[0], "to upgrade")
        self.assertEqual(self._module("x_child")[0], "installed")

    def test_modules_without_successor_are_retired_together(self):
        self._create_module("x_fiscal")
        inspector = self._create_module("x_fiscal_inspector")
        self._depends(inspector, "x_fiscal")

        self._retire(("x_fiscal", "x_fiscal_inspector"))

        self.assertEqual(self._module("x_fiscal")[0], "to remove")
        self.assertEqual(self._module("x_fiscal_inspector")[0], "to remove")

    def test_kept_module_keeps_what_it_depends_on(self):
        """A client module on the inspector keeps the inspector, and the inspector its base."""
        self._create_module("x_fiscal")
        inspector = self._create_module("x_fiscal_inspector")
        self._depends(inspector, "x_fiscal")
        client = self._create_module("x_client_inspector_report")
        self._depends(client, "x_fiscal_inspector")
        self._create_module("x_groups_chatter")

        self._retire(("x_fiscal", "x_fiscal_inspector", "x_groups_chatter"))

        self.assertEqual(self._module("x_fiscal")[0], "installed")
        self.assertEqual(self._module("x_fiscal_inspector")[0], "installed")
        self.assertEqual(self._module("x_client_inspector_report")[0], "installed")
        self.assertEqual(self._module("x_groups_chatter")[0], "to remove")

    def test_retire_script_needs_nothing_on_a_database_without_them(self):
        self.env.flush_all()
        with patch.object(_common, "report") as report:
            _load_retire_script().migrate(self.env.cr, "19.0.1.0.2")
        report.assert_not_called()

    def test_highest_version_is_compared_as_a_version(self):
        self.assertEqual(
            _common.highest_version(["17.0.1.0.9", None, "17.0.1.0.10", "16.0.4.17.19"]),
            "17.0.1.0.10",
        )

    def _create_receipt_snapshot(self, receipts):
        self.env.cr.execute("SELECT to_regclass(%s)", [_common.POS_RECEIPT_SNAPSHOT])
        if self.env.cr.fetchone()[0]:
            self.skipTest("this database already has the POS receipt snapshot")
        self.env.cr.execute(
            'CREATE TABLE "%s" (id integer, to_receipt boolean)' % _common.POS_RECEIPT_SNAPSHOT
        )
        for index, to_receipt in enumerate(receipts):
            self.env.cr.execute(
                'INSERT INTO "%s" VALUES (%%s, %%s)' % _common.POS_RECEIPT_SNAPSHOT,
                [index, to_receipt],
            )

    def test_pos_receipts_waiting_for_their_module_are_reported(self):
        self._create_receipt_snapshot([True, True, False])
        self._create_module("x_operative_pos", state="uninstalled", version=None)

        lines = _common._operative_pos_notice(self.env, module="x_operative_pos")

        self.assertEqual(len(lines), 1)
        self.assertIn("2 v17 POS receipts", lines[0])

    def test_pos_receipts_are_not_reported_once_their_module_is_coming(self):
        self._create_receipt_snapshot([True])
        self._create_module("x_operative_pos", state="to install", version=None)

        self.assertEqual(_common._operative_pos_notice(self.env, module="x_operative_pos"), [])

    def _load_pre_upgrade_script(self):
        return _load_script(_PRE_UPGRADE_SCRIPT, "l10n_ve_base_pre_10_operative")

    def test_pre_upgrade_script_leaves_other_databases_alone(self):
        script = self._load_pre_upgrade_script()
        with patch.object(_common, "legacy_modules", return_value={}), \
                patch.object(_common, "convert") as convert, \
                patch.object(script, "config", {"update": {}}):
            script.migrate(self.env.cr, "19.0.1.0")
        convert.assert_not_called()

    def test_pre_upgrade_script_needs_an_update_of_base(self):
        """With -u <module> the successors would load on their v17 schema without an upgrade."""
        script = self._load_pre_upgrade_script()
        with patch.object(_common, "legacy_modules", return_value={"x_legacy": "17.0.1.0.5"}), \
                patch.object(_common, "convert") as convert, \
                patch.object(script, "config", {"update": {"l10n_ve_base": True}}), \
                self.assertRaises(UserError):
            script.migrate(self.env.cr, "19.0.1.0")
        convert.assert_not_called()

    def test_pre_upgrade_script_converts_on_an_update_of_base(self):
        script = self._load_pre_upgrade_script()
        with patch.object(_common, "legacy_modules", return_value={"x_legacy": "17.0.1.0.5"}), \
                patch.object(_common, "convert") as convert, \
                patch.object(_common, "reset_upgrade_states") as reset, \
                patch.object(script, "config", {"update": {"base": True}}):
            script.migrate(self.env.cr, "19.0.1.0")
        convert.assert_called_once_with(self.env.cr)
        reset.assert_called_once_with(self.env.cr)

    def test_pre_init_hook_lets_other_databases_install(self):
        with patch.object(_common, "legacy_modules", return_value={}), \
                patch.object(_common, "convert") as convert:
            hooks.pre_init_hook(self.env)
        convert.assert_not_called()

    def test_pre_init_hook_converts_saves_and_stops(self):
        """Second hit of the hook in the same process (REEXEC_GUARD_ENV already set, see
        test_pre_init_hook_converts_commits_and_reexecutes below): the conversion did not stick,
        so this falls back to a UserError instead of looping forever.

        Must patch REEXEC_GUARD_ENV itself, not just mock the conversion: without it, this test
        depends on whatever is already in os.environ for this process (unset in an isolated test
        run, so it would actually call the real os.execv branch below and replace the whole test
        process mid-suite, silently skipping every test that was still queued to run after it)."""
        with patch.object(_common, "legacy_modules", return_value={"x_legacy": "17.0.1.0.5"}), \
                patch.object(_common, "convert") as convert, \
                patch.object(self.env.cr, "commit") as commit, \
                patch.dict(os.environ, {hooks.REEXEC_GUARD_ENV: "1"}), \
                self.assertRaises(UserError) as error:
            hooks.pre_init_hook(self.env)
        convert.assert_called_once_with(self.env.cr)
        commit.assert_called_once()
        self.assertIn("-u all", str(error.exception))

    def test_pre_init_hook_converts_commits_and_reexecutes(self):
        """First hit of the hook in a process (no REEXEC_GUARD_ENV yet): converts, commits, and
        re-executes the current process in place instead of raising -- see hooks.py's own
        docstring for why (Odoo.sh's "Test the upgrade" never lets a second real run happen)."""
        with patch.object(_common, "legacy_modules", return_value={"x_legacy": "17.0.1.0.5"}), \
                patch.object(_common, "convert") as convert, \
                patch.object(self.env.cr, "commit") as commit, \
                patch.dict(os.environ, {}, clear=False), \
                patch.object(hooks.os, "execv") as execv:
            os.environ.pop(hooks.REEXEC_GUARD_ENV, None)
            hooks.pre_init_hook(self.env)
            # Must read this while the patch.dict context is still open: it restores os.environ
            # to its pre-test contents on exit, which would make this pass even if the guard was
            # never actually set.
            self.assertEqual(os.environ.get(hooks.REEXEC_GUARD_ENV), "1")
        convert.assert_called_once_with(self.env.cr)
        commit.assert_called_once()
        execv.assert_called_once()
