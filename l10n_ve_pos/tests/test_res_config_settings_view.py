from lxml import etree

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "l10n_ve_pos")
class TestResConfigSettingsView(TransactionCase):
    """Ajustes del PdV en dos bloques (tarea 86801): los de la compañía y los de
    la caja seleccionada. Un ajuste en el bloque equivocado hace creer que
    cambia una sola caja cuando cambia todas, o al revés."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.settings = cls.env["res.config.settings"]
        cls.arch = etree.fromstring(cls.settings.get_view(view_type="form")["arch"])

    def _owners(self, block):
        """``{campo: de quién es}`` de los ajustes del bloque, incluidos los que
        agregan otros módulos instalados."""
        names = self.arch.xpath("//block[@name='%s']//field/@name" % block)
        return {
            name: self.settings._fields[name].related.split(".")[0]
            for name in names
            if self.settings._fields[name].related
        }

    def test_company_block_only_has_company_settings(self):
        owners = self._owners("l10n_ve_pos_block")
        self.assertEqual(owners.get("pos_use_cross_moves"), "company_id")
        self.assertEqual(owners.get("amount_to_zero"), "company_id")
        self.assertEqual({n: o for n, o in owners.items() if o != "company_id"}, {})

    def test_config_block_hidden_without_settings(self):
        """El selector de caja no se muestra si ningún ajuste depende de él."""
        block = "//block[@name='l10n_ve_pos_config_block']"
        base = etree.fromstring(self.env.ref("l10n_ve_pos.res_config_settings_l10n_ve_pos").arch)
        self.assertTrue(base.xpath(block))
        owners = self._owners("l10n_ve_pos_config_block")
        owners.pop("pos_search_cne", None)
        self.assertEqual(bool(self.arch.xpath(block)), bool(owners))

    def test_config_block_only_has_settings_of_the_selected_pos(self):
        owners = self._owners("l10n_ve_pos_config_block")
        # Oculto: solo es el punto de anclaje de otros módulos.
        owners.pop("pos_search_cne", None)
        self.assertEqual({n: o for n, o in owners.items() if o != "pos_config_id"}, {})
