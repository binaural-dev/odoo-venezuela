from odoo import fields, models, api


class ResCompany(models.Model):
    _inherit = "res.company"

    pos_show_free_qty = fields.Boolean()
    pos_show_just_products_with_available_qty = fields.Boolean()
    pos_move_to_draft = fields.Boolean()
    pos_search_cne = fields.Boolean()
    pos_unreconcile_moves = fields.Boolean()
    pos_show_free_qty_on_warehouse = fields.Boolean()
    pos_use_cross_moves = fields.Boolean(
        string="Use PoS Cross Moves",
        default=True,
        help="Take the money of the foreign currency and third currency payment methods "
        "from their transitory journal to the real one with an automatic cross move. "
        "Unchecked, no cross move is created in any PoS of the company and the payment "
        "methods do not require the cross journals.",
    )
    pos_post_cross_moves = fields.Boolean(
        string="Post PoS Cross Moves",
        default=True,
        help="Post the PoS cross moves as soon as they are created, with the statement "
        "line of the real journal reconciled against them. Unchecked, they are left "
        "in draft and that happens when accounting posts them.",
    )
    pos_allow_product_creation = fields.Boolean(
        string="Allow product creation", help="Allow creating products from the PoS screen"
    )
    pos_amount_to_zero = fields.Boolean(string="Amount to zero")
    pos_sell_kit_from_another_store = fields.Boolean(string="Sell Kit From Another Store")
    pos_activate_barcode_strict_mode = fields.Boolean(
        string="Activate Barcode Strict Mode",
        help="Activate product entry with barcode in strict mode",
    )
    
    @api.constrains("pos_use_cross_moves")
    def _check_pos_use_cross_moves(self):
        """Al activar los cruces, los métodos de pago guardados mientras estaban
        desactivados tienen que cumplir lo que se les exige con ellos activos: si
        no, el cruce de un método con una sola cuenta transitoria para sus dos
        diarios no movería el dinero (``_check_distinct_suspense_accounts``)."""
        companies = self.filtered("pos_use_cross_moves")
        if companies:
            self.env["pos.payment.method"].sudo().search(
                [("company_id", "in", companies.ids)]
            )._check_cross_move_configuration()

    @api.model
    def _load_pos_data_fields(self, config_id):
        res = super()._load_pos_data_fields(config_id)
        res +=['taxpayer_type','foreign_currency_id']  
        return res