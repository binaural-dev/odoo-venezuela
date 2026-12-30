from odoo import fields, models
from odoo.tools.translate import code_translations


class PosConfig(models.Model):
    _inherit = "pos.config"

    self_ordering_hide_catalog = fields.Boolean(
        string="Kiosk: hide catalog (scan / search only)",
        help="In Kiosk mode, hide the product catalog and let customers add "
        "products only by scanning a barcode or using the search box.",
    )

    self_ordering_require_address = fields.Boolean(
        string="Kiosk: require customer address",
        help="In Kiosk mode, require the state, municipality and street when "
        "creating a new contact.",
    )

    def _prepare_self_order_custom_btn(self):
        res = super()._prepare_self_order_custom_btn()
        self._translate_self_order_custom_btn()
        return res

    def _translate_self_order_custom_btn(self):
        """The core names the start button of the kiosk in the language of who
        creates the register, so a kiosk in Spanish said "Order Now". Set its
        translation in each installed language, only where the name is still the
        one of the core."""
        source = "Order Now"
        links = self.env["pos_self_order.custom_link"].search(
            [
                ("pos_config_ids", "in", self.ids),
                ("url", "in", [f"/pos-self/{config.id}/products" for config in self]),
            ]
        )
        for lang, _name in self.env["res.lang"].get_installed():
            translation = code_translations.get_python_translations("pos_self_order", lang).get(source)
            if not translation or translation == source:
                continue
            links.with_context(lang=lang).filtered(lambda link: link.name == source).write(
                {"name": translation}
            )

    def _load_pos_self_data_fields(self, pos_config_id):
        # Expose the flags to the Self Order / Kiosk frontend (this.selfOrder.config).
        fields_list = super()._load_pos_self_data_fields(pos_config_id)
        fields_list.append("self_ordering_hide_catalog")
        fields_list.append("self_ordering_require_address")
        # Kiosk payment page (foreign-currency total): the manifest loads
        # l10n_ve_pos's model patches (static/src/overrides/models/*) into the
        # Kiosk bundle, and PosOrder.localToForeign() reads the currency and
        # rates from the order's pos.config, exactly as on the cashier.
        fields_list.append("foreign_currency_id")
        fields_list.append("foreign_rate")
        fields_list.append("foreign_inverse_rate")
        # "Mostrar solamente los productos disponibles": la cuadrícula del
        # Kiosko oculta las opciones de combo sin stock
        # (static/src/overrides/self_order_service.js).
        fields_list.append("pos_show_just_products_with_available_qty")
        return fields_list

    def _load_self_data_models(self):
        # res.country.state already ships with the core Kiosk data (pos_self_order
        # loads it for every self-ordering mode). res.country.municipality is
        # l10n_ve_location-only and never implemented pos.load.mixin, so it needs
        # to be added here for the Kiosk's address step (see
        # models/res_country_municipality.py).
        models_list = super()._load_self_data_models()
        models_list.append("res.country.municipality")
        return models_list
