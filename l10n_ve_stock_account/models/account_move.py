from odoo import models, fields, api, _, Command
from odoo.exceptions import UserError, ValidationError

import logging

_logger = logging.getLogger(__name__)

class AccountMove(models.Model):
    _inherit = "account.move"

    guide_number = fields.Char(compute='_compute_guide_number', string="Guide Number", store=True)
    transfer_ids = fields.Many2many(
        "stock.picking",
        string="Transfers",
        groups="stock.group_stock_user",
        copy=False,
    )
    picking_ids = fields.Many2many("stock.picking", column1='account_move_id', column2= 'stock_picking_id', relation='pickings_invoice_rel')
    from_picking = fields.Boolean(string="From Picking", default=False)

    

    def copy(self, default=None):
        """Link the original transfers to the copy whoever makes it.

        ``transfer_ids`` is restricted to ``stock.group_stock_user`` and is not
        copied natively (``copy=False``): the core ``copy_data`` and the
        ``create`` of the copy check the field access of the user, so billing
        users without Inventory could not issue credit or debit notes nor
        duplicate invoices. The link is written afterwards with a scoped
        ``sudo()``, before any later posting of the copy, so credit notes
        always keep reducing the amount invoiced of the transfers. The user
        still cannot read the field.
        """
        new_moves = super().copy(default)
        if "transfer_ids" not in (default or {}):
            for move, new_move in zip(self, new_moves):
                transfers = move.sudo().transfer_ids
                if transfers:
                    new_move.sudo().write({"transfer_ids": [Command.set(transfers.ids)]})
        return new_moves

    @api.depends("picking_ids")
    def _compute_guide_number(self):
        for record in self:
            list_guide_number = [picking.guide_number for picking in record.picking_ids]
            record.guide_number = "/".join(list_guide_number)

    def _get_tax_grouped_lines(self):
        """
        Agrupa las líneas de factura por el conjunto de impuestos que tienen aplicados.
        Retorna un diccionario: { tuple(ids_impuestos): {'base_amount': suma_base, 'taxes': recordset_impuestos} }
        """
        self.ensure_one()
        tax_groups = {}
        for line in self.invoice_line_ids:
            tax_ids = line.tax_ids.ids
            tax_key = tuple(sorted(tax_ids))

            if tax_key not in tax_groups:
                tax_groups[tax_key] = {
                    'base_amount': 0.0,
                    'taxes': line.tax_ids,
                }
            tax_groups[tax_key]['base_amount'] += line.price_subtotal
        return tax_groups
