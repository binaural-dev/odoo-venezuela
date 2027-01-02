from odoo import models, fields, api, _
from odoo.exceptions import UserError, ValidationError

class StockWarehouse(models.Model):
    _inherit = "stock.warehouse"

    is_donation_warehouse = fields.Boolean(
        string="Donation Warehouse",
        default=False,
        help="Indicates if this warehouse is used for donation purposes.",
    )

    readonly_is_donation_warehouse = fields.Boolean(
        string="Readonly Donation Warehouse",
        compute="_compute_readonly_is_donation_warehouse",
    )

    def _compute_readonly_is_donation_warehouse(self):
        for warehouse in self:
            warehouse.readonly_is_donation_warehouse = warehouse.is_donation_warehouse

    @api.constrains("is_donation_warehouse", "company_id")
    def _check_unique_donation_warehouse(self):
        for record in self:
            if not record.is_donation_warehouse:
                continue
            
            domain = [
                ("id", "!=", record.id),
                ("is_donation_warehouse", "=", True),
                ("company_id", "=", record.company_id.id),
            ]
            
            if "subsidiary_id" in record._fields:
                domain.append(("subsidiary_id", "=", record.subsidiary_id.id))
            
            if self.search_count(domain) > 0:
                raise ValidationError(_("There can only be one donation warehouse per company/subsidiary."))

    donation_config_warning = fields.Text(
        string="Pending Donation Configuration",
        compute="_compute_donation_config_warning",
    )

    # ------------------------------------------------------------------
    # Pending configuration notice
    # ------------------------------------------------------------------
    def _get_inventory_adjustment_location(self, required=True):
        """The Inventory adjustment location of the company of the warehouse:
        the parent of the donation locations. They are outside the warehouse
        because the ones inside are added to the On Hand quantity (what is
        received would subtract from it and what is delivered would add)."""
        self.ensure_one()
        Location = self.env["stock.location"]
        default = self.env["ir.default"]._get(
            "product.template", "property_stock_inventory", company_id=self.company_id.id
        )
        location = Location.browse(default).exists() if default else Location
        if not location:
            location = Location.search([
                ("usage", "=", "inventory"),
                ("location_id", "=", False),
                ("company_id", "in", (self.company_id.id, False)),
            ], order="company_id", limit=1)
        if not location and required:
            raise UserError(_(
                "The company %s has no Inventory adjustment location, where the donation "
                "locations are created.", self.company_id.display_name,
            ))
        return location

    def _get_donation_location_name(self, name):
        """The name carries the code of the warehouse, to tell them apart when
        there are several donation warehouses under the same parent."""
        self.ensure_one()
        return "%s - %s" % (self.code, name)

    def _is_inside_warehouse(self, location):
        self.ensure_one()
        return bool(
            location.parent_path
            and self.view_location_id.parent_path
            and location.parent_path.startswith(self.view_location_id.parent_path)
        )

    def _is_own_donation_location(self, location):
        """A location created by the Create Donation Operations button for
        this warehouse: under Inventory adjustment and named with its code.
        It is the only kind that is archived when the warehouse is unmarked
        (the others may be shared with other warehouses)."""
        self.ensure_one()
        return bool(
            location
            and location.usage == "inventory"
            and location.location_id
            and location.location_id == self._get_inventory_adjustment_location(required=False)
            and location.name in (
                self._get_donation_location_name("Donaciones entregadas"),
                self._get_donation_location_name("Donaciones recibidas"),
            )
        )

    def _get_donation_accounts(self, outgoing):
        """The accounts that the company configured for the donations: the
        expense ones for the delivery, the income ones for the reception."""
        self.ensure_one()
        company = self.company_id
        if outgoing:
            return company.donation_expense_account_ids | company.donation_account_id
        return company.donation_income_account_ids

    def _is_donation_location(self, location, outgoing):
        """The location can be the donation location of an operation type of
        this warehouse: an own one (under Inventory adjustment) or any other
        Inventory Loss location outside the warehouse, shared or not, whose
        account is one of those configured for the donations. The locations without account or with another one
        (Partners/Vendors, Customers, the generic Inventory adjustment...)
        are rejected."""
        self.ensure_one()
        if not location or self._is_inside_warehouse(location):
            # Inside the warehouse it is added to the On Hand quantity.
            return False
        if self._is_own_donation_location(location):
            return True
        return bool(
            location.usage == "inventory"
            and location.valuation_account_id
            and location.valuation_account_id in self._get_donation_accounts(outgoing)
        )

    def _get_donation_missing_configuration(self):
        """Return the list of configuration items of the donation warehouse
        that are still pending: the accounts of the company (In-Kind Donation
        Expense Account, Received Donations Accounts) and, for the donation
        location of each operation type (the destination of the delivery and
        the origin of the reception), that it is a donation location of the
        warehouse and that its account is set and is a coherent one: an expense
        account for the delivery, one of the received donations accounts for
        the reception. It is not a stored field: it is evaluated when it is
        read, so it follows the accounts of the locations without depending on
        them."""
        self.ensure_one()
        missing = []
        company = self.company_id
        if not company.donation_account_id:
            missing.append(_("the In-Kind Donation Expense Account of the company"))
        income_accounts = company.donation_income_account_ids
        if not income_accounts:
            missing.append(_("the Received Donations Accounts of the company"))
        expense_accounts = company.donation_expense_account_ids
        for picking_type in self._get_donation_picking_types():
            outgoing = picking_type.code == "outgoing"
            location = (
                picking_type.default_location_dest_id if outgoing
                else picking_type.default_location_src_id
            )
            if not self._is_donation_location(location, outgoing):
                missing.append(_(
                    "a donation location for the operation type %(type)s (the location "
                    "%(location)s is not one; use the Create Donation Operations button)",
                    type=picking_type.display_name,
                    location=location.display_name or _("empty"),
                ))
                continue
            account = location.valuation_account_id
            if not account:
                missing.append(_("the account of the location %s", location.display_name))
            elif outgoing and (
                account in income_accounts
                or (expense_accounts and account not in expense_accounts)
            ):
                missing.append(_(
                    "the account of the location %s, which is not a donation expense account",
                    location.display_name,
                ))
            elif not outgoing and income_accounts and account not in income_accounts:
                missing.append(_(
                    "the account of the location %s, which is not one of the Received "
                    "Donations Accounts", location.display_name,
                ))
        return missing

    @api.depends(
        "is_donation_warehouse",
        "company_id.donation_account_id",
        "company_id.donation_expense_account_ids",
        "company_id.donation_income_account_ids",
    )
    def _compute_donation_config_warning(self):
        for warehouse in self:
            missing = (
                warehouse._get_donation_missing_configuration()
                if warehouse.is_donation_warehouse and warehouse.id
                else []
            )
            warehouse.donation_config_warning = (
                _("Donation configuration pending: %s.", ", ".join(missing))
                if missing
                else False
            )

    def action_open_donation_settings(self):
        """Open the Binaural settings, where the donation accounts are set."""
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "base_setup.action_general_configuration"
        )
        action["context"] = {"module": "l10n_ve_base", "bin_size": False}
        return action

    # ------------------------------------------------------------------
    # Donation operation types and locations
    # ------------------------------------------------------------------
    def _get_donation_picking_types(self):
        """Donation operation types of the warehouse, archived ones included."""
        self.ensure_one()
        return self.env["stock.picking.type"].with_context(active_test=False).search([
            ("warehouse_id", "=", self.id),
            ("is_donation_picking_type", "=", True),
        ])

    def _get_donation_location_vals(self, name, valuation_account):
        self.ensure_one()
        return {
            "name": name,
            "usage": "inventory",
            "location_id": self._get_inventory_adjustment_location().id,
            "company_id": self.company_id.id,
            # Always explicit: the empty account is respected by the
            # initial-account suggestion of stock.location.
            "valuation_account_id": valuation_account.id if valuation_account else False,
        }

    def _get_donation_received_account(self):
        """The received donations account, only when the company has one."""
        accounts = self.company_id.donation_income_account_ids
        return accounts if len(accounts) == 1 else self.env["account.account"]

    def _create_donation_operations(self):
        """Create what the donation warehouse needs: two Inventory Loss
        locations and the delivery and reception operation types. What
        already exists (also archived) is reused and reactivated, never
        duplicated, so it only completes what is missing."""
        Location = self.env["stock.location"].with_context(active_test=False)
        PickingType = self.env["stock.picking.type"]
        for warehouse in self:
            if not warehouse.is_donation_warehouse:
                continue
            company = warehouse.company_id
            picking_types = warehouse._get_donation_picking_types()
            specs = (
                ("outgoing", "Entrega de Donaciones", "EDON", "Donaciones entregadas",
                 company.donation_account_id),
                ("incoming", "Donaciones Recibidas", "RDON", "Donaciones recibidas",
                 warehouse._get_donation_received_account()),
            )
            for code, type_name, seq_code, loc_name, account in specs:
                picking_type = picking_types.filtered(lambda t: t.code == code)[:1]
                location_field = (
                    "default_location_dest_id" if code == "outgoing" else "default_location_src_id"
                )
                location = picking_type[location_field] if picking_type else Location
                outgoing = code == "outgoing"
                location_name = warehouse._get_donation_location_name(loc_name)
                adjustment = warehouse._get_inventory_adjustment_location()
                if location and not warehouse._is_donation_location(location, outgoing):
                    if location.usage == "inventory" and warehouse._is_inside_warehouse(location):
                        # Inside the warehouse it is added to the On Hand
                        # quantity: it is moved under Inventory adjustment,
                        # keeping its account and its movements.
                        location.write({"location_id": adjustment.id, "name": location_name})
                    else:
                        # Not a donation location (e.g. Partners/Vendors or
                        # the generic Inventory adjustment, shared with the
                        # whole company): it is replaced by the own one,
                        # never reused nor given a donation account.
                        location = Location
                if not location:
                    location = Location.search([
                        ("usage", "=", "inventory"),
                        ("name", "=", location_name),
                        ("location_id", "=", adjustment.id),
                        ("company_id", "=", company.id),
                    ], limit=1)
                if not location:
                    location = Location.create(
                        warehouse._get_donation_location_vals(location_name, account)
                    )
                elif not location.active:
                    location.active = True
                if account and not location.valuation_account_id:
                    # Completes an empty account, never overwrites one: a
                    # change of the account of the company is not propagated
                    # to a location that already has one (it would change
                    # the account of movements not yet closed).
                    location.valuation_account_id = account
                if picking_type:
                    if not picking_type.active:
                        picking_type.active = True
                    if picking_type[location_field] != location:
                        picking_type[location_field] = location
                    continue
                vals = {
                    "name": type_name,
                    "code": code,
                    "sequence_code": "%s/%s/" % (warehouse.code, seq_code),
                    "warehouse_id": warehouse.id,
                    "company_id": company.id,
                    "is_donation_picking_type": True,
                }
                if code == "outgoing":
                    vals.update(
                        default_location_src_id=warehouse.lot_stock_id.id,
                        default_location_dest_id=location.id,
                    )
                else:
                    vals.update(
                        default_location_src_id=location.id,
                        default_location_dest_id=warehouse.lot_stock_id.id,
                    )
                PickingType.create(vals)

    def action_create_donation_operations(self):
        """Complete the operation types and locations of an already marked
        donation warehouse."""
        for warehouse in self:
            if not warehouse.is_donation_warehouse:
                raise UserError(_("Mark the warehouse as a donation warehouse first."))
        self._create_donation_operations()
        return True

    def _archive_donation_operations(self):
        """Archive the operation types of the warehouse and the donation
        locations that have no movements. A location with movements stays
        active: the periodic inventory closing of the core searches the
        locations without archived ones, so archiving it would leave the
        donations already made, and not yet closed, out of the closing (their
        value would go to the inventory variation)."""
        Move = self.env["stock.move"].sudo()
        for warehouse in self:
            picking_types = warehouse._get_donation_picking_types()
            locations = (
                picking_types.filtered(lambda t: t.code == "outgoing").default_location_dest_id
                | picking_types.filtered(lambda t: t.code == "incoming").default_location_src_id
            ).filtered(warehouse._is_own_donation_location)
            # A cancelled move did not move anything: it does not count.
            moves = Move.search([
                ("state", "!=", "cancel"),
                "|",
                ("location_id", "in", locations.ids),
                ("location_dest_id", "in", locations.ids),
            ])
            used = moves.location_id | moves.location_dest_id
            picking_types.active = False
            (locations - used).active = False

    def _check_no_pending_donation_pickings(self):
        picking_types = self.env["stock.picking.type"]
        for warehouse in self:
            picking_types |= warehouse._get_donation_picking_types()
        # sudo: the count must include the transfers of every branch, whatever
        # the record rules of the user that unmarks the warehouse.
        pending = self.env["stock.picking"].sudo().search_count([
            ("picking_type_id", "in", picking_types.ids),
            ("state", "not in", ("done", "cancel")),
        ])
        if pending == 1:
            raise UserError(_(
                "The warehouse cannot stop being a donation warehouse: its donation "
                "operation types have 1 pending transfer (neither done nor "
                "cancelled). Validate or cancel it first."
            ))
        if pending:
            raise UserError(_(
                "The warehouse cannot stop being a donation warehouse: its donation "
                "operation types have %(count)s pending transfers (neither done nor "
                "cancelled). Validate or cancel them first.",
                count=pending,
            ))

    @api.model_create_multi
    def create(self, vals_list):
        warehouses = super().create(vals_list)
        warehouses.filtered("is_donation_warehouse")._create_donation_operations()
        return warehouses

    def write(self, vals):
        if "is_donation_warehouse" not in vals:
            return super().write(vals)
        marked = self.filtered(lambda w: not w.is_donation_warehouse) if vals["is_donation_warehouse"] else self.browse()
        unmarked = self.filtered("is_donation_warehouse") if not vals["is_donation_warehouse"] else self.browse()
        unmarked._check_no_pending_donation_pickings()
        result = super().write(vals)
        marked._create_donation_operations()
        unmarked._archive_donation_operations()
        return result
