from odoo import api, models

POS_INVOICE_TYPES = ("out_invoice", "out_refund", "out_receipt")


class SaleOrder(models.Model):
    _inherit = "sale.order"

    def _get_pos_invoices(self):
        """Facturas (y notas de crédito) de las órdenes del PdV que liquidaron
        esta orden de venta.

        ``pos_sale`` no llena ``sale_line_ids`` en las líneas de la factura del
        PdV y suma ``pos_order_line_ids`` encima de las líneas facturadas para
        ``qty_invoiced``, ``untaxed_amount_invoiced`` y ``amount_unpaid``: el
        enlace se arma por las órdenes del PdV y no por las líneas, para no
        duplicar esos montos. Se lee en sudo porque ``pos_order_line_ids`` es
        solo del grupo de usuario del PdV y el vendedor debe ver su factura.
        """
        pos_lines = self.sudo().pos_order_line_ids
        pos_orders = (pos_lines | pos_lines.refund_orderline_ids).order_id
        invoices = pos_orders.account_move.filtered(
            lambda move: move.move_type in POS_INVOICE_TYPES
        )
        return invoices.with_env(self.env)

    @api.depends("pos_order_line_ids.order_id.account_move")
    def _get_invoiced(self):
        # Solo el contador del botón «Facturas»: ``invoice_ids`` se deja como en
        # ``sale`` porque lo leen el costo de ventas anglosajón y la valoración
        # de inventario (``sale_stock``), el asistente de anticipos y la
        # cancelación de facturas en borrador, y la factura del PdV no tiene
        # líneas de venta que esos cálculos esperan.
        super()._get_invoiced()
        for order in self:
            order.invoice_count = len(order.invoice_ids | order._get_pos_invoices())

    def action_view_invoice(self, invoices=False):
        if not invoices:
            invoices = self.invoice_ids | self._get_pos_invoices()
        return super().action_view_invoice(invoices=invoices)
