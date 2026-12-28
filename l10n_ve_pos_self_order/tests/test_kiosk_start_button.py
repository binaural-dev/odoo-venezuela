from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "l10n_ve_pos_self_order")
class TestKioskStartButton(TransactionCase):
    """The start button of the kiosk is in the language of the kiosk (90238)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["res.lang"]._activate_lang("es_VE")
        cls.config = cls.env["pos.config"].create(
            {"name": "Kiosk Button", "self_ordering_mode": "kiosk"}
        )
        cls.link = cls.env["pos_self_order.custom_link"].search(
            [("url", "=", f"/pos-self/{cls.config.id}/products")]
        )

    def test_start_button_is_translated(self):
        self.assertEqual(self.link.with_context(lang="es_VE").name, "Ordenar ahora")
        self.assertEqual(self.link.with_context(lang="en_US").name, "Order Now")

    def test_a_name_set_by_the_user_is_kept(self):
        link = self.link.with_context(lang="es_VE")
        link.name = "Compre aquí"
        self.config.name = "Kiosk Renamed"
        self.assertEqual(link.name, "Compre aquí")
