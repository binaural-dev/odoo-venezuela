import importlib.util
import unicodedata
from pathlib import Path

from odoo.tests import TransactionCase, tagged

MIGRATION = Path(__file__).parents[1] / "migrations" / "19.0.1.3.1" / "pre-migration.py"

CARACAS_PARISHES = {
    "altagracia",
    "antimano",
    "caricuao",
    "catedral",
    "coche",
    "el junquito",
    "el paraiso",
    "el recreo",
    "el valle",
    "candelaria",
    "la pastora",
    "la vega",
    "macarao",
    "san agustin",
    "san bernardino",
    "san jose",
    "san juan",
    "san pedro",
    "santa rosalia",
    "santa teresa",
    "sucre",
    "23 de enero",
}


def _normalize(name):
    decomposed = unicodedata.normalize("NFD", name.lower())
    return "".join(char for char in decomposed if unicodedata.category(char) != "Mn").strip()


def _load_migration():
    spec = importlib.util.spec_from_file_location("l10n_ve_location_pre_migration_1_3_1", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@tagged("post_install", "-at_install", "l10n_ve_location")
class TestResCountryParishData(TransactionCase):
    """Los datos maestros ubican cada parroquia en su municipio."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.libertador = cls.env.ref("l10n_ve_location.res_country_municipality_1")
        cls.trujillo = cls.env.ref("l10n_ve_location.res_country_municipality_289")
        cls.sucre_trujillo = cls.env.ref("l10n_ve_location.res_country_municipality_288")

    def _parish(self, number):
        return self.env.ref(f"l10n_ve_location.res_country_parish_{number}")

    def test_libertador_has_exactly_the_caracas_parishes(self):
        parishes = self.env["res.country.parish"].search([("municipality_id", "=", self.libertador.id)])
        names = {_normalize(name) for name in parishes.mapped("name")}
        self.assertEqual(names, CARACAS_PARISHES)
        self.assertEqual(len(parishes), 22)

    def test_parishes_wrongly_in_other_municipalities_belong_to_libertador(self):
        for number in (673, 674, 675, 676, 677):
            self.assertEqual(self._parish(number).municipality_id, self.libertador, number)

    def test_trujillo_parishes_are_not_in_libertador(self):
        for number in (652, 653, 654, 655):
            parish = self._parish(number)
            self.assertNotEqual(parish.municipality_id, self.libertador, number)
            self.assertEqual(parish.municipality_id, self.trujillo, number)

    def test_valmore_rodriguez_belongs_to_sucre_trujillo(self):
        """Valmore Rodríguez is a parish of the Sucre municipality (seat Sabana de Mendoza)."""
        parish = self._parish(651)
        self.assertEqual(parish.municipality_id, self.sucre_trujillo)
        self.assertNotIn(parish.municipality_id, self.libertador | self.trujillo)

    def test_twenty_three_de_enero_exists_in_libertador(self):
        parish = self.env["res.country.parish"].search(
            [("municipality_id", "=", self.libertador.id), ("name", "=", "23 de Enero")]
        )
        self.assertEqual(len(parish), 1)

    def test_leoncio_martinez_spelling(self):
        self.assertEqual(self._parish(20).name, "Leoncio Martínez")

    def test_referenced_parish_keeps_its_id(self):
        """Reassigning must not recreate the record, so partners keep their parish."""
        parish = self._parish(673)
        partner = self.env["res.partner"].create({"name": "Parish Partner", "parish_id": parish.id})
        self.assertEqual(partner.parish_id.id, parish.id)
        self.assertEqual(partner.parish_id.municipality_id, self.libertador)


@tagged("post_install", "-at_install", "l10n_ve_location")
class TestMigrationParroquias(TransactionCase):
    """La pre-migración alinea el municipio del contacto con el de su parroquia reubicada."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.migration = _load_migration()
        cls.libertador = cls.env.ref("l10n_ve_location.res_country_municipality_1")
        cls.alto_orinoco = cls.env.ref("l10n_ve_location.res_country_municipality_2")
        cls.trujillo = cls.env.ref("l10n_ve_location.res_country_municipality_289")

    def _partner(self, parish, municipality, state=None, city=None):
        values = {"name": f"P {parish.name}", "parish_id": parish.id, "municipality": municipality.id}
        if state:
            values.update(state_id=state.id, country_id=state.country_id.id)
        if city:
            values["city_id"] = city.id
        return self.env["res.partner"].create(values)

    def _state(self, number):
        return self.env.ref(f"l10n_ve_location.res_country_state_{number}")

    def _city(self, state_number):
        state = self._state(state_number)
        return self.env["res.country.city"].create(
            {"name": f"Parish Fix City {state_number}", "state_id": state.id, "country_id": state.country_id.id}
        )

    def _run(self):
        self.env.flush_all()
        self.migration.migrate(self.env.cr, "19.0.1.3.0")
        self.env.invalidate_all()

    def test_partner_with_old_municipality_is_realigned(self):
        parish = self.env.ref("l10n_ve_location.res_country_parish_673")
        partner = self._partner(parish, self.alto_orinoco)
        self._run()
        self.assertEqual(partner.municipality, self.libertador)
        self.assertEqual(partner.parish_id, parish)

    def test_trujillo_parish_partner_is_realigned(self):
        parish = self.env.ref("l10n_ve_location.res_country_parish_655")
        partner = self._partner(parish, self.libertador)
        self._run()
        self.assertEqual(partner.municipality, self.trujillo)

    def test_valmore_rodriguez_partner_is_realigned_to_sucre(self):
        parish = self.env.ref("l10n_ve_location.res_country_parish_651")
        partner = self._partner(parish, self.libertador)
        self._run()
        self.assertEqual(partner.municipality, self.env.ref("l10n_ve_location.res_country_municipality_288"))

    def test_partner_with_other_municipality_is_untouched(self):
        parish = self.env.ref("l10n_ve_location.res_country_parish_674")
        other = self.env.ref("l10n_ve_location.res_country_municipality_289")
        partner = self._partner(parish, other)
        self._run()
        self.assertEqual(partner.municipality, other)

    def test_partner_already_correct_is_untouched(self):
        parish = self.env.ref("l10n_ve_location.res_country_parish_664")
        partner = self._partner(parish, self.libertador)
        self._run()
        self.assertEqual(partner.municipality, self.libertador)

    def test_migration_is_idempotent(self):
        parish = self.env.ref("l10n_ve_location.res_country_parish_675")
        partner = self._partner(parish, self.alto_orinoco, self._state(2))
        self._run()
        self._run()
        self.assertEqual(partner.municipality, self.libertador)
        self.assertEqual(partner.state_id, self._state(1))

    def test_state_follows_parish_moved_to_libertador(self):
        """Amazonas (old state of Alto Orinoco) -> Distrito Capital."""
        parish = self.env.ref("l10n_ve_location.res_country_parish_673")
        partner = self._partner(parish, self.alto_orinoco, self._state(2))
        self._run()
        self.assertEqual(partner.municipality, self.libertador)
        self.assertEqual(partner.state_id, self._state(1))

    def test_state_follows_parish_when_city_is_of_the_new_state(self):
        """Distrito Capital -> Trujillo only when the city confirms the partner is in Trujillo."""
        parish = self.env.ref("l10n_ve_location.res_country_parish_652")
        partner = self._partner(parish, self.libertador, self._state(1), self._city(21))
        self._run()
        self.assertEqual(partner.municipality, self.trujillo)
        self.assertEqual(partner.state_id, self._state(21))

    def test_caracas_partner_with_trujillo_parish_is_untouched(self):
        """A Caracas partner that took «Matriz» from the wrong Libertador list stays in Caracas."""
        caracas_state = self._state(1)
        city = self._city(1)
        parish = self.env.ref("l10n_ve_location.res_country_parish_652")
        partner = self._partner(parish, self.libertador, caracas_state, city)
        with self.assertLogs(self.migration._logger, level="WARNING"):
            self._run()
        self.assertEqual(partner.municipality, self.libertador)
        self.assertEqual(partner.state_id, caracas_state)
        self.assertEqual(partner.city_id, city)
        self.assertEqual(partner.parish_id, parish)

    def test_city_of_a_third_state_is_untouched(self):
        parish = self.env.ref("l10n_ve_location.res_country_parish_673")
        amazonas = self._state(2)
        partner = self._partner(parish, self.alto_orinoco, amazonas, self._city(15))
        self._run()
        self.assertEqual(partner.municipality, self.alto_orinoco)
        self.assertEqual(partner.state_id, amazonas)

    def test_state_kept_when_municipality_was_changed_by_hand(self):
        parish = self.env.ref("l10n_ve_location.res_country_parish_674")
        partner = self._partner(parish, self.trujillo, self._state(21))
        self._run()
        self.assertEqual(partner.municipality, self.trujillo)
        self.assertEqual(partner.state_id, self._state(21))

    def test_state_kept_when_it_is_not_the_old_one(self):
        parish = self.env.ref("l10n_ve_location.res_country_parish_673")
        other_state = self._state(15)
        partner = self._partner(parish, self.alto_orinoco, other_state)
        self._run()
        self.assertEqual(partner.municipality, self.libertador)
        self.assertEqual(partner.state_id, other_state)

    def test_city_of_the_old_state_keeps_location_and_is_reported(self):
        """City of the old state: the parish is what is wrong, so nothing changes and it is counted."""
        amazonas = self._state(2)
        city = self._city(2)
        parish = self.env.ref("l10n_ve_location.res_country_parish_673")
        partner = self._partner(parish, self.alto_orinoco, amazonas, city)
        self.env.flush_all()
        result = self.migration.align_partner_location(self.env.cr)
        self.env.invalidate_all()
        self.assertEqual(partner.municipality, self.alto_orinoco)
        self.assertEqual(partner.state_id, amazonas)
        self.assertEqual(partner.city_id, city)
        self.assertEqual(result["skipped"], 1)
        self.assertEqual(result["municipality"], 0)
        self.assertEqual(result["state"], 0)
