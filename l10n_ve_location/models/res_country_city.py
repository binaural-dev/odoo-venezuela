from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from ..utils import normalize_name


class ResCountryCityBinauralLocalizacion(models.Model):
    _name = "res.country.city"
    _rec_name = "name"
    _description = "City"

    _name_uniq = models.Constraint(
        "UNIQUE (name, country_id, state_id)",
        "You cannot register a city with the same name for the selected state and country",
    )

    country_id = fields.Many2one("res.country", string="Country", required=True)

    state_id = fields.Many2one("res.country.state", string="State", required=True)

    name = fields.Char(string="City", required=True)

    @api.constrains("name", "country_id", "state_id")
    def _check_name_normalized_unique(self):
        """El índice UNIQUE solo compara el texto exacto: aquí se comparan los
        nombres sin mayúsculas, acentos ni puntuación dentro del mismo estado y país."""
        for city in self:
            key = normalize_name(city.name)
            if not key:
                continue
            siblings = self.search(
                [
                    ("id", "!=", city.id),
                    ("country_id", "=", city.country_id.id),
                    ("state_id", "=", city.state_id.id),
                ]
            )
            duplicate = siblings.filtered(lambda other: normalize_name(other.name) == key)[:1]
            if duplicate:
                raise ValidationError(
                    _(
                        "The city '%(name)s' already exists as '%(existing)s' in the state "
                        "'%(state)s'. Use the existing city.",
                        name=city.name,
                        existing=duplicate.name,
                        state=city.state_id.display_name,
                    )
                )
