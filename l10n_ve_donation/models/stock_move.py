from odoo import _, api, fields, models
from odoo.tools import float_compare


class StockMove(models.Model):
    _inherit = "stock.move"

    donation_price_unit = fields.Float(
        string="Declared Unit Value",
        digits="Product Price",
        copy=True,
        help="Value per unit, in the unit of measure of the line and in the currency of the "
        "company, that the donor documents for the goods of a donation reception. The move "
        "is valued with it, and so are the journal entry and the average cost.",
    )
    donation_no_reliable_value = fields.Boolean(
        string="No Reliable Value",
        copy=True,
        help="Exception of a donation reception: the line enters only in units, with no "
        "accounting value. It needs a justification and is not allowed for a product that "
        "is bought or that has a valued stock or a standard cost.",
    )
    donation_no_value_reason = fields.Text(
        string="No Reliable Value Justification",
        copy=True,
        help="Why the goods have no reliable value.",
    )

    donation_market_value = fields.Float(
        string="Unit Market Value",
        digits="Product Price",
        copy=True,
        help="Market value per unit, in the unit of measure of the line and in the currency of "
        "the company, of the goods of a donation delivery. It is the base of the document of "
        "the inventory withdrawal (VAT). It is proposed with the sales price of the product and "
        "it cannot be lower than the unit cost. Once set, it only changes by hand.",
    )

    def _is_donation_delivery_line(self):
        """The line is of an outgoing donation delivery: it carries a market value."""
        self.ensure_one()
        picking_type = self.picking_type_id
        return bool(
            self.product_id
            and picking_type.code == "outgoing"
            and (picking_type.is_donation_picking_type or self.picking_id.is_donation)
        )

    def _get_donation_proposed_market_value(self):
        """Sales price of the product, in the unit of measure of the line."""
        self.ensure_one()
        return self.product_id.uom_id._compute_price(
            self.product_id.lst_price, self.product_uom or self.product_id.uom_id
        )

    @api.onchange("product_id", "product_uom")
    def _onchange_donation_market_value(self):
        """The value is proposed when the product (or its unit) is chosen. It is
        not a computed field: a computed one would go back to the sales price
        every time the picking is saved and the user could not change it."""
        for move in self:
            if move._is_donation_delivery_line():
                move.donation_market_value = move._get_donation_proposed_market_value()

    @api.model_create_multi
    def create(self, vals_list):
        moves = super().create(vals_list)
        for move, vals in zip(moves, vals_list):
            if not vals.get("donation_market_value") and move._is_donation_delivery_line():
                move.donation_market_value = move._get_donation_proposed_market_value()
        return moves

    def _get_donation_unit_cost(self):
        """Unit cost of the line, in its unit of measure and the currency of the
        company: the cost of the product, which is the one the delivery is valued with."""
        self.ensure_one()
        cost = self.product_id.with_company(self.company_id).standard_price
        return self.product_id.uom_id._compute_price(cost, self.product_uom or self.product_id.uom_id)

    def _is_donation_move(self):
        """The valuation entry of the move is the one of a donation: the move
        belongs to a picking created from the Donations menu (`is_donation`,
        no sale order) that is a delivery or a reception. The deliveries that
        come from a donation sale order are excluded on purpose, their
        accounting must not change. A reception only counts when the company
        has received donations accounts: without them it is a regular
        reception and its entry is left as it was."""
        self.ensure_one()
        picking = self.picking_id
        if not (picking and picking.is_donation and not picking.sale_id):
            return False
        code = picking.picking_type_code
        return code == "outgoing" or (
            code == "incoming" and bool(self.company_id.donation_income_account_ids)
        )

    def _is_donation_reception_value_move(self):
        """The move is a donation reception whose value is the declared one:
        the goods that enter by donation (not a return) of a company that
        receives donations (`_is_donation_move`)."""
        self.ensure_one()
        return bool(
            self._is_donation_move()
            and self.picking_id.picking_type_code == "incoming"
            and not self.origin_returned_move_id
        )

    def _has_donation_value_data(self):
        """Whether the line carries a declared value or the no reliable value
        mark (what is rejected if the company does not receive donations)."""
        self.ensure_one()
        return bool(self.donation_no_reliable_value or self._has_declared_donation_price())

    def _has_declared_donation_price(self):
        """The declared unit value is greater than 0 (with the precision of
        the prices, not as a plain float)."""
        self.ensure_one()
        precision = self.env["decimal.precision"].precision_get("Product Price")
        return float_compare(self.donation_price_unit, 0.0, precision_digits=precision) > 0

    @api.onchange("product_id")
    def _onchange_donation_product_id(self):
        """The declared value is proposed with the cost of the product, to be
        changed with the one of the document of the donor."""
        for move in self:
            picking_type = move.picking_type_id
            if not (
                move.product_id
                and picking_type.is_donation_picking_type
                and picking_type.code == "incoming"
                and move.company_id.donation_income_account_ids
                and not move.donation_price_unit
            ):
                continue
            cost = move.product_id.with_company(move.company_id).standard_price
            move.donation_price_unit = move.product_id.uom_id._compute_price(
                cost, move.product_uom or move.product_id.uom_id
            )

    def _get_value_from_quotation(self, quantity, at_date=None):
        """The value of the goods of a donation reception is the declared one,
        in the place of the chain of the core where the price of a document
        goes (the purchase order, for a purchase): after the manual value, the
        vendor bills and the production, and before the returns and the cost of
        the product. Then the value of the move, its journal entry, the average
        cost and the layers of the lots all follow it, with no code by costing
        method. A line without a reliable value is valued with 0."""
        self.ensure_one()
        if not self._is_donation_reception_value_move():
            return super()._get_value_from_quotation(quantity, at_date)
        if self.donation_no_reliable_value:
            return {
                "value": 0.0,
                "quantity": quantity,
                "description": _("Donation without a reliable value: it enters only in units."),
            }
        if not self._has_declared_donation_price():
            return super()._get_value_from_quotation(quantity, at_date)
        unit_price = self.product_uom._compute_price(self.donation_price_unit, self.product_id.uom_id)
        value = self.company_id.currency_id.round(unit_price * quantity)
        return {
            "value": value,
            "quantity": quantity,
            "description": _(
                "%(value)s declared for %(quantity)s %(unit)s",
                value=self.company_id.currency_id.format(value),
                quantity=quantity,
                unit=self.product_id.uom_id.name,
            ),
        }

    def _should_create_account_move(self):
        """A line without a reliable value has no accounting value, so it has
        no valuation entry (it would be one of zeros)."""
        self.ensure_one()
        if self._is_donation_reception_value_move() and self.donation_no_reliable_value:
            return False
        return super()._should_create_account_move()

    def _prepare_merge_moves_distinct_fields(self):
        """Two lines of the same product with a different declared value (or
        mark) are not merged: the value of one would be lost."""
        return super()._prepare_merge_moves_distinct_fields() + [
            "donation_price_unit",
            "donation_no_reliable_value",
            "donation_no_value_reason",
        ]

    def _get_account_move_line_vals(self):
        """Force the company partner on each line of the valuation entry of
        a donation delivery.

        The header partner is left untouched: the core
        (`_get_partner_id_for_valuation_lines`) already resolves it to the
        picking's real counterparty (the beneficiary), which is exactly what
        the donation certificate needs to show. The lines, however, get
        their partner computed from that header, and
        `account.move._check_partner_donation()` (line-level validation,
        intentionally left intact) rejects any line whose partner is not the
        company. The lines of a reception keep the donor: they are the ones
        of a donation received."""
        vals_list = super()._get_account_move_line_vals()
        if not (self._is_donation_move() and self.picking_id.picking_type_code == "outgoing"):
            return vals_list
        company_partner = self.company_id.partner_id
        reason = self.picking_id.donation_reason
        for vals in vals_list:
            vals["partner_id"] = company_partner.id
            if reason:
                vals["name"] = f"{vals['name']} - {reason}"
        return vals_list

    def _create_account_move(self):
        """The core creates ONE journal entry per company and accounting
        partner for the whole recordset, so the donation pickings are valued
        apart from the rest and each one apart from the others (see below).
        Only their entry is marked `is_donation` and takes the donation reason
        as its reference. The mark is written explicitly (no
        `default_is_donation` in the context), so that no valuation entry that
        is not a donation can inherit it. The mark of a reception is the one
        that makes its entry a donation received, so that it is not reversed
        or reset to draft by whoever is not a Donation Manager."""
        donation_moves = self.filtered(lambda move: move._is_donation_move())
        # A `default_is_donation` leaked into the context (e.g. by an action
        # of another module) must not mark the entries that are not donations.
        account_moves = super(
            StockMove, (self - donation_moves).with_context(default_is_donation=False)
        )._create_account_move()
        if not donation_moves:
            return account_moves
        # Each donation picking is valued apart, as if it were validated alone.
        # The core groups the moves validated together by company and
        # accounting partner, so two donations to the same beneficiary (or both
        # without one) would share one entry: with the reasons mixed in its
        # reference, the branch of only one of them and no way to reverse one
        # without the other. A picking is either a delivery or a reception, so
        # this also keeps a mixed one from being a donation received.
        donation_entries = self.env["account.move"]
        for picking, picking_moves in donation_moves.grouped("picking_id").items():
            entries = super(StockMove, picking_moves)._create_account_move()
            vals = {"is_donation": True}
            if picking.donation_reason:
                vals["ref"] = picking.donation_reason
            entries.write(vals)
            donation_entries |= entries
        return account_moves | donation_entries
