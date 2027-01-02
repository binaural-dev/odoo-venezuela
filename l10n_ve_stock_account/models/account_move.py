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
            list_guide_number = [picking.guide_number for picking in record.picking_ids if picking.guide_number]
            record.guide_number = "/".join(list_guide_number)

    def _has_picking_invoicing_effects(self):
        """Whether this move is one whose creation set the guide to 'invoiced'
        and bumped `sale.order.line.qty_invoiced` by hand.

        Only customer invoices created from the guide (`create_invoice` /
        `create_multi_invoice`, both with `from_picking=True`) do it on the
        dispatch-guide flow. Invoices from
        `action_create_multi_invoice_for_multi_transfer` (no `from_picking`),
        vendor bills and credit notes are left out, so cancelling them never
        subtracts quantities they never added.
        """
        self.ensure_one()
        return bool(
            self.sudo().transfer_ids
            and self.from_picking
            and self.move_type == "out_invoice"
        )

    def _get_picking_revert_data(self):
        """Capture linked pickings and invoiced quantities per product before
        the move is cancelled or unlinked (only for moves not yet cancelled)."""
        revert_data = []
        for move in self:
            if move.state == "cancel" or not move._has_picking_invoicing_effects():
                continue
            qty_by_product = {}
            for line in move.invoice_line_ids:
                if line.product_id:
                    qty_by_product[line.product_id.id] = (
                        qty_by_product.get(line.product_id.id, 0.0) + line.quantity
                    )
            revert_data.append((move.id, move.sudo().transfer_ids, qty_by_product))
        return revert_data

    def _apply_picking_revert(self, revert_data):
        """Revert dispatch-guide state and sale order invoiced quantities for
        moves that were just cancelled or deleted."""
        for move_id, pickings, qty_by_product in revert_data:
            pickings = pickings.sudo()
            pickings._revert_guide_dispatch_state(move_id)
            pickings._revert_order_sale_invoiced(move_id, qty_by_product)

    def button_cancel(self):
        """Revert the dispatch-guide invoicing state created by `create_invoice`.

        `stock.picking.create_invoice()` sets `state_guide_dispatch` and bumps
        `sale.order.line.qty_invoiced` by hand when the invoice is created, outside
        Odoo's native invoicing flow. Cancelling the invoice never undoes that on
        its own, which leaves the guide stuck as "Invoiced" and the sale order
        "Fully Invoiced" with no way to re-invoice the delivery.
        """
        revert_data = self._get_picking_revert_data()
        res = super().button_cancel()
        self._apply_picking_revert(revert_data)
        return res

    def button_draft(self):
        """Re-apply dispatch-guide and sale-order invoicing state when a
        cancelled guide invoice is reset to draft.

        If the guide already has another active customer invoice (it was
        re-invoiced after the cancellation), resetting this one would leave two
        active invoices on the same guide and count the delivery twice, so it is
        blocked: the guide has to be invoiced again from the guide itself.
        """
        cancelled_guide_moves = self.filtered(
            lambda move: move.state == "cancel" and move._has_picking_invoicing_effects()
        )
        for move in cancelled_guide_moves:
            for picking in move.sudo().transfer_ids:
                other_moves_reset = (cancelled_guide_moves - move).filtered(
                    lambda other: picking in other.sudo().transfer_ids
                )
                if other_moves_reset or picking._get_remaining_valid_invoices(move.id):
                    raise UserError(
                        _(
                            "The invoice %(invoice)s cannot be reset to draft because "
                            "the dispatch guide %(guide)s already has another active "
                            "invoice. Cancel that invoice first or keep invoicing from "
                            "the dispatch guide.",
                            invoice=move.display_name,
                            guide=picking.display_name,
                        )
                    )
        pickings_per_move = [move.sudo().transfer_ids for move in cancelled_guide_moves]
        res = super().button_draft()
        for pickings in pickings_per_move:
            pickings.sudo()._reapply_guide_invoicing_state()
        return res

    def unlink(self):
        """Revert dispatch-guide invoicing state when a linked invoice is deleted.

        Draft invoices created from a picking can be deleted directly without
        calling `button_cancel()`; capture linked pickings before `super().unlink()`
        removes the records and revert their state right after deletion succeeds.
        """
        revert_data = self._get_picking_revert_data()
        res = super().unlink()
        self._apply_picking_revert(revert_data)
        return res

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
