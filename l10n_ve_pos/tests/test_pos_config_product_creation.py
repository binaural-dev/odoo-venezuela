from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "l10n_ve_pos")
class TestPosConfigProductCreation(TransactionCase):
    """TA-85594: "Allow product creation" (``allow_product_creation_in_pos``)
    decides whether the PoS shows the option to create products."""

    def test_new_company_does_not_allow_product_creation(self):
        # Off by default: a company creates products only if it is enabled.
        company = self.env["res.company"].create({"name": "Compañía creación"})
        self.assertFalse(company.pos_allow_product_creation)

    def test_settings_apply_to_every_register_of_the_company(self):
        """The settings of the company reach all its registers, whichever one is
        selected in Settings, and no register of another company."""
        settings = {
            "allow_product_creation_in_pos": "pos_allow_product_creation",
            "amount_to_zero": "pos_amount_to_zero",
            "sell_kit_from_another_store": "pos_sell_kit_from_another_store",
            "activate_barcode_strict_mode": "pos_activate_barcode_strict_mode",
        }
        self.env.company.write(dict.fromkeys(settings.values(), False))
        # Without payment methods: two registers cannot share the default cash one.
        configs = self.env["pos.config"].create(
            [{"name": name, "payment_method_ids": False} for name in ("Caja 1", "Caja 2")]
        )
        other = self.env["res.company"].create({"name": "Otra compañía"})
        other_config = self.env["pos.config"].new({"company_id": other.id})

        self.env["res.config.settings"].create(
            {"pos_config_id": configs[0].id, **dict.fromkeys(settings, True)}
        )

        for name in settings:
            self.assertEqual(configs.mapped(name), [True, True], name)
            self.assertFalse(other_config[name], name)

    def test_new_config_does_not_allow_product_creation(self):
        # Off by default: a register creates products only if it is enabled.
        config = self.env["pos.config"].create({"name": "Caja creación"})
        self.assertFalse(config.allow_product_creation_in_pos)

    def test_settings_write_the_config(self):
        config = self.env["pos.config"].create({"name": "Caja ajustes"})
        self.env["res.config.settings"].create(
            {
                "pos_config_id": config.id,
                "allow_product_creation_in_pos": True,
            }
        )
        self.assertTrue(config.allow_product_creation_in_pos)

    def test_field_in_settings_view(self):
        arch = self.env.ref("l10n_ve_pos.res_config_settings_l10n_ve_pos").arch_db
        self.assertIn("allow_product_creation_in_pos", arch)
