from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    pos_move_to_draft = fields.Boolean(
        related="company_id.pos_move_to_draft", readonly=False
    )
    pos_show_free_qty = fields.Boolean(
        related="company_id.pos_show_free_qty", readonly=False
    )
    pos_show_free_qty_on_warehouse = fields.Boolean(
        related="company_id.pos_show_free_qty_on_warehouse", readonly=False
    )
    amount_to_zero = fields.Boolean(
        related="company_id.pos_amount_to_zero", readonly=False
    )
    pos_show_just_products_with_available_qty = fields.Boolean(
        related="company_id.pos_show_just_products_with_available_qty", readonly=False
    )
    pos_search_cne = fields.Boolean(related="company_id.pos_search_cne", readonly=False)

    pos_unreconcile_moves = fields.Boolean(
        related="company_id.pos_unreconcile_moves", readonly=False
    )
    pos_use_cross_moves = fields.Boolean(
        related="company_id.pos_use_cross_moves", readonly=False
    )
    pos_post_cross_moves = fields.Boolean(
        related="company_id.pos_post_cross_moves", readonly=False
    )
    activate_barcode_strict_mode = fields.Boolean(
        related="company_id.pos_activate_barcode_strict_mode", readonly=False
    )
    sell_kit_from_another_store = fields.Boolean(
        related="company_id.pos_sell_kit_from_another_store", readonly=False
    )
    allow_product_creation_in_pos = fields.Boolean(
        related="company_id.pos_allow_product_creation", readonly=False
    )
    pos_require_zero_change = fields.Boolean(
        related="pos_config_id.require_zero_change", readonly=False
    )

    @api.model
    def _get_view(self, view_id=None, view_type="form", **options):
        """El bloque de la caja seleccionada solo se muestra si algún módulo le
        agrega un ajuste: los de este módulo son todos de la compañía."""
        arch, view = super()._get_view(view_id, view_type, **options)
        for block in arch.xpath("//block[@name='l10n_ve_pos_config_block']"):
            if not set(block.xpath(".//field/@name")) - {"pos_config_id", "pos_search_cne"}:
                block.getparent().remove(block)
        return arch, view
