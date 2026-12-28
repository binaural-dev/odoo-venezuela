from odoo import _, api, models
from odoo.exceptions import ValidationError

from ..utils import normalize_name


class ResCountryState(models.Model):
    _inherit = "res.country.state"

    @api.constrains("name", "country_id")
    def _check_name_normalized_unique_in_country(self):
        """El núcleo solo impide repetir el código dentro del país: un estado con el
        mismo nombre y otro código quedaba como un estado distinto."""
        if self.env.context.get("install_mode"):
            # La carga de datos de otras localizaciones no se valida aquí.
            return
        for state in self:
            key = normalize_name(state.name)
            if not key or not state.country_id:
                continue
            siblings = self.search([("id", "!=", state.id), ("country_id", "=", state.country_id.id)])
            duplicate = siblings.filtered(lambda other: normalize_name(other.name) == key)[:1]
            if duplicate:
                raise ValidationError(
                    _(
                        "The state '%(name)s' already exists as '%(existing)s' (code %(code)s) "
                        "in %(country)s. Use the existing state.",
                        name=state.name,
                        existing=duplicate.name,
                        code=duplicate.code,
                        country=state.country_id.name,
                    )
                )
