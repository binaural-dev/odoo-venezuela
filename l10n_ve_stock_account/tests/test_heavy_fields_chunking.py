from contextlib import ExitStack
from unittest.mock import patch

from odoo.addons.l10n_ve_base.models import base as chunked
from odoo.addons.l10n_ve_stock_account.models.stock_picking import (
    DEPENDENCY_COLUMNS,
    HEAVY_RECOMPUTE_DONE_FLAG,
)
from odoo.orm import fields as orm_fields
from odoo.tests import tagged

from .common import StockAccountTestCommon


@tagged("post_install", "-at_install", "test_heavy_fields_chunking")
class TestHeavyFieldsChunking(StockAccountTestCommon):
    """The one-time catch-up in _l10n_ve_stock_account_protect_heavy_fields relies on
    l10n_ve_base's generic chunked recompute (models/base.py) instead of its own
    commit()-per-batch loop: it must never call cr.commit() itself, and the catch-up must run
    while env.transaction.protected is still empty, so the generic mechanism actually chunks it.

    Assertions read l10n_ve_base's own log output (BLOCK_SIZE/THRESHOLD patched small) rather
    than monkeypatching _recompute_field on stock.picking's synthesized registry class: Odoo
    builds that class by combining every module's `_inherit`, and patching it directly does not
    reliably intercept the calls l10n_ve_base.models.base.Base makes through super() -- the log
    is what l10n_ve_base itself guarantees to emit, so it is the stable thing to assert on.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Picking = cls.env["stock.picking"]
        cls.warehouse = cls.env["stock.warehouse"].search(
            [("company_id", "=", cls.company.id)], limit=1
        )
        cls.internal_type = cls.warehouse.int_type_id
        cls.src = cls.warehouse.lot_stock_id
        cls.dest = cls.env["stock.location"].create(
            {"name": "Chunking Dest 90061", "usage": "internal", "location_id": cls.src.id}
        )

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param(HEAVY_RECOMPUTE_DONE_FLAG, False)
        self.env.registry.__dict__.pop("_l10n_ve_stock_account_heavy_fields_protected", None)
        self.addCleanup(self._pop_leftover_protection)

    def _pop_leftover_protection(self):
        """Leave env.transaction.protected as this test found it, win or lose."""
        if self.env.registry.__dict__.pop("_l10n_ve_stock_account_heavy_fields_protected", None):
            self.env.transaction.protected.popmap()

    def _loading(self, stack, block_size=3, threshold=0):
        """Make l10n_ve_base's generic chunker engage, with small and EXACT blocks, as if this
        ran inside an actual -u/-i (chunked._applies bails out unless registry._init is set).

        PREFETCH_MAX must be patched down too: the ORM prefetches up to PREFETCH_MAX pending ids
        per record read, which otherwise silently grows a "block of 3" into however many ids
        were still pending for that field -- the same patch l10n_ve_base's own
        test_chunked_recompute.py uses to get deterministic block sizes.
        """
        stack.enter_context(patch.object(self.env.registry, "_init", True))
        stack.enter_context(patch.object(chunked, "BLOCK_SIZE", block_size))
        stack.enter_context(patch.object(chunked, "THRESHOLD", threshold))
        stack.enter_context(patch.object(orm_fields, "PREFETCH_MAX", 1))

    def _pickings(self, count):
        pickings = self.Picking.create([
            {
                "picking_type_id": self.internal_type.id,
                "location_id": self.src.id,
                "location_dest_id": self.dest.id,
                "company_id": self.company.id,
            }
            for _ in range(count)
        ])
        self.env.flush_all()
        return pickings

    def test_catch_up_never_commits(self):
        """No cr.commit() anywhere in the one-time catch-up: the -u stays one atomic unit."""
        self._pickings(7)
        original_commit = type(self.env.cr).commit
        with ExitStack() as stack:
            self._loading(stack)
            commit = stack.enter_context(
                patch.object(type(self.env.cr), "commit", autospec=True, side_effect=original_commit)
            )
            self.Picking._l10n_ve_stock_account_protect_heavy_fields()
        self.assertFalse(commit.called)

    def test_catch_up_goes_through_the_generic_chunker_in_blocks(self):
        """The catch-up is chunked by l10n_ve_base (not a single whole-table call), and that only
        happens while env.transaction.protected is still empty (chunked._applies steps aside
        otherwise) -- so this also proves the catch-up runs before protection is pushed.
        """
        self._pickings(7)
        with self.assertLogs("odoo.addons.l10n_ve_base.models.base", level="INFO") as captured:
            with ExitStack() as stack:
                self._loading(stack)
                self.Picking._l10n_ve_stock_account_protect_heavy_fields()

        messages = "\n".join(captured.output)
        self.assertIn("allowed_reason_ids: 7 registros pendientes, se calculan en bloques de 3", messages)
        self.assertIn("allowed_reason_ids: listo (3 bloques)", messages)

    def test_protection_is_pushed_after_the_catch_up(self):
        """Once the method returns, the 13 fields are protected for the rest of this module's load."""
        pickings = self._pickings(3)
        with ExitStack() as stack:
            self._loading(stack)
            self.Picking._l10n_ve_stock_account_protect_heavy_fields()

        self.assertTrue(self.env.transaction.protected)
        field = self.Picking._fields["is_dispatch_guide"]
        protected_ids = self.env.transaction.protected.get(field, frozenset())
        self.assertTrue(set(pickings.ids) <= protected_ids)

    def test_second_call_in_the_same_process_is_a_no_op(self):
        """The pool-level guard still protects against re-running per every module touching
        stock.picking, exactly as before."""
        self._pickings(3)
        with ExitStack() as stack:
            self._loading(stack)
            self.Picking._l10n_ve_stock_account_protect_heavy_fields()

        with self.assertRaises(AssertionError):
            # assertLogs itself raises if nothing was logged at that level -- exactly what a
            # second, same-process call must do: nothing left to recompute, nothing to log.
            with self.assertLogs("odoo.addons.l10n_ve_stock_account.models.stock_picking", level="INFO"):
                self.Picking._l10n_ve_stock_account_protect_heavy_fields()

    def test_dependency_columns_backfill_default_when_recreated(self):
        """Unlike MISSING_COLUMNS, nothing recomputes DEPENDENCY_COLUMNS afterward, so recreating
        one must also backfill its field's own default on every existing row -- a plain `ADD
        COLUMN IF NOT EXISTS` alone would otherwise leave every pre-existing sale order/warehouse
        with a NULL document/is_consignation_warehouse forever, since the ORM only applies a
        field's default when it creates the column itself (task 90061 review)."""
        sale_order = self.env["sale.order"].create({
            "partner_id": self.env["res.partner"].create({"name": "Dependency Columns Partner"}).id,
            "company_id": self.company.id,
        })
        self.env.flush_all()
        row_id_by_table = {
            "stock_warehouse": self.warehouse.id,
            "sale_order": sale_order.id,
        }
        for table, column, pg_type, sql_default in DEPENDENCY_COLUMNS:
            self.env.cr.execute(f'ALTER TABLE "{table}" DROP COLUMN "{column}"')
        self.env.registry.__dict__.pop("_l10n_ve_stock_account_missing_columns_created", None)

        self.Picking._l10n_ve_stock_account_create_missing_columns()

        for table, column, pg_type, sql_default in DEPENDENCY_COLUMNS:
            self.env.cr.execute(
                f'SELECT "{column}" FROM "{table}" WHERE id = %s', (row_id_by_table[table],)
            )
            self.assertIsNotNone(
                self.env.cr.fetchone()[0], f"{table}.{column} was not backfilled"
            )

    def test_done_flag_skips_the_catch_up_but_still_protects(self):
        """Once the ICP flag is set, a later call (another module touching stock.picking in the
        same run) still protects, but never repeats the expensive recompute."""
        self._pickings(3)
        with ExitStack() as stack:
            self._loading(stack)
            self.Picking._l10n_ve_stock_account_protect_heavy_fields()
        self._pop_leftover_protection()

        with self.assertRaises(AssertionError):
            with self.assertLogs("odoo.addons.l10n_ve_stock_account.models.stock_picking", level="INFO"):
                self.Picking._l10n_ve_stock_account_protect_heavy_fields()

        self.assertTrue(self.env.transaction.protected)
