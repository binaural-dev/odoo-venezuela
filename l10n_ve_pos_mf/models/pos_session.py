from odoo import models, fields, api, _

class PosSession(models.Model):
    _inherit = "pos.session"

    serial_machine = fields.Char(related="config_id.serial_machine")
    report_z = fields.Char()

    def set_report_z(self, values):
        self.write({"report_z": int(values["data"]["_dailyClosureCounter"]) + 1})

    def _loader_params_pos_payment_method(self):
        res = super()._loader_params_pos_payment_method()
        res["search_params"]["fields"].append("code_fiscal_printer")
        return res

    def _loader_params_account_tax(self):
        res = super()._loader_params_account_tax()
        res["search_params"]["fields"].append("fiscal_code")
        return res

    def _loader_params_pos_config(self):
        return super()._loader_params_pos_config()

    def _get_pos_ui_uom_uom(self, params):
        """Marca las unidades de medida de la categoría Unidad.

        El PdV no deja vender menos de 1 de un producto que se vende por
        unidades (ver PosStore._isInvalidQuantity); las fracciones siguen
        permitidas en peso, volumen, etc.
        """
        uoms = super()._get_pos_ui_uom_uom(params)
        unit_category = self.env.ref("uom.product_uom_categ_unit", raise_if_not_found=False)
        for uom in uoms:
            category = uom.get("category_id")
            uom["mf_unit_category"] = bool(
                unit_category and category and category[0] == unit_category.id
            )
        return uoms
