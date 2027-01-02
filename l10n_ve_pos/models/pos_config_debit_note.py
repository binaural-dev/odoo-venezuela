from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class PosConfig(models.Model):
    _inherit = "pos.config"

    use_debit_note = fields.Boolean(
        string="Usar notas de débito",
        help="Muestra el botón de nota de débito en esta caja.",
    )
    debit_note_journal_id = fields.Many2one(
        "account.journal",
        string="Diario de notas de débito",
        domain="[('type', '=', 'sale'), ('is_debit', '=', True), ('company_id', '=', company_id)]",
        check_company=True,
    )
    debit_note_product_id = fields.Many2one(
        "product.product",
        string="Producto del concepto financiero",
        domain="[('type', '=', 'service'), ('available_in_pos', '=', True)]",
        help="Servicio con el que se cobra una nota de débito por concepto. "
        "Su cuenta de ingresos y sus impuestos son los que se contabilizan.",
    )

    @api.constrains("use_debit_note", "debit_note_journal_id")
    def _check_debit_note_journal(self):
        for config in self:
            if config.use_debit_note and not config.debit_note_journal_id:
                raise ValidationError(
                    _("Indique el diario de notas de débito del punto de venta %s.", config.name)
                )

    def _get_special_products(self):
        """The concept product is treated like the tip one: loaded in the
        register but hidden from the product list, in every register."""
        return super()._get_special_products() | (
            self.env["pos.config"].sudo().search([]).debit_note_product_id
        )

    def _load_pos_data_fields(self, config):
        """Add the debit note fields. An empty list means every field (core
        contract), so it is returned untouched."""
        fields_list = super()._load_pos_data_fields(config)
        if fields_list:
            fields_list = list(fields_list) + [
                "use_debit_note",
                "debit_note_journal_id",
                "debit_note_product_id",
            ]
        return fields_list
