from psycopg2 import IntegrityError

from odoo.exceptions import ValidationError
from odoo.tests import Form, TransactionCase, tagged
from odoo.tools import mute_logger


@tagged("post_install", "-at_install", "l10n_ve_location")
class TestResCountryCityConstraints(TransactionCase):
    """Odoo 19 ignores ``_sql_constraints``: the unique (name, country, state)
    of res.country.city must be a ``models.Constraint``."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.country = cls.env.ref("base.ve")
        states = cls.env["res.country.state"].search([("country_id", "=", cls.country.id)], limit=2)
        cls.state, cls.other_state = states[0], states[1]

    def _create_city(self, name="ZZ Ciudad", state=None):
        with Form(self.env["res.country.city"]) as form:
            form.country_id = self.country
            form.state_id = state or self.state
            form.name = name
        return form.save()

    def test_constraint_exists_in_database(self):
        self.env.cr.execute(
            "SELECT 1 FROM pg_constraint WHERE conrelid = 'res_country_city'::regclass "
            "AND contype = 'u' AND conname = 'res_country_city_name_uniq'"
        )
        self.assertTrue(self.env.cr.fetchone())

    def test_duplicate_city_in_same_state_is_rejected(self):
        self._create_city()
        with self.assertRaises(IntegrityError), mute_logger("odoo.sql_db"):
            self._create_city()

    def test_same_name_in_other_state_is_allowed(self):
        first = self._create_city()
        second = self._create_city(state=self.other_state)
        self.assertNotEqual(first, second)


@tagged("post_install", "-at_install", "l10n_ve_location")
class TestNormalizedDuplicates(TransactionCase):
    """Validación por nombre normalizado de ciudades y estados."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.country = cls.env.ref("base.ve")
        cls.state = cls.env["res.country.state"].search([("country_id", "=", cls.country.id)], limit=1)

    def _create_city(self, name):
        with Form(self.env["res.country.city"]) as form:
            form.country_id = self.country
            form.state_id = self.state
            form.name = name
        return form.save()

    def test_city_variants_are_rejected(self):
        self._create_city("Zz Barquisimeto")
        for variant in ("ZZ BARQUISIMETO", "zz barquisímeto", "Zz Barquisimeto.", "  zz   barquisimeto "):
            with self.subTest(variant=variant), self.assertRaises(ValidationError), mute_logger("odoo.sql_db"):
                self._create_city(variant)

    def test_city_name_create_quick_create_is_validated(self):
        self._create_city("Zz Cabudare")
        with self.assertRaises(ValidationError):
            self.env["res.country.city"].with_context(default_country_id=self.country.id, default_state_id=self.state.id).name_create("ZZ CABUDARE.")

    def test_same_normalized_name_in_other_state_is_allowed(self):
        self._create_city("Zz Cabudare")
        other = self.env["res.country.state"].search(
            [("country_id", "=", self.country.id), ("id", "!=", self.state.id)], limit=1
        )
        with Form(self.env["res.country.city"]) as form:
            form.country_id = self.country
            form.state_id = other
            form.name = "ZZ CABUDARE"
        self.assertTrue(form.save())

    def test_rename_into_duplicate_is_rejected(self):
        self._create_city("Zz Mérida")
        city = self._create_city("Zz Otra")
        with self.assertRaises(ValidationError):
            city.name = "ZZ MERIDA."

    def test_state_same_name_other_code_is_rejected(self):
        lara = self.env["res.country.state"].search([("country_id", "=", self.country.id), ("name", "=", "Lara")], limit=1)
        self.assertTrue(lara)
        for name in ("Lara", "LARA", "Lará", "Lara."):
            with self.subTest(name=name), self.assertRaises(ValidationError):
                self.env["res.country.state"].create({"name": name, "code": "ZZ1", "country_id": self.country.id})

    def test_state_same_name_other_country_is_allowed(self):
        other_country = self.env["res.country"].search([("id", "!=", self.country.id)], limit=1)
        self.assertTrue(
            self.env["res.country.state"].create({"name": "Lara", "code": "ZZ2", "country_id": other_country.id})
        )
