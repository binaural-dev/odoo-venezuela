from ast import literal_eval

from odoo import Command, models, fields, api, _
from odoo.exceptions import UserError
from odoo.tools import float_compare, float_is_zero
from odoo.tools.misc import format_amount, format_datetime


class StockPicking(models.Model):
    _inherit = "stock.picking"

    is_donation = fields.Boolean(
        string="Is Donation",
        compute="_compute_is_donation",
        readonly=False,
        tracking=True,
        store=True,
        help="Marks the picking as a donation. It is set by the Donations "
        "menu, by the card of a donation operation type, or when the "
        "picking is created from a donation sale order.",
    )
    donation_reason = fields.Char(string="Donation Reason")
    has_donation_income_accounts = fields.Boolean(
        string="Company Receives Donations",
        compute="_compute_has_donation_income_accounts",
        help="The company has received donations accounts configured. Without "
        "them the donation receptions are not handled and have no certificate.",
    )

    donation_support_type = fields.Selection(
        selection=[
            ("act", "Signed donation act or letter"),
            ("invoice", "Purchase invoice of the donor"),
            ("quotation", "Quotation"),
            ("price_list", "Price list"),
            ("appraisal", "Appraisal"),
        ],
        string="Support Type",
        copy=False,
        help="Document that backs the declared value of the goods of a donation reception. "
        "The appraisal is for fixed assets of a significant value.",
    )
    donation_support_attachment_ids = fields.Many2many(
        comodel_name="ir.attachment",
        relation="stock_picking_donation_support_rel",
        column1="picking_id",
        column2="attachment_id",
        string="Support Documents",
        copy=False,
        help="The documents of the support of the declared value of a donation reception.",
    )

    donation_config_warning = fields.Text(
        compute="_compute_donation_config_warning",
        help="Pending configuration of the donation warehouse of a draft donation.",
    )

    @api.depends(
        "is_donation", "state", "picking_type_id.warehouse_id.is_donation_warehouse",
        "company_id.donation_account_id", "company_id.donation_expense_account_ids",
        "company_id.donation_income_account_ids",
    )
    def _compute_donation_config_warning(self):
        for picking in self:
            warehouse = picking.picking_type_id.warehouse_id
            picking.donation_config_warning = (
                warehouse.donation_config_warning
                if picking.is_donation and picking.state == "draft" and warehouse
                else False
            )

    def action_open_donation_settings(self):
        return self.env["stock.warehouse"].action_open_donation_settings()

    @api.depends("company_id.donation_income_account_ids")
    def _compute_has_donation_income_accounts(self):
        for picking in self:
            picking.has_donation_income_accounts = bool(picking.company_id.donation_income_account_ids)

    @api.depends("is_donation")
    def _compute_picking_type_domain(self):
        """The donation operation types are offered only to the pickings that
        already are donations (the Donations menu and the card of the type
        mark them). A regular picking does not offer them: it would not be
        marked as a donation, and would skip its recipient, reason and
        documents."""
        super()._compute_picking_type_domain()
        for picking in self.filtered(lambda p: not p.is_donation):
            domain = literal_eval(picking.picking_type_domain or "[]")
            domain.append(("is_donation_picking_type", "=", False))
            picking.picking_type_domain = str(domain)

    @api.depends("sale_id.is_donation")
    def _compute_is_donation(self):
        """Pickings of a donation sale order are donations. Pickings without
        a sale order keep the value they already have (the Donations menu
        sets it through `default_get`)."""
        for picking in self:
            if picking.sale_id:
                picking.is_donation = picking.sale_id.is_donation
            else:
                picking.is_donation = picking.is_donation

    @api.depends("is_donation")
    def _compute_match_guide_dispatch_domain(self):
        """A donation delivery has its own certificate, which replaces the
        dispatch guide: it is not listed in the dispatch guides."""
        super()._compute_match_guide_dispatch_domain()
        for picking in self.filtered("is_donation"):
            picking.match_guide_dispatch_domain = False

    @api.model
    def default_get(self, fields_list):
        """Mark the picking as a donation when it is created from the
        Donations menu.

        The menu passes `donation_menu` instead of `default_is_donation`
        because every `default_*` key of an action context is propagated to
        all the records created from it, including the stock valuation
        journal entries, which must not inherit the donation mark."""
        res = super().default_get(fields_list)
        if self.env.context.get("donation_menu") and "is_donation" in fields_list:
            res["is_donation"] = True
        elif "is_donation" in fields_list and not res.get("is_donation"):
            # A new picking opened from the card of a donation operation type
            # (the "New" button fixes `default_picking_type_id` with its type).
            picking_type = self.env["stock.picking.type"].browse(
                self.env.context.get("default_picking_type_id") or []
            ).exists()
            if picking_type.is_donation_picking_type:
                res["is_donation"] = True
        return res

    @api.depends("is_donation", "is_dispatch_guide", "operation_code", "location_dest_id")
    def _compute_allowed_reason_ids(self):
        """A donation delivery uses the 'Donation' transfer reason (the
        inventory book classifies the movement by its code). The reason is
        added to the allowed ones, not substituted: the base computation
        rewrites any reason that is not in the allowed list."""
        super()._compute_allowed_reason_ids()
        donation_reason = self._get_donation_transfer_reason()
        if not donation_reason:
            return
        for picking in self:
            if not picking._is_donation_delivery_picking():
                continue
            picking.allowed_reason_ids |= donation_reason
            if picking.transfer_reason_id != donation_reason:
                picking.transfer_reason_id = donation_reason

    @api.model
    def _get_donation_transfer_reason(self):
        return self.env.ref(
            "l10n_ve_stock_account.transfer_reason_donation", raise_if_not_found=False
        )

    def _is_donation_delivery_picking(self):
        """Outgoing donation (with or without sale order): the 'Donation'
        reason does not apply to receipts, the inventory book would count
        them as withdrawals."""
        self.ensure_one()
        return bool(self.is_donation and self.operation_code == "outgoing")

    def _assign_donation_transfer_reason(self):
        """The reason is also assigned after `create`/`write`: when the
        reason arrives in the values (the base gives each new picking the
        default reason of its operation type) the computation of the
        allowed reasons cannot overwrite it."""
        reason = self._get_donation_transfer_reason()
        if not reason:
            return
        for picking in self:
            if picking._is_donation_delivery_picking() and picking.transfer_reason_id != reason:
                picking.transfer_reason_id = reason
            if picking._is_donation_delivery_picking() and reason not in picking.allowed_reason_ids:
                picking.allowed_reason_ids |= reason

    @api.model_create_multi
    def create(self, vals_list):
        pickings = super().create(vals_list)
        pickings._assign_donation_transfer_reason()
        return pickings

    def write(self, vals):
        res = super().write(vals)
        if {"is_donation", "picking_type_id", "sale_id"} & set(vals):
            self._assign_donation_transfer_reason()
        return res

    def button_validate(self):
        for picking in self:
            if (
                picking.is_donation
                and not picking.sale_id
                and picking.picking_type_code == "outgoing"
                and not picking.partner_id
                and not picking.donation_reason
            ):
                raise UserError(_(
                    "You must set the recipient (Contact) or the donation reason "
                    "to validate a donation delivery."
                ))
            if (
                picking.is_donation
                and not picking.sale_id
                and picking.picking_type_code == "outgoing"
            ):
                errors = picking._get_donation_delivery_config_errors()
                if errors:
                    raise UserError("\n".join(errors))
            if (
                picking.is_donation
                and not picking.sale_id
                and picking.picking_type_code == "incoming"
                # Without received donations accounts the receipt is checked
                # as any other receipt: the company does not receive donations.
                and picking.company_id.donation_income_account_ids
            ):
                if not picking.partner_id:
                    raise UserError(_(
                        "You must set the donor (Receive From) to validate a donation reception."
                    ))
                errors = picking._get_donation_receipt_config_errors()
                if errors:
                    raise UserError("\n".join(errors))
                errors = picking._get_donation_declared_value_errors()
                if errors:
                    raise UserError("\n".join(errors))
            elif (
                picking.is_donation
                and not picking.sale_id
                and picking.picking_type_code == "incoming"
                and (
                    picking.donation_support_type
                    or picking.donation_support_attachment_ids
                    or any(move._has_donation_value_data() for move in picking.move_ids)
                )
            ):
                # The values would be ignored in silence: the company does not
                # receive donations, its receptions are valued as any other.
                raise UserError(_(
                    "The company has no received donations accounts: the declared value, the "
                    "support and the mark «No Reliable Value» only are for a company that "
                    "receives donations. Set the accounts in the settings, or clear them."
                ))
        return super().button_validate()

    def _has_real_time_valuation_moves(self):
        """Whether some non-cancelled move is of a storable product with
        automated (real_time) valuation, i.e. whether the picking generates
        valuation journal entries (the stock valuation skips the products that
        are not storable). The valuation mode is company dependent: it is read
        with the company of the picking, as the stock valuation does
        (`with_company(move.company_id)`), not with the active company of the
        user, which may differ when several companies are enabled."""
        self.ensure_one()
        products = self.move_ids.filtered(
            lambda move: move.state != "cancel"
        ).product_id.with_company(self.company_id)
        return any(
            product.is_storable and product.valuation == "real_time"
            for product in products
        )

    def _get_donation_delivery_config_errors(self):
        """Return the list of messages describing why the configuration of
        this donation delivery is not coherent (empty if it is).

        The valuation journal entry of the delivery is determined by the
        configuration, not forced by the donation hook: the stock valuation
        takes the debit account from the destination location, which must be
        an `inventory` location. Its valuation account is required only when
        a move has a product with automated (real_time) valuation: otherwise
        the delivery generates no valuation entry. Extension point: other
        modules append their own checks with `super()`."""
        self.ensure_one()
        errors = []
        moves = self.move_ids.filtered(lambda move: move.state != "cancel")
        locations = self.location_dest_id | moves.location_dest_id
        is_real_time = self._has_real_time_valuation_moves()
        for location in locations:
            if location.usage != "inventory":
                # The account of a location that is not a donation destination
                # is not evaluated: the destination itself must be changed.
                errors.append(_(
                    "The destination %(location)s of a donation delivery is not of type "
                    "Inventory Loss. Change the Destination Location of the delivery (or the "
                    "Default Destination Location of its operation type) to an Inventory Loss "
                    "location, e.g. the default destination of the donation operation type.",
                    location=location.display_name,
                ))
            elif is_real_time and not location.valuation_account_id:
                errors.append(_(
                    "The destination location %(location)s of a donation delivery has no "
                    "Stock Valuation Account. Set it in Inventory > Configuration > "
                    "Locations, in the Accounting Information section of the location.",
                    location=location.display_name,
                ))
            elif is_real_time and location.valuation_account_id in self.company_id.donation_income_account_ids:
                errors.append(_(
                    "The Stock Valuation Account %(account)s of the destination location "
                    "%(location)s is a received donations account: a donation delivery cannot "
                    "use it. Use as destination the location of the donations given (an "
                    "Inventory Loss location whose Stock Valuation Account is the donation "
                    "expense account).",
                    account=location.valuation_account_id.display_name,
                    location=location.display_name,
                ))
            elif (
                is_real_time
                and self.company_id.donation_expense_account_ids
                and location.valuation_account_id not in self.company_id.donation_expense_account_ids
            ):
                errors.append(_(
                    "The Stock Valuation Account %(account)s of the destination location "
                    "%(location)s is not a donation expense account. Set one of them "
                    "(%(accounts)s) in Inventory > Configuration > Locations.",
                    account=location.valuation_account_id.display_name,
                    location=location.display_name,
                    accounts=", ".join(self.company_id.donation_expense_account_ids.mapped("display_name")),
                ))
        errors += self._get_donation_market_value_errors()
        return errors

    def _get_donation_market_value_errors(self):
        """The unit market value of each line of a donation delivery is required
        and cannot be lower than the unit cost of the line. The check does not
        depend on «Create Invoice»: it applies to every donation delivery."""
        self.ensure_one()
        errors = []
        precision = self.env["decimal.precision"].precision_get("Product Price")
        currency = self.company_id.currency_id
        for move in self.move_ids.filtered(lambda m: m.state != "cancel"):
            if float_compare(move.donation_market_value, 0.0, precision_digits=precision) <= 0:
                errors.append(_(
                    "The Unit Market Value of the product %(product)s is missing. It is required "
                    "in every donation delivery, even if «Create Invoice» is not used: the delivery "
                    "is not validated until it is set in the Unit Market Value column of its line.",
                    product=move.product_id.display_name,
                ))
                continue
            cost = move._get_donation_unit_cost()
            if float_compare(move.donation_market_value, cost, precision_digits=precision) < 0:
                errors.append(_(
                    "The Unit Market Value of the product %(product)s (%(value)s) is lower than its "
                    "unit cost (%(cost)s). It is required in every donation delivery, even if "
                    "«Create Invoice» is not used: the delivery is not validated until it is "
                    "corrected in the Unit Market Value column of its line. It is proposed with the "
                    "sales price of the product: if that price is lower than the cost, update it "
                    "for the next deliveries.",
                    product=move.product_id.display_name,
                    value=format_amount(self.env, move.donation_market_value, currency),
                    cost=format_amount(self.env, cost, currency),
                ))
        return errors

    def _get_donation_declared_value_errors(self):
        """Why the value of this donation reception is not documented (empty if
        it is): the support (its type and a document) and, in each line, a
        declared unit value greater than 0 or, as the exception, the mark «No
        Reliable Value» with its justification, which is not allowed for a
        product that is bought, nor for one with a valued stock or a standard
        cost (it would change the cost of the units it already has).
        Extension point: other modules append their own checks with `super()`."""
        self.ensure_one()
        errors = []
        # What is not valued (a product that is not storable) is not checked.
        moves = self.move_ids.filtered(lambda m: m.state != "cancel" and m.product_id.is_storable)
        if moves and (not self.donation_support_type or not self.donation_support_attachment_ids):
            errors.append(_(
                "You must set the support type and attach the support document of the "
                "declared value to validate a donation reception."
            ))
        for move in moves:
            product = move.product_id.display_name
            if move.donation_no_reliable_value:
                if not (move.donation_no_value_reason or "").strip():
                    errors.append(_(
                        "The line of %(product)s has no reliable value: write the justification.",
                        product=product,
                    ))
                if move.product_id.purchase_ok:
                    errors.append(_(
                        "%(product)s can be bought: its line cannot be marked «No Reliable Value», "
                        "it would change its average cost.",
                        product=product,
                    ))
                # The units without value would dilute the average cost of the stock
                # (or show up valued at the standard cost, with no entry).
                valued = move.product_id.with_company(self.company_id)
                if not valued.currency_id.is_zero(valued.standard_price) and (
                    valued.cost_method == "standard"
                    or valued.uom_id.compare(valued.qty_available, 0) > 0
                ):
                    errors.append(_(
                        "%(product)s already has a valued stock or a standard cost: its line "
                        "cannot be marked «No Reliable Value», it would change the cost of the "
                        "units it already has.",
                        product=product,
                    ))
            elif not move._has_declared_donation_price():
                errors.append(_(
                    "The declared unit value of %(product)s must be greater than 0. If its value "
                    "is not reliable, mark the line «No Reliable Value» and justify it.",
                    product=product,
                ))
        return errors

    def _get_donation_receipt_config_errors(self):
        """Return the list of messages describing why the configuration of
        this donation receipt is not coherent (empty if it is).

        The valuation journal entry of the receipt is determined by the
        configuration: when the origin location has a valuation account the
        stock valuation credits it, so the origin must be an `inventory`
        location whose account is one of the received donations accounts of
        the company, which is what identifies the income of the donation.
        Only required when a move has a product with automated (real_time)
        valuation: otherwise the receipt generates no valuation entry.
        Extension point: other modules append their own checks with
        `super()`."""
        self.ensure_one()
        errors = []
        income_accounts = self.company_id.donation_income_account_ids
        if not income_accounts or not self._has_real_time_valuation_moves():
            return errors
        moves = self.move_ids.filtered(lambda move: move.state != "cancel")
        for location in self.location_id | moves.location_id:
            if location.usage != "inventory":
                # The account of a location that is not an inventory one is
                # not evaluated: the origin itself must be changed.
                errors.append(_(
                    "The origin %(location)s of a donation reception must be an Inventory Loss "
                    "location (the Odoo type for the virtual counterpart of the stock that "
                    "enters without a vendor: it does not mean a loss), e.g. \"Donations "
                    "received\". Change the origin of the reception.",
                    location=location.display_name,
                ))
            elif not location.valuation_account_id:
                errors.append(_(
                    "The origin %(location)s of a donation reception has no Stock Valuation "
                    "Account. Use as origin a received donations location (type Inventory "
                    "Loss, the only type that allows an account; it does not mean a loss) and "
                    "set its Loss Account with one of the received donations accounts "
                    "(%(accounts)s), in Inventory > Configuration > Locations.",
                    location=location.display_name,
                    accounts=", ".join(income_accounts.mapped("display_name")),
                ))
            elif location.valuation_account_id not in income_accounts:
                errors.append(_(
                    "The Stock Valuation Account %(account)s of the origin %(location)s is not a "
                    "received donations account. Set one of them (%(accounts)s) in Inventory > "
                    "Configuration > Locations.",
                    account=location.valuation_account_id.display_name,
                    location=location.display_name,
                    accounts=", ".join(income_accounts.mapped("display_name")),
                ))
        return errors

    def _get_donation_product_lines(self):
        """Per-line detail (code, description, qty, uom, lot, expiration,
        cost) -- from the value stored in the stock move
        (`stock.move.value`), not `product_id.standard_price`, so reprinting
        always gives the same number.

        `expiration_date` is resolved here (not in the shared report
        sub-template): `stock.lot.expiration_date` only exists when
        `product_expiry` is installed, an optional dependency this module
        does not require. It is formatted with `format_datetime` (user's
        language/timezone), with `dt_format=False` so it uses the user's
        language date/time format -- same style `t-field` would use
        elsewhere in this same document -- rather than left as a raw
        datetime; the shared template only does `t-out` on the
        already-resolved value, not `t-field`."""
        self.ensure_one()
        data = []
        for line in self.move_line_ids:
            move = line.move_id
            valued_qty = move._get_valued_qty() if move.state == "done" else 0.0
            unit_cost = abs(move.value / valued_qty) if valued_qty else 0.0
            total_value = unit_cost * line.quantity_product_uom
            # The goods of a donation reception are shown with the value that
            # the donor documents (the declared one) and not with the cost of
            # the system; a line without a reliable value is shown as such.
            # The reception that were validated before keep the value they
            # were valued with (`move.value`).
            declared = move.state == "done" and move._is_donation_reception_value_move() and move._has_donation_value_data()
            no_value = declared and move.donation_no_reliable_value
            if declared and not no_value:
                unit_cost = move.donation_price_unit
                total_value = move.company_id.currency_id.round(unit_cost * line.quantity)
            elif no_value:
                unit_cost = total_value = 0.0
            expiration_date = (
                format_datetime(self.env, line.lot_id.expiration_date, dt_format=False)
                if line.lot_id and "expiration_date" in line.lot_id._fields and line.lot_id.expiration_date
                else False
            )
            data.append({
                "line": line,
                "unit_cost": unit_cost,
                "total_value": total_value,
                "declared": declared,
                "no_value": no_value,
                "expiration_date": expiration_date,
            })
        return data

    def _get_donation_grand_total(self):
        self.ensure_one()
        return sum(row["total_value"] for row in self._get_donation_product_lines())

    def _get_donation_goods_data(self):
        """The goods of the document (product lines, their total at cost and
        the amounts), computed once for the report."""
        self.ensure_one()
        lines = self._get_donation_product_lines()
        total = sum(row["total_value"] for row in lines)
        return {
            "lines": lines,
            "total": total,
            "amounts": self._get_donation_picking_amounts(total),
            "declared": any(row["declared"] for row in lines),
        }

    def _get_donation_picking_amounts(self, total=None):
        """Amounts of the document of a picking (the Donation Receipt of a delivery
        and the Donation Certificate of a receipt): the cost of ALL its goods
        (`total`, see `_get_donation_grand_total`) and its equivalent in the
        alternate currency. The rate is the one stored in its first posted
        valuation entry, so that a reprint always gives the same numbers; a
        picking without valuation entries (no product with automated
        valuation) takes the rate of its date, and without a rate the
        equivalent is omitted. The equivalent is the total at that rate (the
        entries only value part of the goods)."""
        self.ensure_one()
        if total is None:
            total = self._get_donation_grand_total()
        company = self.company_id
        entry = self.move_ids.account_move_id.filtered(lambda move: move.state == "posted")[:1]
        if entry:
            foreign_currency = entry.foreign_currency_id
            foreign_rate, foreign_inverse_rate = entry.foreign_rate, entry.foreign_inverse_rate
        else:
            foreign_currency = company.foreign_currency_id
            rates = (
                self.env["res.currency.rate"].with_company(company).compute_rate(
                    foreign_currency.id, self._get_donation_document_date(), raise_if_not_found=False
                ) if foreign_currency else {}
            )
            foreign_rate = rates.get("foreign_rate", 0.0)
            foreign_inverse_rate = rates.get("foreign_inverse_rate", 0.0)
        return self.env["account.move"]._compute_donation_amounts(
            company.currency_id,
            foreign_currency,
            total,
            total * foreign_inverse_rate,
            foreign_rate,
            foreign_inverse_rate,
        )

    def _get_donation_beneficiary(self):
        """Contact of the beneficiary of a donation delivery (the donor, in a
        receipt): the contact of the picking."""
        self.ensure_one()
        return self.partner_id

    def _get_donation_document_date(self):
        """Local date of the document: the date it was done."""
        self.ensure_one()
        return fields.Date.context_today(self, self.date_done or self.scheduled_date)

    donation_withdrawal_move_id = fields.Many2one(
        "account.move",
        string="Donation Withdrawal Document",
        compute="_compute_donation_withdrawal_move_id",
        help="Fiscal document (invoice in the name of the company) of the inventory "
        "withdrawal by donation of this delivery, if it was created.",
    )

    def _compute_donation_withdrawal_move_id(self):
        for picking in self:
            picking.donation_withdrawal_move_id = self.env["account.move"].sudo().search([
                ("is_donation_withdrawal", "=", True),
                ("picking_ids", "in", picking.id),
                ("state", "!=", "cancel"),
            ], limit=1)

    donation_withdrawal_reference = fields.Char(
        string="Donation Withdrawal Reference",
        compute="_compute_donation_withdrawal_reference",
        help="Number and control number of the withdrawal document, to show them in the receipt.",
    )

    @api.depends("donation_withdrawal_move_id")
    def _compute_donation_withdrawal_reference(self):
        # sudo: the receipt is printed by stock users, who may not have access
        # to the accounting documents; they only need the reference of it.
        for picking in self:
            move = picking.donation_withdrawal_move_id.sudo()
            picking.donation_withdrawal_reference = (
                (move.name or "") + (" / %s" % move.correlative if move.correlative else "")
                if move else False
            )

    def _is_donation_withdrawal_candidate(self):
        self.ensure_one()
        return bool(
            self.is_donation
            and not self.sale_id
            and self.picking_type_code == "outgoing"
        )

    def create_invoice(self):
        """In a donation delivery the invoice is the document of the inventory
        withdrawal (in the name of the company), not a sale."""
        withdrawals = self.filtered(lambda p: p._is_donation_withdrawal_candidate())
        if not withdrawals:
            return super().create_invoice()
        others = self - withdrawals
        invoices = super(StockPicking, others).create_invoice() if others else self.env["account.move"]
        if self.env.context.get("donation_withdrawal_manual_only"):
            # The withdrawal document is a fiscal decision of the user (the
            # button), it is not issued by the invoicing cron.
            return invoices
        for picking in withdrawals:
            invoices |= picking._create_donation_withdrawal_invoice()
        return invoices

    def _create_invoices_from_pickings(self):
        return super(
            StockPicking, self.with_context(donation_withdrawal_manual_only=True)
        )._create_invoices_from_pickings()

    @api.depends("move_ids.donation_market_value", "move_ids.state")
    def _compute_button_visibility(self):
        """A done donation delivery whose lines have no market value (e.g. it
        was validated before the value existed) cannot create the withdrawal
        document: the button would only raise an error."""
        super()._compute_button_visibility()
        for picking in self:
            if not (picking.show_create_invoice and picking._is_donation_withdrawal_candidate()):
                continue
            done_moves = picking.move_ids.filtered(lambda m: m.state == "done")
            if any(
                float_is_zero(m.donation_market_value, precision_digits=self.env["decimal.precision"].precision_get("Product Price"))
                for m in done_moves
            ):
                picking.show_create_invoice = False

    def _get_donation_withdrawal_errors(self):
        """Why the document of the withdrawal cannot be created (empty if it can)."""
        self.ensure_one()
        errors = []
        if self.state != "done":
            errors.append(_("The donation delivery must be validated to create the withdrawal document."))
        if self.donation_withdrawal_move_id:
            errors.append(_("The delivery already has a withdrawal document: %s.", self.donation_withdrawal_move_id.display_name))
        if not self.get_customer_journal():
            errors.append(_("Please configure the journal from settings"))
        errors += self._get_donation_market_value_errors()
        return errors

    def _prepare_donation_withdrawal_lines(self):
        self.ensure_one()
        company = self.company_id
        lines = []
        for move in self.move_ids.filtered(lambda m: m.state == "done" and m.quantity):
            product = move.product_id.with_company(company)
            account = product._get_product_accounts()["income"]
            if not account:
                raise UserError(_(
                    "Please configure the income account for the product '%s' or its category.",
                    product.display_name,
                ))
            taxes = product.taxes_id.filtered(lambda tax: tax.company_id == company)
            lines.append(Command.create({
                "name": move.description_picking or product.display_name,
                "product_id": product.id,
                "product_uom_id": move.product_uom.id,
                "quantity": move.quantity,
                "price_unit": move.donation_market_value,
                "account_id": account.id,
                "tax_ids": [Command.set(taxes.ids)],
                "from_picking_line": True,
            }))
        return lines

    def _create_donation_withdrawal_invoice(self):
        """Create and post the fiscal document of the inventory withdrawal by
        donation: an invoice in the name of the company (so it takes a control
        number and goes to the Sales Book) at the market value, and the closing
        entry that cancels its receivable against the income. The net effect is
        only the VAT entry: Debit the configured expense account / Credit the
        output VAT. An exempt withdrawal nets to zero."""
        self.ensure_one()
        errors = self._get_donation_withdrawal_errors()
        if errors:
            raise UserError("\n".join(errors))
        company = self.company_id
        lines = self._prepare_donation_withdrawal_lines()
        if not lines:
            raise UserError(_("The delivery has no quantity done to create the withdrawal document."))
        has_vat = any(
            tax.amount
            for move in self.move_ids.filtered(lambda m: m.state == "done" and m.quantity)
            for tax in move.product_id.with_company(company).taxes_id.filtered(lambda t: t.company_id == company)
        )
        if has_vat and not company.donation_withdrawal_vat_account_id:
            raise UserError(_(
                "Set the Donation Withdrawal VAT Expense Account in Settings > Dispatch Guide "
                "Settings to create the withdrawal document of a taxed product."
            ))
        journal = self.get_customer_journal()
        invoice = self.env["account.move"].with_company(company).create({
            "move_type": "out_invoice",
            "partner_id": company.partner_id.id,
            "journal_id": journal.id,
            "currency_id": company.currency_id.id,
            "invoice_origin": self.name,
            "payment_reference": self.name,
            "narration": _("Inventory withdrawal by donation"),
            "invoice_line_ids": lines,
            "picking_ids": [Command.set(self.ids)],
            "transfer_ids": [Command.set(self.ids)],
            "from_picking": True,
            "is_donation_withdrawal": True,
        })
        invoice.with_context(move_action_post_alert=True).action_post()
        invoice._create_donation_withdrawal_closing_entry()
        self.write({"state_guide_dispatch": "invoiced"})
        self._update_order_sale_invoiced()
        self.invalidate_recordset(["donation_withdrawal_move_id"])
        return invoice

    def print_donation_certificate(self):
        """The certificate of a donation reception (goods), delivered to the
        donor."""
        self.ensure_one()
        if not (self.is_donation and not self.sale_id and self.picking_type_code == "incoming"):
            raise UserError(_(
                "This picking is not a donation reception: only those have a Donation "
                "Certificate. A donation delivery has a Donation Receipt."
            ))
        if not self.company_id.donation_income_account_ids:
            raise UserError(_(
                "The company has no received donations accounts: set them in the "
                "settings to receive donations and print their Donation Certificate."
            ))
        if self.state != "done":
            raise UserError(_("The Donation Certificate is printed once the reception is done."))
        return self.env.ref("l10n_ve_donation.action_donation_certificate_stock_picking").report_action(self)

    def print_donation_receipt(self):
        """The receipt of a donation delivery (goods), delivered to the
        beneficiary. A donation reception (incoming) has a certificate
        instead."""
        self.ensure_one()
        if self.is_donation and not self.sale_id and self.picking_type_code == "incoming":
            raise UserError(_(
                "This picking is a donation reception: its document is the Donation Certificate."
            ))
        if not (self.is_donation and not self.sale_id and self.picking_type_code == "outgoing"):
            raise UserError(_(
                "This picking is not a donation delivery: only those have a Donation Receipt."
            ))
        if self.state != "done":
            raise UserError(_("The Donation Receipt is printed once the delivery is done."))
        return self.env.ref("l10n_ve_donation.action_donation_receipt_stock_picking").report_action(self)
