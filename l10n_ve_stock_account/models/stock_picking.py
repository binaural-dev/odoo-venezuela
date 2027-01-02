import logging
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from odoo.tools.safe_eval import safe_eval
from .res_company import INTERNAL_TRANSFER_REASON_CODES
from datetime import date, datetime, timedelta
import calendar

_logger = logging.getLogger(__name__)

# Campos de transporte que exige la compañía cuando activa
# "Require Transport Data".
TRANSPORT_REQUIRED_FIELDS = (
    "transport_driver_name",
    "transport_driver_vat",
    "transport_vehicle_plate",
)
TRANSPORT_PLATE_FIELDS = ("transport_vehicle_plate", "transport_trailer_plate")
# Prefijos de cédula/RIF que identifican una empresa, un ente publico o un
# consejo comunal (no una persona): no tiene sentido como conductor.
TRANSPORT_DRIVER_VAT_COMPANY_PREFIXES = ("J", "G", "C")
# Grados de la licencia de conducir venezolana.
DRIVER_LICENSE_TYPES = [
    ("1", "1st Degree"),
    ("2", "2nd Degree"),
    ("3", "3rd Degree"),
    ("4", "4th Degree"),
    ("5", "5th Degree"),
]
RETURN_TRANSFER_REASON_TEXT = "Devolución"

# One-time catch-up for this module's heavy store=True fields, see
# StockPicking._l10n_ve_stock_account_batch_recompute_heavy_fields below. Order matters:
# stock.picking's own fields read from sale.order.is_consignation and stock.move.qty_return,
# so those two compute first; account.move and stock.move.line read the picking's own
# (non-computed) guide_number, so they compute last.
HEAVY_RECOMPUTE_DONE_FLAG = "l10n_ve_stock_account.heavy_fields_batch_recomputed_19_0_2_1_14"
HEAVY_RECOMPUTE_PLAN = [
    ("stock.move", ["qty_return"]),
    ("sale.order", ["is_consignation"]),
    (
        "stock.picking",
        [
            "match_guide_dispatch_domain",
            "is_dispatch_guide",
            "is_transfer_between_warehouses",
            "partner_required",
            "is_consignment",
            "type_of_return",
            "dispatch_guide_controls",
            "allowed_reason_ids",
        ],
    ),
    ("account.move", ["guide_number"]),
    ("stock.move.line", ["qty_invoiced", "date_done", "guide_number"]),
]

# (table, column, pg_type) for this module's own heavy store=True fields (HEAVY_RECOMPUTE_PLAN).
# No default/backfill needed here: _l10n_ve_stock_account_protect_heavy_fields recomputes every
# one of these at the end of the same init_models (the one-time catch-up), so a transient NULL
# never survives long enough to be read by this module's data or views.
#
# Why here and not only in migrations/.../pre-10-create_missing_columns.py: Odoo's own
# load_module_graph only runs a module's 'pre' migration scripts `if not new_install`
# (odoo/modules/loading.py) -- on a database where l10n_ve_stock_account installs fresh
# (state 'to install', not 'to upgrade'), that script never runs at all, and _auto_init below
# hits the exact same missing-column crash the migration script was meant to prevent. Creating
# these columns here, in Python, runs unconditionally on both install and upgrade (init_models
# is called either way), independent of module state and of model initialization order.
MISSING_COLUMNS = [
    ("stock_move", "qty_return", "numeric"),
    ("sale_order", "is_consignation", "bool"),
    ("stock_picking", "match_guide_dispatch_domain", "bool"),
    ("stock_picking", "is_dispatch_guide", "bool"),
    ("stock_picking", "is_transfer_between_warehouses", "bool"),
    ("stock_picking", "partner_required", "bool"),
    ("stock_picking", "is_consignment", "bool"),
    ("stock_picking", "type_of_return", "varchar"),
    ("stock_picking", "dispatch_guide_controls", "bool"),
    ("account_move", "guide_number", "varchar"),
    ("stock_move_line", "qty_invoiced", "numeric"),
    ("stock_move_line", "date_done", "timestamp"),
    ("stock_move_line", "guide_number", "varchar"),
]

# (table, column, pg_type, sql_default) for plain (non-compute) fields on OTHER models that the
# heavy computes above read directly: sale.order.is_consignation and stock.picking's own
# allowed_reason_ids both read stock_warehouse.is_consignation_warehouse; stock.picking's
# match_guide_dispatch_domain and is_dispatch_guide both read sale_order.document via
# picking.sale_id. Odoo's own ORM prefetch, not just the one field a compute reads, is what
# crashes here: fetching ANY field of a record prefetches every simple stored column of that
# record's model in the same query (models.py _fetch_field/_fetch_query) -- if that model's own
# _auto_init has not created its columns yet (model init order is not guaranteed across an
# `_inherit`ed model graphed together in the same module), Postgres raises UndefinedColumn one
# level above where MISSING_COLUMNS alone protects.
#
# Unlike MISSING_COLUMNS, these are NOT recomputed afterward -- nothing ever fills them in -- so
# unlike a plain `ADD COLUMN IF NOT EXISTS`, each one also gets its field's own default applied
# and backfilled on existing rows the same way the ORM would on a genuinely new column. Every
# OTHER plain field this module adds to a foreign model (journal ids on res.company,
# invoice_cron_type/time, transport_data_source, res.partner.default_document, etc.) is
# deliberately left out: none of them is read by a HEAVY_RECOMPUTE_PLAN compute, so there is no
# ordering risk, and letting each one's own model `_auto_init` create it, as usual, is what keeps
# its ORM-applied default and backfill intact.
DEPENDENCY_COLUMNS = [
    ("stock_warehouse", "is_consignation_warehouse", "bool", "false"),
    ("sale_order", "document", "varchar", "'invoice'"),
]


class StockPicking(models.Model):
    _inherit = "stock.picking"

    # compute_sudo: el formulario del traslado lo lee siempre, y el usuario de
    # almacén no tiene acceso a account.move.
    invoice_count = fields.Integer(
        string="Invoices",
        compute="_compute_invoice_count",
        compute_sudo=True,
    )
    invoice_ids = fields.Many2many(
        comodel_name="account.move",
        string="Invoices",
        compute="_compute_invoice_ids",
        search="_search_invoice_ids",
        copy=False,
    )
    operation_code = fields.Selection(related="picking_type_id.code")

    is_return = fields.Boolean()

    guide_number = fields.Char(
        tracking=True,
        copy=False,
    )

    match_guide_dispatch_domain = fields.Boolean(
        compute="_compute_match_guide_dispatch_domain",
        store=True,
    )


    state_guide_dispatch = fields.Selection(
        [
            ("to_invoice", "To Invoice"),
            ("invoiced", "Invoiced"),
            ("invoiced_partial", "Partially Invoiced"),
            ("emited", "Emited"),
        ],
        default="to_invoice",
    )

    show_create_invoice = fields.Boolean(compute="_compute_button_visibility")
    show_create_bill = fields.Boolean(compute="_compute_button_visibility")
    show_create_customer_credit = fields.Boolean(compute="_compute_button_visibility")
    show_create_vendor_credit = fields.Boolean(compute="_compute_button_visibility")
    show_create_invoice_internal = fields.Boolean(compute="_compute_button_visibility")

    show_other_causes_transfer_reason = fields.Boolean(compute="_compute_show_other_causes_transfer_reason")

    has_document = fields.Boolean(
        string="Has Document",
        compute="_compute_has_document",
        help="Technical field to check if the related sale order has a document.",
    )

    document = fields.Selection(related="sale_id.document")

    dispatch_note_invoice_names = fields.Char(
        string="Sale Invoices",
        compute="_compute_dispatch_note_invoice_names",
        help="Invoice numbers of the related sale order, shown in the dispatch note.",
    )

    @api.depends(
        "sale_id.invoice_ids.name",
        "sale_id.invoice_ids.state",
        "sale_id.invoice_ids.move_type",
    )
    def _compute_dispatch_note_invoice_names(self):
        # Solo facturas de venta publicadas y numeradas: un borrador (o una
        # factura sin numero asignado) se llama "/" y una nota de credito no
        # es la factura que ampara el despacho.
        for picking in self:
            invoices = picking.sale_id.invoice_ids.filtered(
                lambda move: move.state == "posted"
                and move.move_type == "out_invoice"
                and move.name not in (False, "/")
            )
            picking.dispatch_note_invoice_names = ", ".join(invoices.mapped("name"))

    transfer_reason_id = fields.Many2one(
        "transfer.reason",
        string="Reason for Transfer",
        domain="[('id', 'in', allowed_reason_ids)]",
        tracking=True,
    )

    other_causes_transfer_reason = fields.Char(
        string="Reason for transfer for other reasons",
        copy=False
    )

    allowed_reason_ids = fields.Many2many(
        "transfer.reason",
        string="Allowed Reasons",
        store=True,
        compute="_compute_allowed_reason_ids",
    )

    pricelist_id = fields.Many2one(related="sale_id.pricelist_id", string="Pricelist")

    is_dispatch_guide = fields.Boolean(
        string="Is Dispatch Guide",
        tracking=True,
        store=True,
        compute="_compute_is_dispatch_guide",
        inverse="_inverse_is_dispatch_guide",
    )
    is_transfer_between_warehouses = fields.Boolean(
        compute="_compute_is_transfer_between_warehouses",
        store=True,
    )
    partner_required = fields.Boolean(compute='_compute_partner_required', store=True)

    # Datos de transporte de la guía de despacho. Son una copia fija (la guía
    # es un documento fiscal): se escriben a mano o los copia
    # l10n_ve_stock_account_fleet al elegir un vehículo de Flota.
    transport_driver_name = fields.Char(string="Driver", copy=False, tracking=True)
    transport_driver_vat = fields.Char(string="Driver ID Number", copy=False, tracking=True)
    transport_driver_license_type = fields.Selection(
        DRIVER_LICENSE_TYPES, string="Driver License Type", copy=False, tracking=True
    )
    transport_driver_contact = fields.Char(string="Driver Contact", copy=False, tracking=True)
    transport_vehicle_type = fields.Char(string="Vehicle Type", copy=False, tracking=True)
    transport_vehicle_number = fields.Char(string="Transport Number", copy=False, tracking=True)
    transport_vehicle_brand = fields.Char(string="Vehicle Brand", copy=False, tracking=True)
    transport_vehicle_model = fields.Char(string="Vehicle Model", copy=False, tracking=True)
    transport_vehicle_plate = fields.Char(string="Vehicle Plate", copy=False, tracking=True)
    transport_trailer_plate = fields.Char(string="Trailer Plate", copy=False, tracking=True)
    transport_data_source = fields.Selection(related="company_id.transport_data_source")
    # Overridden by l10n_ve_stock_account_fleet: True cuando los datos de
    # vehículo provienen de un vehículo/batea de Flota ya elegido, para
    # bloquear solo esas guías y no todas las que usan la fuente 'fleet'
    # (p. ej. un transportista externo sin ficha en Flota). Solo se usa en
    # las vistas para bloquear los campos de VEHÍCULO: el conductor del día
    # siempre debe poder corregirse a mano, aunque haya un vehículo elegido.
    transport_data_locked = fields.Boolean(compute="_compute_transport_data_locked")

    is_consignment = fields.Boolean(compute="_compute_is_consignment", store=True)
    is_consignment_readonly = fields.Boolean(default=False)

    type_of_return = fields.Selection(
        [
            ("total", "Total"),
            ("partial", "Partial"),
            ("n/a", "N/A"),
        ],
        string="Type of Return",
        default="n/a",
        compute="_compute_type_of_return",
        store=True,
    )

    @api.depends(
        "move_ids",
        "move_ids.qty_return",
        "move_ids.quantity",
    )
    def _compute_type_of_return(self):
        for picking in self:
            if (
                not picking.move_ids
                or not any(
                    l.returned_move_ids for l in picking.move_ids
                )
                or all(l.qty_return == 0 for l in picking.move_ids)
            ):
                picking.type_of_return = "n/a"
            elif all(
                l.qty_return == l.quantity for l in picking.move_ids
            ):
                picking.type_of_return = "total"
            else:
                picking.type_of_return = "partial"

    @api.depends("transfer_reason_id")
    def _compute_reasons_optional_guide(self):
        consignment_reason = self.env.ref(
            "l10n_ve_stock_account.transfer_reason_transfer_between_warehouses",
            raise_if_not_found=False,
        ).id
        for rec in self:
            rec.reasons_optional_guide_dispatch = (
                True
                if consignment_reason == rec.transfer_reason_id.id
                and rec.optional_internal_movement_guidance
                and rec.operation_code in ["internal"]
                else False
            )

    def get_customer_journal(self):
        journal = customer_journal_id = self.env.company.customer_journal_id or False
        return journal

    def get_vendor_journal(self):
        journal = vendor_journal_id = self.env.company.vendor_journal_id or False
        return journal

    picking_type_domain = fields.Char(
        string="Picking Type Domain",
        compute="_compute_picking_type_domain",
    ) 

    def _compute_picking_type_domain(self):
        native_domain = "[('code', 'in', ['internal', 'outgoing', 'incoming'])]"
        for picking in self:
            picking.picking_type_domain = native_domain

    def action_open_invoice_wizard(self):
        return {
            "name": _("Generate Invoice For Multiple Picking"),
            "view_type": "form",
            "view_mode": "form",
            "res_model": "picking.invoice.wizard",  
            "views": [(self.env.ref('l10n_ve_stock_account.picking_invoice_wizard_view_form').id, "form")],
            "type": "ir.actions.act_window",
            "target": "new",
        }
    
    # This field controls the visibility of the button, determines when to generate
    # the dispatch guide sequence, and controls the visibility of the 'guide_number' field.
    dispatch_guide_controls = fields.Boolean(
        compute="_compute_dispatch_guide_controls", store=True
    )

    invoice_state = fields.Selection(
        selection=[
            ("draft", "Draft"),
            ("posted", "Posted"),
            ("cancel", "Canceled"),
        ],
        string="Invoice State",
        compute="_compute_invoice_state",
    )

    order_is_consignment = fields.Boolean(compute="_compute_order_is_consignment")

    location_id = fields.Many2one(compute="_compute_location_id")

    def _auto_init(self):
        """Create the columns the heavy computes need and queue their one-time recompute.

        The recompute and the protection run with ``post_init``, once every model being
        initialized has its columns: at this point the models that come after stock.picking do
        not have them yet, and Odoo 20 reads more records around each compute (the tracking of
        ``mail`` reads the properties definition of the parent record).
        """
        self._l10n_ve_stock_account_create_missing_columns()
        result = super()._auto_init()
        self.pool.post_init(self._l10n_ve_stock_account_protect_heavy_fields)
        return result

    def _l10n_ve_stock_account_create_missing_columns(self):
        """Create MISSING_COLUMNS and DEPENDENCY_COLUMNS by raw SQL, before super()._auto_init()
        can see any of them missing and queue a whole-table recompute/read for it.

        MISSING_COLUMNS are created empty: nothing to backfill, since
        _l10n_ve_stock_account_protect_heavy_fields recomputes every one of them at the end of the
        same init_models.
        DEPENDENCY_COLUMNS also get their field's own default applied and backfilled on existing
        rows -- see the comment on DEPENDENCY_COLUMNS above for why those two need it and
        MISSING_COLUMNS does not.

        Runs once per process (module load, not per database): the same per-pool guard as
        _l10n_ve_stock_account_protect_heavy_fields, for the same reason -- _auto_init runs once
        per module touching stock.picking, not once per process.
        """
        if getattr(self.pool, "_l10n_ve_stock_account_missing_columns_created", False):
            return
        for table, column, pg_type in MISSING_COLUMNS:
            self.env.cr.execute(
                f'ALTER TABLE "{table}" ADD COLUMN IF NOT EXISTS "{column}" {pg_type}'
            )
        for table, column, pg_type, sql_default in DEPENDENCY_COLUMNS:
            self.env.cr.execute(
                f'ALTER TABLE "{table}" ADD COLUMN IF NOT EXISTS "{column}" {pg_type}'
            )
            self.env.cr.execute(
                f'ALTER TABLE "{table}" ALTER COLUMN "{column}" SET DEFAULT {sql_default}'
            )
            self.env.cr.execute(
                f'UPDATE "{table}" SET "{column}" = {sql_default} WHERE "{column}" IS NULL'
            )
        # Many2many relation tables: same missing-on-fresh-install risk as the columns above,
        # but for the m2m fields this module's heavy computes read directly instead of a plain
        # column -- not caught by the prefetch-column audit that built MISSING_COLUMNS, since
        # m2m fields are resolved by their own id1/id2 query (fields.py Many2many.read), not the
        # batched column SELECT _fetch_query does. Found the same way as the columns: a heavy
        # compute crashing, traced to the m2m it reads.
        #   - allowed_reason_ids (stock.picking -> transfer.reason): this module's own field,
        #     one of the 13 heavy fields itself.
        #   - picking_ids (account.move -> stock.picking, explicit relation="pickings_invoice_rel"):
        #     account.move.guide_number's own compute does `for picking in record.picking_ids`.
        #   - transfer_ids (account.move -> stock.picking, implicit relation, Odoo's own naming:
        #     sorted(["account_move", "stock_picking"]) + "_rel", see fields.py Many2many._setup):
        #     stock.move.line.qty_invoiced's compute searches
        #     account.move.line on "move_id.transfer_ids".
        # transfer_reason and stock_picking already exist by this point (both load earlier than
        # account.move in this module's own models/__init__.py import order); account_move
        # exists too, created by core account before this module even loads.
        for relation, column1, column2, table1, table2 in (
            ("stock_picking_transfer_reason_rel", "stock_picking_id", "transfer_reason_id", "stock_picking", "transfer_reason"),
            ("pickings_invoice_rel", "account_move_id", "stock_picking_id", "account_move", "stock_picking"),
            ("account_move_stock_picking_rel", "account_move_id", "stock_picking_id", "account_move", "stock_picking"),
        ):
            self.env.cr.execute(
                f"""
                CREATE TABLE IF NOT EXISTS "{relation}" (
                    "{column1}" INTEGER NOT NULL REFERENCES "{table1}"(id) ON DELETE CASCADE,
                    "{column2}" INTEGER NOT NULL REFERENCES "{table2}"(id) ON DELETE CASCADE,
                    PRIMARY KEY ("{column1}", "{column2}")
                )
                """
            )
        self.pool._l10n_ve_stock_account_missing_columns_created = True

    def _l10n_ve_stock_account_protect_heavy_fields(self):
        """Protect this module's heavy store=True fields (HEAVY_RECOMPUTE_PLAN) while this
        module's data/views load, and recompute them once beforehand.

        Why: loading this module's own views (stock_picking_guide_dispatch_views.xml's action
        embeds match_guide_dispatch_domain in a domain) retriggers Odoo's dependency graph into
        marking these fields dirty for virtually the whole stock_picking table, on every single
        module update, not just the first, and whether or not their column is new. Recomputing
        (or even just fetching) that for the whole table in one transaction is what killed the
        Odoo.sh build with "odoo-bin process got killed, most likely hit a memory limit"
        (task https://binaural.odoo.com/odoo/action-341/87317). env.protected() is what
        BaseModel.modified() checks before queueing anything ("records -=
        self.env.protected(field)"), so it is the only thing that stops the sweep — and it has
        to stay pushed for this module's entire load, every load, not just the one-time
        recompute. migrations/20.0.1.0.9/post-10-release_heavy_fields_protection.py (19.0.2.1.14
        in the 19.0 series) pops it once this module's own data/views finish loading on an
        upgrade, and post_init_hook pops it on a fresh install, where migration scripts never run
        (see post_init_hook below).

        Order of operations matters: the one-time recompute below runs BEFORE pushing the
        protection, not after. l10n_ve_base.models.base's generic chunked recompute (REQ-3-style
        mechanism, see that module) only chunks a field when env.transaction.protected is empty
        -- it steps aside otherwise, to avoid interfering with a nested compute. Protecting these
        fields first and recomputing them second, as this method used to do, silently disabled
        that chunking for its own catch-up (the one case that most needs it) and forced a manual
        commit()-per-chunk loop instead, which broke the all-or-nothing guarantee of the whole
        -u/-i: a later, unrelated failure in the same run would leave that work committed. Doing
        the catch-up first, while protected is still empty, lets the generic mechanism chunk it
        safely (no commit(), just flush + invalidate between blocks); only then is the protection
        pushed, for the rest of this module's own load.

        If it does not run: the first load with enough pickings crashes the same way, forever,
        regardless of HEAVY_RECOMPUTE_DONE_FLAG — the trigger doesn't care the data is correct.

        How to revert: delete ir.config_parameter HEAVY_RECOMPUTE_DONE_FLAG to force a harmless
        redundant recompute. To remove the mechanism entirely, also delete
        migrations/19.0.2.1.14/pre-10-create_missing_columns.py, post-10-release_heavy_fields_protection.py
        (also in migrations/20.0.1.0.9/), and the matching call in post_init_hook (__init__.py).
        """
        # _auto_init runs once per module touching stock.picking (stock, sale_stock, sale_zmart,
        # ...), not once per process: without this guard every one of those re-ran the full
        # protect setup below, including Model.search([]).ids over 1.1M+ stock.move rows.
        if getattr(self.pool, "_l10n_ve_stock_account_heavy_fields_protected", False):
            return

        env = self.env
        ids_and_fields = []
        for model_name, field_names in HEAVY_RECOMPUTE_PLAN:
            Model = env[model_name].with_context(active_test=False)
            ids = Model.search([]).ids
            fields_ = [Model._fields[name] for name in field_names]
            ids_and_fields.append((model_name, ids, fields_))

        ICP = env["ir.config_parameter"].sudo()
        if not ICP.get_bool(HEAVY_RECOMPUTE_DONE_FLAG):
            _logger.info("l10n_ve_stock_account: starting one-time batch recompute of heavy fields")
            for model_name, ids, fields_ in ids_and_fields:
                if not ids:
                    continue
                _logger.info(
                    "l10n_ve_stock_account: recomputing %s on %s (%d records)",
                    [f.name for f in fields_], model_name, len(ids),
                )
                Model = env[model_name]
                records = Model.browse(ids)
                for field in fields_:
                    # Covers the case where the field was not already queued (super()._auto_init
                    # only queues it itself when the column/relation table was genuinely new);
                    # when it was, this is a harmless no-op on top of what is already queued.
                    env.add_to_compute(field, records)
            # env.transaction.protected is still empty here: l10n_ve_base's generic chunked
            # recompute picks up each field above (tens/hundreds of thousands of pending ids) and
            # computes it in bounded blocks on its own, without a single cr.commit().
            env.flush_all()
            ICP.set_bool(HEAVY_RECOMPUTE_DONE_FLAG, True)
            _logger.info("l10n_ve_stock_account: batch recompute of heavy fields done")

        env.transaction.protected.pushmap()
        for _model_name, ids, fields_ in ids_and_fields:
            for field in fields_:
                env.transaction.protected[field] = frozenset(ids)
        # Tells migrations/.../post-10-release_heavy_fields_protection.py there is a layer to
        # pop: the registry is the one object a migration script (which only gets a bare cr, no
        # access to this model instance) can reach that lives for this whole process.
        self.pool._l10n_ve_stock_account_heavy_fields_protected = True

    @api.model
    def _l10n_ve_stock_account_release_heavy_fields_protection(self):
        """Pop the protection _l10n_ve_stock_account_protect_heavy_fields pushed, if any.

        Shared by two callers that between them cover both ways this module's own data/views
        can finish loading, since Odoo only ever runs one of the two per module per run (see
        odoo/modules/loading.py load_module_graph: migrate_module('post') is skipped whenever
        state != 'to upgrade', post_init_hook whenever update_operation != 'install'):
          - migrations/.../post-10-release_heavy_fields_protection.py, on an upgrade.
          - __init__.py's post_init_hook, on a fresh install.
        Without the second caller, a fresh install (or any client installing this module for
        the first time) never pops the layer _auto_init queued: every other module that still
        loads in that same run, and any write anyone makes for the rest of that same -u/-i run,
        silently skips the automatic recompute of these 13 fields for the ids protected at
        init_models time, with no error -- env.transaction.protected only resets with the next
        database cursor (Environment.__new__), at the end of this run.
        """
        if not getattr(self.pool, "_l10n_ve_stock_account_heavy_fields_protected", False):
            return
        self.env.transaction.protected.popmap()
        del self.pool._l10n_ve_stock_account_heavy_fields_protected

    def _set_guide_number(self):
        for picking in self:
            if picking.dispatch_guide_controls:
                picking.guide_number = picking.get_sequence_guide_num()

    @api.model
    def get_sequence_guide_num(self):
        self.ensure_one()
        sequence = self.env["ir.sequence"].sudo()
        guide_number = None

        guide_number = sequence.search(
            [("code", "=", "guide.number"), ("company_id", "=", self.company_id.id)]
        )
        if not guide_number:
            guide_number = sequence.create(
                {
                    "name": "Guide Number",
                    "code": "guide.number",
                    "company_id": self.company_id.id,
                    "prefix": "GUIA",
                    "padding": 5,
                }
            )
        return guide_number.next_by_id(guide_number.id)

    # === MAIN FUNCTIONS ===#

    def _prepare_return_picking_default_values(self):
        """Returns are created flagged, with the 'Other causes' transfer reason
        and its fixed text. An exchange goes through the same hook but is not a
        return: it does not get these values. The exchange of a receipt keeps
        what it copies from the return; any other exchange is a regular
        transfer again. The reason of a delivery is computed as in any new
        delivery; an internal transfer requires one, so it takes the original."""
        vals = super()._prepare_return_picking_default_values()
        if self.env.context.get("l10n_ve_is_exchange"):
            original = self.return_id
            if original.picking_type_id.code != "incoming":
                vals["is_return"] = False
                vals["transfer_reason_id"] = (
                    original.picking_type_id.code != "outgoing"
                    and original.transfer_reason_id.id
                )
            return vals
        vals["is_return"] = True
        other_causes = self.env.ref(
            "l10n_ve_stock_account.transfer_reason_other_causes",
            raise_if_not_found=False,
        )
        if other_causes:
            vals["transfer_reason_id"] = other_causes.id
            vals["other_causes_transfer_reason"] = RETURN_TRANSFER_REASON_TEXT
        return vals

    def action_exchange(self):
        """Tell the exchange apart from a return, as both are created by
        `_create_return`. The context key does not reach the returned action."""
        action = super(
            StockPicking, self.with_context(l10n_ve_is_exchange=True)
        ).action_exchange()
        if action:
            action["context"] = self.env.context
        return action

    def create_multi_invoice(self, pickings):
        lines = self._get_multiple_invoice_lines_for_invoice(
            pickings, from_picking_line=True
        )
        current_user = self.env.uid

        if self.picking_type_id.code == "outgoing":
            pricelists = pickings.mapped('pricelist_id')
            if len(pricelists) > 1:
                raise UserError(_("You can only create a combined invoice for pickings with the same pricelist."))

            customer_journal_id = pickings.get_customer_journal()
            if not customer_journal_id:
                raise UserError(_("Please configure the journal from settings"))
            lines = self._get_multiple_invoice_lines_for_invoice(pickings, from_picking_line=True)
            origin_name = '/'.join(pickings.mapped('name'))
            origins_invoice = '/'.join([self._get_origin_name(picking) for picking in pickings])
            invoice_vals = {
                    "move_type": "out_invoice",
                    "invoice_origin": origins_invoice, 
                    "invoice_user_id": self.env.uid,
                    "narration": origin_name,
                    "partner_id": self.partner_id.id,
                    "journal_id": int(customer_journal_id),
                    "picking_ids": pickings,
                    "invoice_line_ids": lines,
                    "transfer_ids": [(6, 0, pickings.ids)],
                    "from_picking": True,
            }
            if pricelists:
                invoice_vals["pricelist_id"] = pricelists[0].id
            invoice = self.env["account.move"].create(invoice_vals)
            for picking_id in pickings:
                picking_id.write({"state_guide_dispatch": "invoiced"})
                picking_id._update_order_sale_invoiced()
            return invoice    

    def create_invoice(self):
        """
        Creates customer invoice from the picking
        """
        self._validate_one_invoice_posted()
        invoice = self.env["account.move"]
        for picking_id in self:
            current_user = self.env.uid
            if picking_id.picking_type_id.code == "outgoing":
                customer_journal_id = picking_id.get_customer_journal()
                if not customer_journal_id:
                    raise UserError(_("Please configure the journal from settings"))

                invoice_line_list = picking_id._get_invoice_lines_for_invoice(
                    from_picking_line=True
                )
                origin_name = self._get_origin_name(picking_id)
                invoice_vals = {
                        "move_type": "out_invoice",
                        "invoice_origin": origin_name, 
                        "invoice_user_id": current_user,
                        "narration": picking_id.name,
                        "partner_id": picking_id.partner_id.id,
                        "journal_id": int(customer_journal_id),
                        "payment_reference": picking_id.name,
                        "picking_ids": picking_id,
                        "invoice_line_ids": invoice_line_list,
                        "transfer_ids": self,
                        "from_picking": True,
                    }
                # Reincorporar la lista de precios cuando el picking procede de una venta
                if picking_id.sale_id and picking_id.sale_id.pricelist_id:
                    invoice_vals["pricelist_id"] = picking_id.sale_id.pricelist_id.id
                invoice = self.env["account.move"].create(invoice_vals)
                picking_id.write({"state_guide_dispatch": "invoiced"})
                picking_id._update_order_sale_invoiced()
            return invoice

    def action_create_invoice(self):
        invoice = self.create_invoice()
        action = self.action_view_invoice(invoices=invoice)
        return action

    @api.readonly
    def action_view_invoice(self, invoices=False):
        action = self.env['ir.actions.actions']._for_xml_id('account.action_move_out_invoice_type')
        form_view = [(self.env.ref('account.view_move_form').id, 'form')]
        if 'views' in action:
            action['views'] = form_view + [(view_id,     view_type) for view_id, view_type in action['views'] if view_type != 'form']
        
        if invoices:
            action['res_id'] = invoices.id

        ctx = dict(self.env.context)
        action_ctx = action.get('context') or {}
        if isinstance(action_ctx, str):
            action_ctx = safe_eval(action_ctx, {'uid': self.env.uid})
        ctx.update(action_ctx if isinstance(action_ctx, dict) else {})

        ctx.update({
            'default_move_type': 'out_invoice',
            'default_partner_id': self.partner_id.id,
        })
        action['context'] = ctx
        return action

    def create_bill(self):
        """This is the function for creating vendor bill
        from the picking"""
        self._validate_one_invoice_posted()
        for picking_id in self:
            current_user = self.env.uid
            if picking_id.picking_type_id.code == "incoming":
                vendor_journal_id = picking_id.get_vendor_journal()
                if not vendor_journal_id:
                    raise UserError(
                        _("Please configure the journal from the settings.")
                    )
                invoice_line_list = []
                for move_id in picking_id.move_ids:
                    vals = (
                        0,
                        0,
                        {
                            "name": move_id.description_picking,
                            "product_id": move_id.product_id.id,
                            "price_unit": move_id.product_id.lst_price,
                            "account_id": (
                                move_id.product_id.property_account_income_id.id
                                if move_id.product_id.property_account_income_id
                                else move_id.product_id.categ_id.property_account_income_categ_id.id
                            ),
                            "tax_ids": [
                                (
                                    6,
                                    0,
                                    [picking_id.company_id.account_purchase_tax_id.id],
                                )
                            ],
                            "quantity": move_id.quantity,
                            "from_picking_line": True,
                        },
                    )
                    invoice_line_list.append(vals)
                    invoice = picking_id.env["account.move"].create(
                        {
                            "move_type": "in_invoice",
                            "invoice_origin": picking_id.name,
                            "invoice_user_id": current_user,
                            "narration": picking_id.name,
                            "partner_id": picking_id.partner_id.id,
                            "journal_id": int(vendor_journal_id),
                            "payment_reference": picking_id.name,
                            "picking_id": picking_id.id,
                            "invoice_line_ids": invoice_line_list,
                            "transfer_ids": self,
                            "from_picking": True,
                        }
                    )
                    # invoice.with_context(move_action_post_alert=True).action_post()
                picking_id.write({"state_guide_dispatch": "invoiced"})
                picking_id._update_order_sale_invoiced()
            return invoice

    def create_customer_credit(self):
        """This is the function for creating customer credit note
        from the picking"""
        self._validate_one_invoice_posted()
        for picking_id in self:
            current_user = picking_id.env.uid
            if picking_id.picking_type_id.code == "incoming":
                customer_journal_id = picking_id.get_customer_journal()
                if not customer_journal_id:
                    raise UserError(_("Please configure the journal from settings"))
                invoice_line_list = []
                for move_id in picking_id.move_ids:
                    vals = (
                        0,
                        0,
                        {
                            "name": move_id.description_picking,
                            "product_id": move_id.product_id.id,
                            "price_unit": move_id.product_id.lst_price,
                            "account_id": (
                                move_id.product_id.property_account_income_id.id
                                if move_id.product_id.property_account_income_id
                                else move_id.product_id.categ_id.property_account_income_categ_id.id
                            ),
                            "tax_ids": [
                                (6, 0, [picking_id.company_id.account_sale_tax_id.id])
                            ],
                            "quantity": move_id.quantity,
                            "from_picking_line": True,
                        },
                    )
                    invoice_line_list.append(vals)
                    invoice = picking_id.env["account.move"].create(
                        {
                            "move_type": "out_refund",
                            "invoice_origin": picking_id.name,
                            "invoice_user_id": current_user,
                            "narration": picking_id.name,
                            "partner_id": picking_id.partner_id.id,
                            "journal_id": customer_journal_id,
                            "payment_reference": picking_id.name,
                            "picking_id": picking_id.id,
                            "invoice_line_ids": invoice_line_list,
                            "transfer_ids": self,
                            "from_picking_line": True,
                        }
                    )
                    # invoice.with_context(move_action_post_alert=True).action_post()
                picking_id.write({"state_guide_dispatch": "invoiced"})
                picking_id._update_order_sale_invoiced()
            return invoice

    def create_vendor_credit(self):
        """This is the function for creating refund
        from the picking"""
        self._validate_one_invoice_posted()
        for picking_id in self:
            current_user = self.env.uid
            if picking_id.picking_type_id.code == "outgoing":
                vendor_journal_id = picking_id.get_vendor_journal()
                if not vendor_journal_id:
                    raise UserError(
                        _("Please configure the journal from the settings.")
                    )
                invoice_line_list = []
                for move_id in picking_id.move_ids:
                    vals = (
                        0,
                        0,
                        {
                            "name": move_id.description_picking,
                            "product_id": move_id.product_id.id,
                            "price_unit": move_id.product_id.lst_price,
                            "account_id": (
                                move_id.product_id.property_account_income_id.id
                                if move_id.product_id.property_account_income_id
                                else move_id.product_id.categ_id.property_account_income_categ_id.id
                            ),
                            "tax_ids": [
                                (
                                    6,
                                    0,
                                    [picking_id.company_id.account_purchase_tax_id.id],
                                )
                            ],
                            "quantity": move_id.quantity,
                            "from_picking_line": True,
                        },
                    )
                    invoice_line_list.append(vals)
                    invoice = picking_id.env["account.move"].create(
                        {
                            "move_type": "in_refund",
                            "invoice_origin": picking_id.name,
                            "invoice_user_id": current_user,
                            "narration": picking_id.name,
                            "partner_id": picking_id.partner_id.id,
                            "journal_id": int(vendor_journal_id),
                            "payment_reference": picking_id.name,
                            "picking_id": picking_id.id,
                            "invoice_line_ids": invoice_line_list,
                            "transfer_ids": self,
                            "from_picking_line": True,
                        }
                    )
                    # invoice.with_context(move_action_post_alert=True).action_post()
                picking_id.write({"state_guide_dispatch": "invoiced"})
                picking_id._update_order_sale_invoiced()
            return invoice

    def _get_delivered_qty_by_sale_line(self):
        """Quantity this picking delivered for each line of its sale order,
        in the line's UoM (only done moves linked to the line)."""
        self.ensure_one()
        qty_by_line = {}
        for move in self.move_ids.filtered(
            lambda move: move.state == "done" and move.sale_line_id
        ):
            line = move.sale_line_id
            qty_by_line[line] = qty_by_line.get(line, 0.0) + (
                move.uom_id._compute_quantity(move.quantity, line.product_uom_id)
            )
        return qty_by_line

    def _update_order_sale_invoiced(self):
        """Add what this picking delivered to `qty_invoiced` of its sale order.

        Only the picking's own delivery is added (not the whole order's
        `qty_delivered`), so an order shipped in several guides does not count
        the earlier deliveries again on every new guide invoice.
        """
        for picking in self:
            if picking.sale_id:
                picking.sale_id.write({"invoice_status": "invoiced"})
                for line, qty in picking._get_delivered_qty_by_sale_line().items():
                    line.write({"qty_invoiced": line.qty_invoiced + qty})

    def _get_remaining_valid_invoices(self, cancelled_invoice_id=False):
        """Customer guide invoices (`from_picking`) still active on this
        picking, excluding `cancelled_invoice_id`."""
        self.ensure_one()
        domain = [
            ("transfer_ids", "in", self.id),
            ("state", "!=", "cancel"),
            ("from_picking", "=", True),
            ("move_type", "=", "out_invoice"),
        ]
        if cancelled_invoice_id:
            domain.append(("id", "!=", cancelled_invoice_id))
        return self.env["account.move"].search(domain)

    def _revert_order_sale_invoiced(self, cancelled_invoice_id, cancelled_qty_by_product):
        """Reverse what `_update_order_sale_invoiced` added for this picking.

        `_update_order_sale_invoiced` bumps `qty_invoiced` by hand (outside the
        native invoicing flow), so cancelling or deleting the invoice never
        recomputes it on its own. Only the quantity the cancelled invoice billed
        (`cancelled_qty_by_product`) is subtracted, capped by what this picking
        delivered and not still covered by another active invoice of the guide.
        Other guides of the same order are not touched.
        """
        for picking in self:
            if not picking.sale_id:
                continue
            remaining_invoices = picking._get_remaining_valid_invoices(cancelled_invoice_id)
            cancelled_left = dict(cancelled_qty_by_product)
            remaining_left = {}
            for inv_line in remaining_invoices.invoice_line_ids:
                if inv_line.product_id:
                    remaining_left[inv_line.product_id.id] = (
                        remaining_left.get(inv_line.product_id.id, 0.0) + inv_line.quantity
                    )
            for line, picking_qty in picking._get_delivered_qty_by_sale_line().items():
                product_id = line.product_id.id
                cancelled_qty = cancelled_left.get(product_id, 0.0)
                if not cancelled_qty:
                    continue
                remaining_qty = min(remaining_left.get(product_id, 0.0), picking_qty)
                remaining_left[product_id] = remaining_left.get(product_id, 0.0) - remaining_qty
                uncovered_qty = picking_qty - remaining_qty
                over_invoiced_qty = max(line.qty_invoiced - line.qty_delivered, 0.0)
                to_subtract = min(cancelled_qty, uncovered_qty + over_invoiced_qty)
                cancelled_left[product_id] = cancelled_qty - to_subtract
                if to_subtract:
                    line.write({
                        "qty_invoiced": max(line.qty_invoiced - to_subtract, 0.0)
                    })

    def _reapply_guide_invoicing_state(self):
        """Restore `state_guide_dispatch` and sale-order `qty_invoiced` when a
        cancelled invoice linked to these pickings is reset to draft."""
        for picking in self:
            picking.write({"state_guide_dispatch": "invoiced"})
            picking._update_order_sale_invoiced()
        self.invalidate_recordset(["invoice_ids", "invoice_count"])

    def _revert_guide_dispatch_state(self, cancelled_invoice_id):
        """Set `state_guide_dispatch` back to a state consistent with the
        invoices that remain valid after the cancelled or deleted one."""
        for picking in self:
            remaining_invoices = picking._get_remaining_valid_invoices(cancelled_invoice_id)
            picking.state_guide_dispatch = (
                "invoiced_partial" if remaining_invoices else "to_invoice"
            )
        self.invalidate_recordset(["invoice_ids", "invoice_count"])

    def _get_invoice_lines_for_invoice(self, from_picking_line=False):
        self.ensure_one()
        invoice_line_list = []
        for move_id in self.move_ids:
            price_unit = move_id.product_id.list_price
            tax_ids = [(6, 0, [self.company_id.account_sale_tax_id.id])]
            if move_id.sale_line_id:
                price_unit = move_id.sale_line_id.price_unit
                tax_ids = [(6, 0, move_id.sale_line_id.tax_ids.ids)]
            account = (
                move_id.product_id.property_account_income_id.id
                if move_id.product_id.property_account_income_id
                else move_id.product_id.categ_id.property_account_income_categ_id.id
            )
            if not account:
                raise UserError(
                    _(
                        "Please configure the income account for the product '%s' or its category."
                    )
                    % move_id.product_id.name
                )
            vals = (
                0,
                0,
                {
                    "name": move_id.description_picking,
                    "product_id": move_id.product_id.id,
                    "price_unit": price_unit,
                    "account_id": account,
                    "tax_ids": tax_ids,
                    "quantity": move_id.sale_line_id.qty_delivered if move_id.sale_line_id else move_id.quantity,
                    "from_picking_line": from_picking_line,
                },
            )
            invoice_line_list.append(vals)
        return invoice_line_list
    
    def _get_multiple_invoice_lines_for_invoice(self,pickings, from_picking_line=False):
        self.ensure_one()
        invoice_line_list = []

        for picking in pickings:
            for move_id in picking.move_ids:
                price_unit = move_id.product_id.list_price
                tax_ids = [(6, 0, [self.company_id.account_sale_tax_id.id])]
                if move_id.sale_line_id:
                    price_unit = move_id.sale_line_id.price_unit
                    tax_ids = [(6, 0, move_id.sale_line_id.tax_ids.ids)]

                vals = (
                    0,
                    0,
                    {
                        "name": move_id.description_picking,
                        "product_id": move_id.product_id.id,
                        "price_unit": price_unit,
                        "account_id": (
                            move_id.product_id.property_account_income_id.id
                            if move_id.product_id.property_account_income_id
                            else move_id.product_id.categ_id.property_account_income_categ_id.id
                        ),
                        "tax_ids": tax_ids,
                        "quantity": move_id.quantity,
                        "from_picking_line": from_picking_line,
                    },
                )
                invoice_line_list.append(vals)
        invoice_line_list = self.group_products(invoice_line_list)
        return invoice_line_list
    
    # === OVERRIDES ===#

    def _action_done(self):
        res = super()._action_done()
        self._set_guide_number()
        # TODO Add picking type logic either here or in the set_guide_number method
        return res

    def get_foreign_currency_is_vef(self):

        res = self.company_id.foreign_currency_id == self.env.ref("base.VEF")
        return res

    # === METHODS ===#

    def group_products(self, product_list):
        grouped_products = {}
        for _, _, product in product_list:
            product_id = product['product_id']
            if product_id in grouped_products:
                grouped_products[product_id]['quantity'] += product['quantity']
            else:
                grouped_products[product_id] = product
        return [(0, 0, product) for product in grouped_products.values()]

    def get_digits(self):
        return self.env.ref("base.VEF").decimal_places

    def print_dispatch_guide(self):
        return self.env.ref("l10n_ve_stock_account.action_dispatch_guide").read()[0]

    def _validate_one_invoice_posted(self):
        for picking in self:
            invoice_ids = self.env["account.move"].search(
                [("picking_ids", "=", picking.id), ("state", "=", "posted")]
            )
            if invoice_ids:
                raise UserError(
                    _(
                        "This guide has at least one posted invoice, please check your invoice."
                    )
                )

    def _get_origin_name(self, picking):
        if picking.operation_code == "outgoing":
            if picking.sale_id:
                return picking.sale_id.name
        if picking.operation_code == "internal":
            if picking.transfer_reason_id:
                return picking.transfer_reason_id.name
        return picking.name

    def _pre_action_done_hook(self):
        res = super()._pre_action_done_hook()

        # TODO: agregar alerta cuando sea de self_consumption_reason
        #
        # contexto del problema y TODO:
        #
        # El código comentado funciona para crear la alerta pero dejan de aparecer
        # en la interfaz las alertas nativas de Odoo para entrega parcial y demás.
        #
        # Objetivo: hacer funcionar todas las alertas y que la existencia de la declarada acá
        # no minimize la alerta de Odoo nativo.
        #
        # if self.env.context.get("skip_self_consumption_check"):
        #     return res  # Evita bucles infinitos
        #
        # self_consumption_reason = self.env.ref(
        #     "l10n_ve_stock_account.transfer_reason_self_consumption",
        #     raise_if_not_found=False
        # )
        #
        # for picking in self:
        #     if picking.transfer_reason_id.id == self_consumption_reason.id:
        #         return {
        #             'name': 'Self-Consumption Warning',
        #             'type': 'ir.actions.act_window',
        #             'res_model': 'stock.picking.self.consumption.wizard',
        #             'view_mode': 'form',
        #             'view_id': False,
        #             'target': 'new',
        #             'context': {'default_picking_id': picking.id},
        #         }
        return res

    # === ACTIONS METHODS ===#

    def action_open_picking_invoice(self):
        """This is the function of the smart button which redirect to the
        invoice related to the current picking"""
        return {
            "name": _("Invoices"),
            "type": "ir.actions.act_window",
            "view_mode": "list,form",
            "res_model": "account.move",
            "domain": [("transfer_ids", "in", self.id)],
            "context": {"create": False},
            "target": "current",
        }

    def action_create_multi_invoice_for_multi_transfer(self):
        """This is the function for creating customer invoice
        from the picking"""
        picking_type = list(self.picking_type_id)
        if all(first == picking_type[0] for first in picking_type):
            if self.picking_type_id.code == "outgoing":
                partner = list(self.partner_id)
                if all(first == partner[0] for first in partner):
                    pricelists = self.mapped('sale_id.pricelist_id')
                    if len(pricelists) > 1:
                        raise UserError(_("You can only create a combined invoice for pickings with the same pricelist."))

                    partner_id = self.partner_id
                    invoice_line_list = []
                    customer_journal_id = self.get_customer_journal()
                    if not customer_journal_id:
                        raise UserError(_("Please configure the journal from settings"))
                    for picking_id in self:
                        for move_id in picking_id.move_ids:
                            vals = (
                                0,
                                0,
                                {
                                    "name": move_id.description_picking,
                                    "product_id": move_id.product_id.id,
                                    "price_unit": move_id.product_id.lst_price,
                                    "account_id": (
                                        move_id.product_id.property_account_income_id.id
                                        if move_id.product_id.property_account_income_id
                                        else move_id.product_id.categ_id.property_account_income_categ_id.id
                                    ),
                                    "tax_ids": [
                                        (
                                            6,
                                            0,
                                            [
                                                picking_id.company_id.account_purchase_tax_id.id
                                            ],
                                        )
                                    ],
                                    "quantity": move_id.quantity,
                                },
                            )
                            invoice_line_list.append(vals)
                    invoice_vals = {
                            "move_type": "out_invoice",
                            "invoice_origin": picking_id.name,
                            "invoice_user_id": self.env.uid,
                            "narration": picking_id.name,
                            "partner_id": partner_id.id,
                            "journal_id": int(customer_journal_id),
                            "payment_reference": picking_id.name,
                            "invoice_line_ids": invoice_line_list,
                            "transfer_ids": self,
                    }
                    if pricelists:
                        invoice_vals["pricelist_id"] = pricelists[0].id
                    invoice = self.env["account.move"].create(invoice_vals)
                else:
                    for picking_id in self:
                        picking_id.create_invoice()
            elif self.picking_type_id.code == "incoming":
                partner = list(self.partner_id)
                if all(first == partner[0] for first in partner):
                    partner_id = self.partner_id
                    bill_line_list = []
                    vendor_journal_id = self.get_vendor_journal()
                    if not vendor_journal_id:
                        raise UserError(
                            _("Please configure the journal from the settings.")
                        )
                    for picking_id in self:
                        for move_id in picking_id.move_ids:
                            vals = (
                                0,
                                0,
                                {
                                    "name": move_id.description_picking,
                                    "product_id": move_id.product_id.id,
                                    "price_unit": move_id.product_id.lst_price,
                                    "account_id": (
                                        move_id.product_id.property_account_income_id.id
                                        if move_id.product_id.property_account_income_id
                                        else move_id.product_id.categ_id.property_account_income_categ_id.id
                                    ),
                                    "tax_ids": [
                                        (
                                            6,
                                            0,
                                            [
                                                picking_id.company_id.account_purchase_tax_id.id
                                            ],
                                        )
                                    ],
                                    "quantity": move_id.quantity,
                                },
                            )
                            bill_line_list.append(vals)
                    invoice = self.env["account.move"].create(
                        {
                            "move_type": "in_invoice",
                            "invoice_origin": picking_id.name,
                            "invoice_user_id": self.env.uid,
                            "narration": picking_id.name,
                            "partner_id": partner_id.id,
                            "journal_id": int(vendor_journal_id),
                            "payment_reference": picking_id.name,
                            "picking_id": picking_id.id,
                            "invoice_line_ids": bill_line_list,
                            "transfer_ids": self,
                        }
                    )
                else:
                    for picking_id in self:
                        picking_id.create_bill()
        else:
            raise UserError(_("Please select single type transfer"))

    # === SEARCH METHODS ===#

    def _search_invoice_ids(self, operator, value):
        invoices = self.env["account.move"].search([("id", operator, value)])
        return [("id", "in", invoices.mapped("transfer_ids").ids)]

    # === COMPUTE METHODS ===#

    @api.depends("sale_id")
    def _compute_order_is_consignment(self):
        for picking in self:
            picking.order_is_consignment = (
                picking.sale_id.is_consignation if picking.sale_id else False
            )
    @api.depends(
        "state",
        "type_delivery_step",
        "transfer_reason_id.code",
        "sale_id.document",
        "is_dispatch_guide",
        "type_of_return",
    )
    def _compute_match_guide_dispatch_domain(self):
        for picking in self:
            cond_state = picking.state == "done"
            cond_type = picking.type_delivery_step in ("out", "int")
            cond_reason = (
                picking.transfer_reason_id.code != "self_consumption"
                if picking.transfer_reason_id
                else True
            )
            cond_doc = (
                picking.sale_id.document != "invoice" if picking.sale_id else True
            )
            cond_step = picking.type_delivery_step == "out" or (
                picking.type_delivery_step == "int" and picking.is_dispatch_guide
            )
            cond_return = picking.is_return == False

            cond_type_of_return = picking.type_of_return != "total"

            picking.match_guide_dispatch_domain = all(
                [
                    cond_state,
                    cond_type,
                    cond_reason,
                    cond_doc,
                    cond_step,
                    cond_return,
                    cond_type_of_return,
                ]
            )

    # Sin "sale_id": depende de move_ids, y editar una línea desde el formulario
    # recalcularía la ubicación de origen de sus movimientos (p. ej. la de
    # subcontratación de una recepción). La venta ya se lee al elegir el tipo de
    # operación, y la ubicación solo se llena si está vacía.
    @api.depends("picking_type_id", "partner_id")
    def _compute_location_id(self):
        for picking in self:
            location_dest_id = None
            location_id = None
            picking = picking.with_company(picking.company_id)
            if not (picking.picking_type_id and picking.state in ["draft", "confirmed"]):
                continue

            if not picking.location_id:
                if picking.sale_id and picking.sale_id.is_consignation:
                    # is_consignation_warehouse de stock.location no se guarda y no
                    # se puede buscar: se filtra por el almacén de la ubicación.
                    location_id = (
                        self.env["stock.location"]
                        .search(
                            [
                                ("partner_id", "=", picking.sale_id.partner_id.id),
                                ("usage", "=", "internal"),
                                ("warehouse_id.is_consignation_warehouse", "=", True),
                            ],
                            limit=1,
                        )
                        .id
                    )
                # Sin ubicación del cliente en el almacén de consignación, la del
                # tipo de operación, como cualquier traslado.
                if not location_id:
                    if picking.picking_type_id.default_location_src_id:
                        location_id = picking.picking_type_id.default_location_src_id.id
                    elif picking.partner_id:
                        location_id = picking.partner_id.property_stock_supplier.id
                    else:
                        _customerloc, location_id = self.env[
                            "stock.warehouse"
                        ]._get_partner_locations()
                picking.location_id = location_id

            if not picking.location_dest_id:
                if picking.picking_type_id.default_location_dest_id:
                    location_dest_id = picking.picking_type_id.default_location_dest_id.id
                else:
                    location_dest_id, _supplierloc = self.env[
                        "stock.warehouse"
                    ]._get_partner_locations()
                picking.location_dest_id = location_dest_id

    @api.depends(
       "type_of_return","invoice_count", "state", "state_guide_dispatch", "operation_code", "is_return", "sale_id.document" 
    )
    def _compute_button_visibility(self):
        for record in self:
            is_invoice_empty = record.invoice_count == 0
            is_done = record.state == "done"
            is_to_invoice = record.state_guide_dispatch == "to_invoice"
            record.show_create_invoice = False
            record.show_create_bill = False
            record.show_create_customer_credit = False
            record.show_create_vendor_credit = False
            record.show_create_invoice_internal = False

            if is_invoice_empty and is_done and is_to_invoice:
                if record.operation_code == "incoming":
                    record.show_create_bill = not record.is_return
                    record.show_create_vendor_credit = record.is_return

                if record.operation_code == "outgoing":
                    record.show_create_invoice = (
                        not record.is_return
                        and record.sale_id.document != "invoice"
                        and record.type_of_return != "total"
                    )

                    record.show_create_customer_credit = record.is_return

                if record.operation_code == "internal" and record.is_consignment:
                    record.show_create_invoice_internal = True            

    def _compute_invoice_count(self):
        for picking_id in self:
            move_ids = self.env["account.move"].search(
                [
                    ("transfer_ids", "in", picking_id.id),
                    ("state", "!=", "cancel"),
                ]
            )
            picking_id.invoice_count = len(move_ids)

    # @api.depends()
    def _compute_invoice_ids(self):
        for picking in self:
            invoices = self.env["account.move"].search(
                [("transfer_ids", "in", picking.ids)]
            )
            picking.invoice_ids = invoices

    def _compute_invoice_state(self):
        for picking_id in self:
            move_ids = picking_id.env["account.move"].search(
                [("transfer_ids", "in", picking_id.id)]
            )
            if move_ids:
                picking_id.invoice_state = move_ids[0].state
            else:
                picking_id.invoice_state = False

    @api.depends("sale_id.document")
    def _compute_has_document(self):
        for picking in self:
            picking.has_document = bool(picking.sale_id.document)

    @api.depends("is_dispatch_guide", "state", "document", "sale_id", "write_uid")
    def _compute_dispatch_guide_controls(self):
        for picking in self:
            picking.dispatch_guide_controls = False

            if picking.state != "done":
                continue

            # if not picking.sale_id and not picking.operation_code == "internal":
            #     continue

            if picking.document == "invoice":
                continue

            if picking.document == "dispatch_guide":
                picking.dispatch_guide_controls = True

            if picking.is_dispatch_guide:
                picking.dispatch_guide_controls = True

    @api.depends("sale_id")
    def _compute_show_print_button_when_is_dispatch_guide(self):
        for picking in self:
            picking.show_print_button_when_is_dispatch_guide = (
                picking.state == "done"
            ) and picking.is_dispatch_guide

    @api.depends("transfer_reason_id")
    def _compute_is_consignment(self):
        consignment_reason = self.env.ref(
            "l10n_ve_stock_account.transfer_reason_consignment",
            raise_if_not_found=False,
        )
        for picking in self:
            if consignment_reason:
                picking.is_consignment = (
                    picking.transfer_reason_id.id == consignment_reason.id
                )
            else:
                picking.is_consignment = False

    @api.depends("transfer_reason_id", "is_return", "operation_code")
    def _compute_is_dispatch_guide(self):
        consignment_reason = self.env.ref(
            "l10n_ve_stock_account.transfer_reason_consignment",
            raise_if_not_found=False,
        )

        other_causes_reason =  self.env.ref(
            "l10n_ve_stock_account.transfer_reason_other_causes",
            raise_if_not_found=False,
        )
        
        for picking in self:
            picking.is_dispatch_guide = (
                False
                if picking.is_dispatch_guide is None
                else picking.is_dispatch_guide
            )
            if picking.is_return:
                picking.is_dispatch_guide = False
                continue
            if picking.document == "invoice":
                picking.is_dispatch_guide = False
                continue
            elif picking.document == "dispatch_guide":
                picking.is_dispatch_guide = True
                continue
            elif (
                picking.transfer_reason_id
                and (
                    picking.transfer_reason_id.id == consignment_reason.id
                    or picking.transfer_reason_id.id == other_causes_reason.id
                )
            ):
                picking.is_dispatch_guide = True

    def _inverse_is_dispatch_guide(self):
        """Permite editar manualmente is_dispatch_guide para traslados entre almacenes."""
        for picking in self:
            transfer_between_warehouses_reason = self.env.ref(
                "l10n_ve_stock_account.transfer_reason_transfer_between_warehouses",
                raise_if_not_found=False,
            )
            if (
                picking.operation_code == "internal"
                and picking.transfer_reason_id == transfer_between_warehouses_reason
            ):
                continue
            # Para otros casos, no permitir cambios manuales
            # El compute se encarga de establecer el valor correcto

    @api.depends("transfer_reason_id")
    def _compute_is_transfer_between_warehouses(self):
        transfer_between_warehouses_reason = self.env.ref(
            "l10n_ve_stock_account.transfer_reason_transfer_between_warehouses",
            raise_if_not_found=False,
        )
        for picking in self:
            picking.is_transfer_between_warehouses = (
                transfer_between_warehouses_reason
                and picking.transfer_reason_id == transfer_between_warehouses_reason
            )

    def _is_point_of_sale_picking(self):
        """Whether the picking comes from a point of sale order or session."""
        self.ensure_one()
        return "pos_order_id" in self._fields and bool(self.pos_order_id or self.pos_session_id)

    def _allowed_reason_ids_depends(self):
        """The point of sale writes pos_order_id and pos_session_id after creating the picking: the
        reasons are computed again then, only when point_of_sale is installed."""
        depends = ["is_dispatch_guide", "operation_code", "location_dest_id", "is_return"]
        if "pos_order_id" in self._fields:
            depends += ["pos_order_id", "pos_session_id"]
        return depends

    @api.depends(lambda self: self._allowed_reason_ids_depends())
    def _compute_allowed_reason_ids(self):
        for picking in self:
            allowed_reason_ids = []

            reason_refs = {
                "sale": "l10n_ve_stock_account.transfer_reason_sale",
                "transfer_between_warehouses": "l10n_ve_stock_account.transfer_reason_transfer_between_warehouses",
                "export": "l10n_ve_stock_account.transfer_reason_export",
                "self_consumption": "l10n_ve_stock_account.transfer_reason_self_consumption",
                "consignment": "l10n_ve_stock_account.transfer_reason_consignment",
                "repair_improvement": "l10n_ve_stock_account.transfer_reason_repair",
                "external_storage": "l10n_ve_stock_account.transfer_reason_external_storage",
                "other_causes": "l10n_ve_stock_account.transfer_reason_other_causes",
            }

            reasons = {
                key: self.env.ref(ref, raise_if_not_found=False)
                for key, ref in reason_refs.items()
            }

            is_outgoing = picking.operation_code == "outgoing"
            # A point of sale picking is a sale without sale order. point_of_sale is not a
            # dependency, so its fields are only read when the module is installed.
            has_sale = bool(picking.sale_id) or picking._is_point_of_sale_picking()

            # Outgoing with sale
            if is_outgoing and has_sale:
                sale_reason = reasons.get("sale")
                export_reason = reasons.get("export")

                if sale_reason:
                    allowed_reason_ids.append(sale_reason.id)
                    if not picking.transfer_reason_id:
                        picking.transfer_reason_id = sale_reason.id
                if export_reason:
                    allowed_reason_ids.append(export_reason.id)

            # Outgoing without sale
            elif is_outgoing and not has_sale:
                self_consumption_reason = reasons.get("self_consumption")
                other_causes = reasons.get("other_causes")
                repair_improvement = reasons.get("repair_improvement")
                external_storage = reasons.get("external_storage")

                if self_consumption_reason:
                    allowed_reason_ids.append(self_consumption_reason.id)
                if other_causes:
                    allowed_reason_ids.append(other_causes.id)
                if repair_improvement:
                    allowed_reason_ids.append(repair_improvement.id)
                if external_storage:
                    allowed_reason_ids.append(external_storage.id)
                
            # Internal. Mantener en sincronia con INTERNAL_TRANSFER_REASON_CODES
            # (res_company.py): el motivo por defecto de la compania solo puede
            # ser uno de los que se permiten aqui (test_field_domain_matches_
            # allowed_reasons_for_internal lo verifica).
            elif picking.operation_code == "internal":
                consignment_reason = reasons.get("consignment")
                transfer_between_warehouses_reason = reasons.get(
                    "transfer_between_warehouses"
                )
                other_causes = reasons.get("other_causes")

                warehouse = picking.location_dest_id.warehouse_id

                # Consignments and internal transfers
                if consignment_reason:
                    allowed_reason_ids.append(consignment_reason.id)

                if transfer_between_warehouses_reason:
                    allowed_reason_ids.append(transfer_between_warehouses_reason.id)
                if other_causes:
                    allowed_reason_ids.append(other_causes.id)

                if (
                    consignment_reason
                    and warehouse
                    and warehouse.is_consignation_warehouse
                ):
                    # Solo se asigna lo que cambia: asignar un campo no calculado
                    # dentro del compute hace un write() completo por albaran
                    # (fill_historical_transfer_reasons recalcula todos al instalar).
                    if picking.transfer_reason_id != consignment_reason:
                        picking.transfer_reason_id = consignment_reason.id
                    if not picking.is_consignment_readonly:
                        picking.is_consignment_readonly = True
                else:
                    if picking.is_consignment_readonly:
                        picking.is_consignment_readonly = False
                    # Sin una razon valida, el respaldo generico de abajo tomaba la
                    # primera permitida (consignacion) en almacenes que no lo son:
                    # se usa la de la compania o, si no hay, traslado entre almacenes.
                    if picking.transfer_reason_id.id not in allowed_reason_ids:
                        default_reason = picking._get_default_internal_transfer_reason(
                            picking.picking_type_id, picking.company_id, picking.location_dest_id
                        )
                        reason = default_reason or transfer_between_warehouses_reason
                        # Al instalar el modulo sobre albaranes existentes, este calculo
                        # corre antes de cargar data/transfer_reason.xml: no hay motivo
                        # que asignar, y escribir uno vacio dispara
                        # _check_transfer_reason_required y aborta la instalacion. El
                        # post_init_hook rellena los historicos cuando los motivos existen.
                        if reason:
                            picking.transfer_reason_id = reason

            if picking.is_return and reasons["other_causes"]:
                if reasons["other_causes"].id not in allowed_reason_ids and allowed_reason_ids:
                    allowed_reason_ids.append(reasons["other_causes"].id)

            # Force update of transfer_reason_id field to avoid inconsistencies
            if allowed_reason_ids:
                if picking.transfer_reason_id.id not in allowed_reason_ids:
                    picking.transfer_reason_id = allowed_reason_ids[0]

            # if not allowed_reason_ids, then return all options
            picking.allowed_reason_ids = (
                self.env["transfer.reason"].search([])
                if not allowed_reason_ids
                else self.env["transfer.reason"].search(
                    [("id", "in", allowed_reason_ids)]
                )
            )

            # if not allowed_reason_ids, then no option is returned
            # picking.allowed_reason_ids = (
            #     self.env["transfer.reason"].search([("id", "in", allowed_reason_ids)])
            #     if allowed_reason_ids
            #     else self.env["transfer.reason"]
            # )

    @api.depends('transfer_reason_id')
    def _compute_show_other_causes_transfer_reason(self):
        for record in self:
            record.show_other_causes_transfer_reason = False

            if record.transfer_reason_id:
                record.is_dispatch_guide = (
                    False
                    if record.is_dispatch_guide is None
                    else record.is_dispatch_guide
                )

                if record.transfer_reason_id.code == "other_causes":
                    record.show_other_causes_transfer_reason = True
                if record.transfer_reason_id.code == "self_consumption":
                    record.is_dispatch_guide = False

    # === CONSTRAINT METHODS ===#

    @api.constrains("transfer_reason_id", "operation_code")
    def _check_transfer_reason_required(self):
        for record in self:
            if record.operation_code == "internal" and not record.transfer_reason_id:
                raise ValidationError(
                    _(
                        "The 'Transfer Reason' field is mandatory when 'Operation Code' is 'internal'."
                    )
                )

    # === CRON METHODS ===#

    def _cron_generate_invoices_from_pickings(self):
        config_type = (
            self.company_id.invoice_cron_type or self.env.company.invoice_cron_type
        )
        config_time = (
            self.company_id.invoice_cron_time or self.env.company.invoice_cron_time
        )

        if self._is_execution_day(config_type) and self._is_execution_time(config_time):
            self._create_invoices_from_pickings()

    def _is_execution_day(self, config_type):
        today = fields.Date.today()
        last_day = (today.replace(day=1) + timedelta(days=32)).replace(
            day=1
        ) - timedelta(days=1)

        if config_type == "last_day":
            return today == last_day
        else:
            while last_day.weekday() >= 5:
                last_day -= timedelta(days=1)
            return today == last_day

    def _is_execution_time(self, config_time):
        current_time = datetime.now().hour + datetime.now().minute / 60
        return abs(current_time - config_time) <= 0.5

    def _create_invoices_from_pickings(self):
        pickings = self.search(
            [
                ("company_id", "=", self.env.company.id),
                ("state", "=", "done"),
                ("state_guide_dispatch", "=", "to_invoice"),
                ("invoice_count", "=", 0),
            ]
        )

        for picking in pickings:
            try:
                if all([picking.operation_code != "incoming", not picking.is_return]):
                    picking.create_invoice()

                if all([picking.operation_code != "outgoing", not picking.is_return]):
                    picking.create_bill()

                if all([picking.operation_code != "outgoing", picking.is_return]):
                    picking.create_customer_credit()

                if all([picking.operation_code != "incoming", picking.is_return]):
                    picking.create_vendor_credit()

            except Exception as e:
                _logger.error(f"Error invoicing picking {picking.name}: {str(e)}")
                picking.message_post(body=f"Error en facturación automática: {str(e)}")

    def alert_views(self, company_ids_str):
        company_ids = [
            int(cid)
            for cid in re.split(r"[,-]", str(company_ids_str))
            if cid.strip().isdigit()
        ]
        enabled_companies = (
            self.env["res.company"]
            .sudo()
            .browse(company_ids)
            .exists()
            .filtered("show_unbilled_dispatch_guide_banner")
        )
        if not enabled_companies:
            return ""

        domain = self._get_domain_for_return_picking()
        domain.append(("company_id", "in", enabled_companies.ids))

        pickings_combined = self.env["stock.picking"].sudo().search_count(domain)

        today = date.today()
        reference_company = (
            self.env.company
            if self.env.company in enabled_companies
            else enabled_companies[0]
        )
        taxpayer_type = reference_company.taxpayer_type
        result = today  # Valor por defecto

        if taxpayer_type == "special":
            if today.day < 15:
                # Si es antes del 15: mostrar día 15
                result = today.replace(day=15)
            else:
                # Si es 15 o después: último día del mes
                last_day = calendar.monthrange(today.year, today.month)[1]
                result = date(today.year, today.month, last_day)

        elif taxpayer_type in ("ordinary", "formal"):
            # Siempre último día del mes para estos tipos
            last_day = calendar.monthrange(today.year, today.month)[1]
            result = date(today.year, today.month, last_day)

        if pickings_combined == 1:
            return _(
                "You have 1 unbilled dispatch guide as of %(date)s. "
                "If billed in the next period, the Seniat will be Notified.",
                date=result.strftime("%d-%m-%Y"),
            )

        return _  (
            "You have %(pickings_combined)s unbilled dispatch guides as of %(date)s. "
            "If billed in the next period, the Seniat will be Notified."
        ) % {
            "pickings_combined": pickings_combined,
            "date": result.strftime("%d-%m-%Y"),
        }

    def _get_domain_for_return_picking(self):
        return [
            ("state", "=", "done"),
            ("type_delivery_step", "!=", "int"),
            ("transfer_reason_id.code", "!=", "self_consumption"),
            ("state_guide_dispatch", "=", "to_invoice"),
            ("sale_id.document", "!=", "invoice"),
            ("is_return", "=", False),
            ("type_of_return", "!=", "total"),
        ]

    def get_foreign_currency_is_vef(self):
        return self.env.company.foreign_currency_id == self.env.ref("base.VEF")

    @api.depends('is_consignment', 'is_dispatch_guide', 'transfer_reason_id', 'location_dest_id')
    def _compute_partner_required(self):
        consignment_reason = self.env.ref('l10n_ve_stock_account.transfer_reason_consignment', raise_if_not_found=False)
        for picking in self.filtered(lambda p: p.transfer_reason_id):
            picking.partner_required = (
                picking.transfer_reason_id.id == consignment_reason.id
                and picking.is_dispatch_guide
                and picking.is_consignment
                and picking.location_dest_id
                and picking.location_dest_id.partner_id
            )
            picking._assign_partner_from_location()

    @api.onchange('location_dest_id', 'partner_required')
    def _change_required_partner_id(self):
        for picking in self:
            picking._assign_partner_from_location()

    def _get_default_internal_transfer_reason(self, picking_type, company, location_dest):
        """Company default reason for a new internal picking, or an empty recordset.

        Empty when the picking is not internal, when the configured reason is
        not one of those allowed for internal pickings, or when the destination
        is a consignation warehouse (which forces the consignment reason).
        """
        reason = self.env["transfer.reason"]
        if picking_type.code != "internal":
            return reason
        candidate = (company or picking_type.company_id).internal_transfer_reason_id
        warehouse = location_dest.warehouse_id
        if candidate.code in INTERNAL_TRANSFER_REASON_CODES and not (
            warehouse and warehouse.is_consignation_warehouse
        ):
            return candidate
        return reason

    @api.onchange("picking_type_id")
    def _onchange_picking_type_id_default_internal_transfer_reason(self):
        """Prefill the company's default reason for internal transfers (only if still empty)."""
        if self.picking_type_id and not self.transfer_reason_id:
            self.transfer_reason_id = self._get_default_internal_transfer_reason(
                self.picking_type_id, self.company_id, self.location_dest_id
            )

    def button_validate(self):
        '''Override to set the state_guide_dispatch to 'emited' when the transfer reason is 'transfer_between_warehouses'
        and the operational_code is internal
        '''
        self._check_transport_data()
        for picking in self:
            if picking.operation_code == 'internal' and picking.transfer_reason_id.id == self.env.ref('l10n_ve_stock_account.transfer_reason_transfer_between_warehouses').id:
                picking.state_guide_dispatch = 'emited'
        return super(StockPicking, self).button_validate()

    def _assign_partner_from_location(self):
        """Set partner_id from the destination location when required."""
        for picking in self:
            if picking.partner_required:
                partner = picking.location_dest_id.partner_id
                if partner:
                    picking.partner_id = partner.id

    @api.model_create_multi
    def create(self, vals_list):
        vals_list = [self._transport_normalize_vals(dict(vals)) for vals in vals_list]
        for vals in vals_list:
            if vals.get("picking_type_id") and not vals.get("transfer_reason_id"):
                picking_type = self.env["stock.picking.type"].browse(vals["picking_type_id"])
                company = self.env["res.company"].browse(
                    vals.get("company_id") or picking_type.company_id.id or self.env.company.id
                )
                location_dest = self.env["stock.location"].browse(
                    vals.get("location_dest_id") or picking_type.default_location_dest_id.id
                )
                reason = self._get_default_internal_transfer_reason(
                    picking_type, company, location_dest
                )
                if reason:
                    vals["transfer_reason_id"] = reason.id
        records = super().create(vals_list)
        records._assign_partner_from_location()
        return records

    def write(self, vals):
        vals = self._transport_normalize_vals(dict(vals))
        res = super().write(vals)
        for picking in self:
            if picking.partner_required:
                if any(k in vals for k in [
                    'location_dest_id', 'transfer_reason_id',
                    'is_consignment', 'is_dispatch_guide', 'partner_required']):
                    picking._assign_partner_from_location()
        return res

    # === TRANSPORT DATA ===#

    @api.depends("transport_data_source")
    def _compute_transport_data_locked(self):
        # Sin l10n_ve_stock_account_fleet no hay fuente distinta de 'manual':
        # los datos de transporte nunca están bloqueados.
        for picking in self:
            picking.transport_data_locked = False

    @api.model
    def _transport_normalize_vals(self, vals):
        """Placas y cédula en mayúsculas, sin espacios, puntos ni guiones."""
        for fname in TRANSPORT_PLATE_FIELDS:
            if vals.get(fname):
                vals[fname] = re.sub(r"[\s-]", "", vals[fname]).upper()
        if vals.get("transport_driver_vat"):
            vals["transport_driver_vat"] = re.sub(
                r"[\s.-]", "", vals["transport_driver_vat"]
            ).upper()
        return vals

    @api.constrains("transport_driver_vat")
    def _check_transport_driver_vat_is_not_company(self):
        for picking in self:
            vat = picking.transport_driver_vat
            if vat and vat[0] in TRANSPORT_DRIVER_VAT_COMPANY_PREFIXES:
                raise ValidationError(
                    _(
                        "The driver's ID number '%s' belongs to a company, "
                        "government entity or communal council (prefix '%s'), "
                        "not a person."
                    )
                    % (vat, vat[0])
                )

    def _must_check_transport_data(self):
        """True si es una guía de despacho de salida (no recepción) y la
        compañía exige los datos de transporte."""
        self.ensure_one()
        return (
            self.is_dispatch_guide
            and self.picking_type_id.code != "incoming"
            and self.company_id.transport_data_required
        )

    def _get_transport_missing_fields(self):
        """Etiquetas (traducidas) de los datos obligatorios que faltan."""
        self.ensure_one()
        return [
            self._fields[fname]._description_string(self.env)
            for fname in TRANSPORT_REQUIRED_FIELDS
            if not self[fname]
        ]

    def _check_transport_data(self):
        errors = []
        for picking in self.filtered(lambda p: p._must_check_transport_data()):
            missing = picking._get_transport_missing_fields()
            if missing:
                errors.append("%s: %s" % (picking.name, ", ".join(missing)))
        if errors:
            raise UserError(
                _("The following dispatch guides are missing transport data:\n%s")
                % "\n".join(errors)
            )
            
