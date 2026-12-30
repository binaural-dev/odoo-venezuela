from odoo import api, fields, models


class AccountMove(models.Model):
    _inherit = "account.move"

    pos_payment_count = fields.Integer(
        string="POS Payments",
        compute="_compute_pos_payment_count",
    )

    @api.depends("pos_order_ids.payment_ids")
    def _compute_pos_payment_count(self):
        # En sudo, como ``pos_order_count`` del core: el botón se dibuja para
        # cualquier usuario que vea la factura, y lo restringe la vista.
        for move in self:
            move.pos_payment_count = len(move.sudo().pos_order_ids.payment_ids)

    def action_view_pos_payments(self):
        """Pagos del PdV (``pos.payment``) que cobraron la factura.

        El PdV no crea ``account.payment``: concilia la factura con asientos
        misceláneos, así que el botón «Pagos» de ``account`` queda en cero. Los
        ``pos.payment`` existen desde que se cobra la orden, con la sesión
        abierta o cerrada.
        """
        self.ensure_one()
        payments = self.pos_order_ids.payment_ids
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "point_of_sale.action_pos_payment_form"
        )
        action["domain"] = [("id", "in", payments.ids)]
        action["context"] = {"create": False}
        if len(payments) == 1:
            action["views"] = [
                (self.env.ref("point_of_sale.view_pos_payment_form").id, "form")
            ]
            action["res_id"] = payments.id
        return action

    def _get_pos_sale_orders(self):
        """Órdenes de venta liquidadas en el PdV con esta factura (sin
        ``sale_line_ids`` en sus líneas, ver ``sale.order._get_pos_invoices``)."""
        return self.sudo().pos_order_ids.lines.sale_order_origin_id.with_env(self.env)

    @api.depends("pos_order_ids.lines.sale_order_origin_id")
    def _compute_origin_so_count(self):
        super()._compute_origin_so_count()
        for move in self:
            move.sale_order_count = len(
                move.line_ids.sale_line_ids.order_id | move._get_pos_sale_orders()
            )

    def action_view_source_sale_orders(self):
        self.ensure_one()
        pos_sale_orders = self._get_pos_sale_orders()
        if not pos_sale_orders:
            return super().action_view_source_sale_orders()
        source_orders = self.line_ids.sale_line_ids.order_id | pos_sale_orders
        action = self.env["ir.actions.act_window"]._for_xml_id("sale.action_orders")
        if len(source_orders) == 1:
            action["views"] = [(self.env.ref("sale.view_order_form").id, "form")]
            action["res_id"] = source_orders.id
        else:
            action["domain"] = [("id", "in", source_orders.ids)]
        return action
