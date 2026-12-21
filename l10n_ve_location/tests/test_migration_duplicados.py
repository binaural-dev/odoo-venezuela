import importlib.util
from pathlib import Path

from odoo.tests import TransactionCase, tagged

MIGRATION = Path(__file__).parents[1] / "migrations" / "19.0.1.3.0" / "pre-migration.py"


def _load_migration():
    spec = importlib.util.spec_from_file_location("l10n_ve_location_pre_migration", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@tagged("post_install", "-at_install", "l10n_ve_location")
class TestMigrationDuplicados(TransactionCase):
    """La pre-migración une ciudades y estados repetidos y mueve sus referencias."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.migration = _load_migration()
        cls.country = cls.env.ref("base.ve")
        cls.lara = cls.env.ref("l10n_ve_location.res_country_state_13", raise_if_not_found=False)
        cls.lara = cls.lara or cls.env["res.country.state"].search(
            [("country_id", "=", cls.country.id), ("name", "=", "Lara")], limit=1
        )

    def _raw_city(self, name, state):
        """La validación nueva impide crear repetidos: se inserta directo, como en producción."""
        self.env.cr.execute(
            "INSERT INTO res_city (name, country_id, state_id, create_date, write_date) "
            "VALUES (jsonb_build_object('en_US', %s::text), %s, %s, now(), now()) RETURNING id",
            (name, self.country.id, state.id),
        )
        city_id = self.env.cr.fetchone()[0]
        self.env.invalidate_all()
        return self.env["res.city"].browse(city_id)

    def _raw_state(self, name, code):
        return self.env["res.country.state"].with_context(install_mode=True).create(
            {"name": name, "code": code, "country_id": self.country.id}
        )

    def _partner(self, city):
        return self.env["res.partner"].create({"name": f"P {city.name}", "city_id": city.id})

    def _run(self):
        self.env.flush_all()
        self.migration.migrate(self.env.cr, "19.0.1.2.1")
        self.env.invalidate_all()

    def test_cities_with_case_and_punctuation_are_merged(self):
        main = self._raw_city("Zz Caracas", self.lara)
        partner_main = self._partner(main)
        dup_upper = self._raw_city("ZZ CARACAS", self.lara)
        dup_dot = self._raw_city("Zz Caracas.", self.lara)
        partners = self._partner(dup_upper) | self._partner(dup_dot)
        other = self._raw_city("Zz Otra Ciudad", self.lara)
        self._run()
        self.assertTrue(main.exists())
        self.assertFalse(dup_upper.exists() or dup_dot.exists())
        self.assertTrue(other.exists())
        self.assertEqual((partners | partner_main).city_id, main)
        self.assertEqual((partners | partner_main).mapped("city"), ["Zz Caracas"] * 3)

    def test_most_used_city_is_kept(self):
        low = self._raw_city("Zz Mérida", self.lara)
        high = self._raw_city("ZZ MERIDA", self.lara)
        self._partner(high)
        self._partner(high)
        self._partner(low)
        self._run()
        self.assertTrue(high.exists())
        self.assertFalse(low.exists())

    def test_states_are_merged_and_cities_follow(self):
        extra = self._raw_state("Lara", "3001")
        extra2 = self._raw_state("LARA", "Lara (VE)")
        city_main = self._raw_city("Zz Cabudare", self.lara)
        city_extra = self._raw_city("Zz Cabudare", extra)
        city_extra2 = self._raw_city("ZZ CABUDARE.", extra2)
        city_only_extra = self._raw_city("Zz Solo En Extra", extra)
        partner = self._partner(city_extra2)
        partner.state_id = extra2
        self._run()
        self.assertTrue(self.lara.exists())
        self.assertFalse(extra.exists() or extra2.exists())
        # Se conserva la más usada (la del contacto), y queda en el estado de la localización.
        self.assertTrue(city_extra2.exists())
        self.assertFalse(city_main.exists() or city_extra.exists())
        self.assertEqual(city_extra2.state_id, self.lara)
        self.assertEqual(city_only_extra.state_id, self.lara)
        self.assertEqual(partner.city_id, city_extra2)
        self.assertEqual(partner.state_id, self.lara)

    def test_localization_state_is_kept_and_plain_duplicate_removed(self):
        self.assertTrue(self.env["ir.model.data"].search([("model", "=", "res.country.state"), ("res_id", "=", self.lara.id)]))
        duplicate = self._raw_state("Lara", "3002")
        self._run()
        self.assertTrue(self.lara.exists())
        self.assertFalse(duplicate.exists())

    def test_duplicate_with_own_xmlid_is_never_deleted(self):
        duplicate = self._raw_state("LARA", "3003")
        self.env["ir.model.data"].create(
            {"module": "zz_other", "name": "state_lara_other", "model": "res.country.state", "res_id": duplicate.id}
        )
        self._run()
        self.assertTrue(self.lara.exists())
        self.assertTrue(duplicate.exists())

    def test_many2many_conflict_is_resolved(self):
        """Un municipio vinculado al estado repetido y al conservado: el par choca al mover."""
        extra = self._raw_state("Lara", "3004")
        municipality = self.env["res.country.municipality"].create(
            {"name": "ZZ MUNICIPIO", "code": "ZZM", "country_id": self.country.id, "state_id": [(6, 0, [extra.id])]}
        )
        field = municipality._fields["state_id"]
        self.env.flush_all()
        self.env.cr.execute(
            f"INSERT INTO {field.relation} ({field.column1}, {field.column2}) VALUES (%s, %s)",
            (municipality.id, self.lara.id),
        )
        self._run()
        self.assertFalse(extra.exists())
        self.assertEqual(municipality.state_id, self.lara)

    def test_migration_is_idempotent(self):
        self._raw_city("Zz Caracas", self.lara)
        self._raw_city("ZZ CARACAS", self.lara)
        self._run()
        self._run()
        self.assertEqual(
            self.env["res.city"].search_count([("name", "ilike", "zz caracas")]), 1
        )
