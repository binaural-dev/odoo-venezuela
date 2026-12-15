import importlib.util
import os

from odoo.tests import TransactionCase, tagged

_SCRIPT = os.path.join(
    os.path.dirname(os.path.dirname(__file__)),
    "migrations",
    "19.0.1.32.6",
    "pre-10-absorb_pos_orden_cuadrada.py",
)
_ABSORBED = "binaural_pos_orden_cuadrada"


def _load_script():
    """The migrations/<version>/ folders are not packages: load from the path."""
    spec = importlib.util.spec_from_file_location("absorb_pos_orden_cuadrada", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@tagged("post_install", "-at_install", "bin", "l10n_ve_pos")
class TestMigrationPosOrdenCuadrada(TransactionCase):
    """19.0.1.32.6 absorbs binaural_pos_orden_cuadrada."""

    def _external_ids(self, module):
        self.env.flush_all()
        self.env.cr.execute(
            "SELECT name, res_id FROM ir_model_data WHERE module = %s", [module]
        )
        return dict(self.env.cr.fetchall())

    def _install_old_module(self):
        """Leave the database as if the old module, without code, were installed."""
        self.env["ir.module.module"].search([("name", "=", _ABSORBED)]).unlink()
        # create() also adds the external id base.module_<name>.
        self.env["ir.module.module"].create({"name": _ABSORBED, "state": "installed"})
        self.field = self.env["ir.model.fields"]._get("pos.config", "require_zero_change")
        self.view = self.env["ir.ui.view"].create(
            {
                "name": "old orden cuadrada settings",
                "model": "res.config.settings",
                "inherit_id": self.env.ref("point_of_sale.res_config_settings_view_form").id,
                "arch": "<data/>",
            }
        )
        self.env["ir.model.data"].create(
            [
                {
                    "module": _ABSORBED,
                    "name": "field_pos_config__require_zero_change",
                    "model": "ir.model.fields",
                    "res_id": self.field.id,
                },
                {
                    "module": _ABSORBED,
                    "name": "res_config_settings_view_form",
                    "model": "ir.ui.view",
                    "res_id": self.view.id,
                },
            ]
        )
        self.env.flush_all()

    def test_old_module_is_absorbed(self):
        """The module disappears and l10n_ve_pos owns what it had, without duplicates."""
        self._install_old_module()

        _load_script().migrate(self.env.cr, "19.0.1.32.4")
        self.env.invalidate_all()

        self.assertFalse(self.env["ir.module.module"].search([("name", "=", _ABSORBED)]))
        self.assertFalse(self._external_ids(_ABSORBED))
        self.assertNotIn(f"module_{_ABSORBED}", self._external_ids("base"))
        owned = self._external_ids("l10n_ve_pos")
        self.assertEqual(owned["field_pos_config__require_zero_change"], self.field.id)
        self.assertEqual(owned["res_config_settings_view_form"], self.view.id)

    def test_database_without_the_old_module(self):
        """Nothing changes in a database that never had the module."""
        self.env["ir.module.module"].search([("name", "=", _ABSORBED)]).unlink()
        before = self._external_ids("l10n_ve_pos")
        _load_script().migrate(self.env.cr, "19.0.1.32.4")
        self.assertEqual(self._external_ids("l10n_ve_pos"), before)
