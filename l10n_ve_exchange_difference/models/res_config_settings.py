from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    l10n_ve_exchange_use_nd_nc = fields.Boolean(
        related='company_id.l10n_ve_exchange_use_nd_nc',
        readonly=False,
    )
    l10n_ve_exchange_use_nd_nc_vendor = fields.Boolean(
        related='company_id.l10n_ve_exchange_use_nd_nc_vendor',
        readonly=False,
    )
    l10n_ve_exchange_note_product_id = fields.Many2one(
        related='company_id.l10n_ve_exchange_note_product_id',
        readonly=False,
        domain="[('type', '=', 'service'), ('taxes_id', 'in', [exent_aliquot_sale]),"
               " ('supplier_taxes_id', 'in', [exent_aliquot_purchase])]",
    )
    l10n_ve_exchange_note_pricelist_id = fields.Many2one(
        related='company_id.l10n_ve_exchange_note_pricelist_id',
        readonly=False,
    )
    l10n_ve_exchange_validate_partner_note = fields.Boolean(
        related='company_id.l10n_ve_exchange_validate_partner_note',
        readonly=False,
    )
