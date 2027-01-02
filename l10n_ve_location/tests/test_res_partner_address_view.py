from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "l10n_ve_location")
class TestResPartnerAddressView(TransactionCase):
    """
    base_address_extended inherits the same contact form and adds its own hidden city_id. With equal
    priorities the view id decides which one is applied first: the one of Odoo in a new database,
    the localization in a database upgraded from 19. The contact addresses look the same in both.

    The form is read through the model, as the client gets it: res.partner reorders the address
    fields following the country of the company after the inherited views are combined.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_ve = cls.env["res.company"].create(
            {"name": "Compañía de Venezuela", "country_id": cls.env.ref("base.ve").id}
        )

    def _get_contact_address(self, odoo_view_first):
        view = self.env.ref("l10n_ve_location.view_form_res_partner_inherited")
        odoo_view = self.env.ref("base_address_extended.address_street_extended_city_form")
        odoo_view.priority = view.priority + (-1 if odoo_view_first else 1)
        self.env.flush_all()
        arch, _view = self.env["res.partner"].with_company(self.company_ve)._get_view(
            self.env.ref("base.view_partner_form").id, "form"
        )
        return arch.xpath(
            "//page[@name='contact_addresses']/field[@name='child_ids']/form//div[@name='div_address']"
        )[0]

    def _get_visible_fields(self, address):
        hidden = ("1", "not country_enforce_cities")
        return [
            field
            for field in address.iter("field")
            if field.get("invisible") not in hidden
            and not any(node.get("invisible") in hidden for node in field.iterancestors())
        ]

    def test_contact_address_order(self):
        for odoo_view_first in (True, False):
            with self.subTest(odoo_view_first=odoo_view_first):
                fields = self._get_visible_fields(self._get_contact_address(odoo_view_first))
                self.assertEqual(
                    [field.get("name") for field in fields],
                    [
                        "street",
                        "street2",
                        "state_id",
                        "municipality",
                        "parish_id",
                        "city_id",
                        "zone_id",
                        "zip",
                        "country_id",
                    ],
                )

    def test_visible_city_is_the_one_of_the_state_and_required(self):
        for odoo_view_first in (True, False):
            with self.subTest(odoo_view_first=odoo_view_first):
                fields = self._get_visible_fields(self._get_contact_address(odoo_view_first))
                city = next(field for field in fields if field.get("name") == "city_id")
                self.assertEqual(city.get("domain"), "[('state_id', '=', state_id)]")
                self.assertEqual(city.get("class"), "o_address_state")
                self.assertIn("type not in ['contact']", city.get("required"))
