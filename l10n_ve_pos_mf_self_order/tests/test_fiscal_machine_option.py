from lxml import etree

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "l10n_ve_pos_mf_self_order")
class TestFiscalMachineOption(TransactionCase):
    """``access_button_mf`` (tarea 86801): en la caja el botón de la máquina
    fiscal se muestra siempre; en el kiosco decide si se imprime la factura."""

    def _config(self, mode):
        return self.env["pos.config"].create(
            {"name": "Caja MF", "payment_method_ids": False, "self_ordering_mode": mode}
        )

    def test_kiosk_can_turn_it_off(self):
        config = self._config("kiosk")
        self.assertTrue(config.access_button_mf)
        config.access_button_mf = False
        config.name = "Kiosco sin MF"
        self.env.flush_all()
        self.assertFalse(config.access_button_mf)

    def test_kiosk_turned_into_register_shows_the_button(self):
        config = self._config("kiosk")
        config.access_button_mf = False
        config.self_ordering_mode = "nothing"
        self.assertTrue(config.access_button_mf)

    def test_option_only_in_the_kiosk_form(self):
        settings = self.env["res.config.settings"].get_view(view_type="form")["arch"]
        self.assertNotIn("access_button_mf", settings)
        self.assertNotIn("message_in_head", settings)
        form = etree.fromstring(
            self.env["pos.config"].get_view(
                self.env.ref("point_of_sale.pos_config_view_form").id, "form"
            )["arch"]
        )
        [setting] = form.xpath("//setting[.//field[@name='access_button_mf']]")
        self.assertEqual(setting.get("invisible"), "self_ordering_mode != 'kiosk'")
