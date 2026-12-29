from unittest.mock import patch

from odoo.tests import TransactionCase, tagged

from odoo.addons.point_of_sale.models.pos_load_mixin import PosLoadMixin


@tagged("post_install", "-at_install", "bin", "l10n_ve_pos")
class TestPosRequireZeroChange(TransactionCase):
    """Option to validate only with zero change: configuration and frontend data loading."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Journal = cls.env["account.journal"]
        cls.config = cls.env["pos.config"].create(
            {
                "name": "Orden Cuadrada POS",
                "journal_id": Journal.create(
                    {"name": "Orden Cuadrada Journal", "code": "OCJ", "type": "general"}
                ).id,
                "invoice_journal_id": Journal.create(
                    {"name": "Orden Cuadrada Invoices", "code": "OCI", "type": "sale"}
                ).id,
                "payment_method_ids": [
                    (0, 0, {"name": "Orden Cuadrada Cash", "is_cash_count": True})
                ],
            }
        )

    def test_require_zero_change_defaults_false(self):
        """Checks that require_zero_change is disabled by default on new POS configs."""
        self.assertFalse(self.config.require_zero_change)

    def test_res_config_settings_updates_pos_config(self):
        """Checks that toggling pos_require_zero_change in settings updates pos.config cleanly."""
        with self.assertNoLogs("odoo.addons.point_of_sale.models.res_config_settings", "WARNING"):
            settings = self.env["res.config.settings"].create(
                {"pos_config_id": self.config.id, "pos_require_zero_change": True}
            )
            settings.execute()
        self.assertTrue(self.config.require_zero_change)

        with self.assertNoLogs("odoo.addons.point_of_sale.models.res_config_settings", "WARNING"):
            settings = self.env["res.config.settings"].create(
                {"pos_config_id": self.config.id, "pos_require_zero_change": False}
            )
            settings.execute()
        self.assertFalse(self.config.require_zero_change)

    def test_load_pos_data_fields_keeps_empty_core_list(self):
        """Checks that an empty core field list (meaning every field) is returned untouched."""
        with patch.object(PosLoadMixin, "_load_pos_data_fields", return_value=[]):
            fields_list = self.env["pos.config"]._load_pos_data_fields(self.config)
        self.assertEqual(fields_list, [])

    def test_load_pos_data_fields_appends_to_explicit_list(self):
        """Checks that require_zero_change is appended once to an explicit field list."""
        with patch.object(PosLoadMixin, "_load_pos_data_fields", return_value=["id", "name"]):
            fields_list = self.env["pos.config"]._load_pos_data_fields(self.config)
        self.assertEqual(fields_list[:2], ["id", "name"])
        self.assertEqual(fields_list.count("require_zero_change"), 1)

        with patch.object(
            PosLoadMixin, "_load_pos_data_fields", return_value=["id", "require_zero_change"]
        ):
            fields_list = self.env["pos.config"]._load_pos_data_fields(self.config)
        self.assertEqual(fields_list.count("require_zero_change"), 1)

    def test_load_pos_data_exposes_require_zero_change(self):
        """Checks that POS data loading returns require_zero_change with its current value."""
        self.config.require_zero_change = True
        loaded = self.env["pos.config"]._load_pos_data_read(self.config, self.config)
        self.assertEqual(len(loaded), 1)
        self.assertTrue(loaded[0]["require_zero_change"])

    def test_settings_view_includes_pos_require_zero_change(self):
        """Checks that the POS settings form view inherits cleanly and renders the new field."""
        view_info = self.env["res.config.settings"].get_view(
            view_id=self.env.ref("point_of_sale.res_config_settings_view_form").id
        )
        self.assertIn("pos_require_zero_change", view_info["arch"])
