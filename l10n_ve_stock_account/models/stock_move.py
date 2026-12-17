from odoo import models, api, fields, Command, _
from odoo.exceptions import UserError
from odoo.tools.misc import formatLang
import logging

_logger = logging.getLogger(__name__)


class StockMove(models.Model):
    _inherit = "stock.move"

    qty_return = fields.Float(string="Quantity Return", compute="_compute_qty_return",store=True,default=0.0)

    @api.depends("returned_move_ids")
    def _compute_qty_return(self):
        for line in self:
            line.qty_return = sum(line.returned_move_ids.mapped("quantity"))

    def _check_returned_quantity(self, field_name):
        """Block returns that exceed what the origin move delivered minus what other returns
        of the same move already took. Moves without an origin move (exchanges, returns
        created from scratch) are not checked."""
        for move in self.filtered("origin_returned_move_id"):
            origin = move.origin_returned_move_id
            if origin.state != "done":
                continue
            others = origin.returned_move_ids.filtered(
                lambda m: m != move and m.state not in ("draft", "cancel")
            )
            already_returned = sum(
                other.uom_id._compute_quantity(
                    other.quantity if other.state == "done" else other.product_uom_qty,
                    origin.uom_id,
                    rounding_method="HALF-UP",
                )
                for other in others
            )
            requested = move.uom_id._compute_quantity(
                move[field_name], origin.uom_id, rounding_method="HALF-UP"
            )
            available = origin.quantity - already_returned
            if origin.uom_id.compare(requested, available) > 0:
                raise UserError(
                    _(
                        "You cannot return %(requested)s %(uom)s of %(product)s from %(picking)s: "
                        "only %(available)s %(uom)s are left to return (delivered %(delivered)s, "
                        "already returned %(returned)s).",
                        requested=requested,
                        uom=origin.uom_id.display_name,
                        product=move.product_id.display_name,
                        picking=origin.picking_id.display_name or origin.display_name,
                        available=max(available, 0.0),
                        delivered=origin.quantity,
                        returned=already_returned,
                    )
                )

    def _action_confirm(self, *args, **kwargs):
        self._check_returned_quantity("product_uom_qty")
        return super()._action_confirm(*args, **kwargs)

    def _action_done(self, *args, **kwargs):
        self._check_returned_quantity("quantity")
        return super()._action_done(*args, **kwargs)


    def _get_line_values(self, use_foreign_currency=False):
        """
        Calculate and return all relevant values for a stock move line, including:
        - Quantity
        - Discount (percentage)
        - Discount amount
        - Tax (percentage)
        - Tax amount
        - Subtotal (before discount and tax)
        - Total (after discount and tax)

        Args:
            use_foreign_currency (bool): If True, use the foreign currency (VEF) for calculations.
                                         If False, use the default currency.

        Returns:
            dict: A dictionary containing the calculated values.
        """
        self.ensure_one()

        if not self.sale_line_id:
            return {
                "quantity": self.quantity or 0.0,
                "discount_percentage": 0.0,
                "discount_amount": 0.0,
                "tax_percentage": 0.0,
                "tax_amount": 0.0,
                "subtotal": 0.0,
                "subtotal_after_discount": 0.0,
                "price_unit": 0.0,
                "total_with_tax": 0.0,
            }

        price_unit = self.price_unit_ves_for_dispatch_guide()

        quantity = self.quantity or 0.0
        discount = self.sale_line_id.discount or 0.0
        tax = self.sale_line_id.tax_ids.amount or 0.0

        subtotal = price_unit * quantity

        discount_amount = subtotal * (discount / 100) if discount else 0.0

        subtotal_after_discount = subtotal - discount_amount

        tax_amount = subtotal_after_discount * (tax / 100) if tax else 0.0

        total_with_tax = subtotal_after_discount + tax_amount

        currency = self.env.company.currency_id

        return {
            "quantity": quantity,
            "discount_percentage": discount,
            "discount_amount": formatLang(
                self.env, discount_amount, currency_obj=currency
            ),
            "tax_percentage": tax,
            "tax_amount": formatLang(self.env, tax_amount, currency_obj=currency),
            "subtotal": formatLang(self.env, subtotal, currency_obj=currency),
            "subtotal_after_discount": formatLang(
                self.env, subtotal_after_discount, currency_obj=currency
            ),
            "price_unit": formatLang(self.env, price_unit, currency_obj=currency),
            "total_with_tax": formatLang(
                self.env, total_with_tax, currency_obj=currency
            ),
        }

    def price_unit_ves_for_dispatch_guide(self):
        """
        Convert the unit price of the sale order line to VES (Venezuelan Bolívar) for use in the dispatch guide format.

        This method ensures that the unit price is always expressed in the company's currency (VES),
        regardless of the original currency of the sale order line. The conversion date depends on the
        'indexed_dispatch_guide' flag:
        - If enabled, the conversion uses the picking's done date.
        - If disabled, the conversion uses the sale order's order date.

        Returns:
            float: The unit price converted to VES for the dispatch guide.
        """
        self.ensure_one()
        if not self.sale_line_id:
            return 0.0

        currency = (
            self.sale_line_id.currency_id or self.sale_line_id.order_id.currency_id
        )

        if currency == self.env.company.currency_id:
            return self.sale_line_id.price_unit

        if (
            self.company_id.indexed_dispatch_guide
            or self.env.company.indexed_dispatch_guide
        ):
            date = self.picking_id.date_done
        else:
            date = self.sale_line_id.order_id.date_order

        ves_price_unit = currency._convert(
            self.sale_line_id.price_unit,
            self.env.company.currency_id,
            self.env.company,
            date,
        )

        return ves_price_unit
    