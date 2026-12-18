import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    # type_steps se guardaba sin @api.depends: en almacenes creados tras instalar la
    # localizacion quedo NULL. Solo se recalcula este campo. type_delivery_step de los
    # traslados es store=True, pero su computo llama a _get_type_steps() directamente y no
    # lee el type_steps guardado, por eso no necesita migracion.
    env = api.Environment(cr, SUPERUSER_ID, {})
    types = env["stock.picking.type"].with_context(active_test=False).search([])
    if not types:
        return
    cr.execute("SELECT id, type_steps FROM stock_picking_type WHERE id IN %s", (tuple(types.ids),))
    before = dict(cr.fetchall())
    env.add_to_compute(types._fields["type_steps"], types)
    types.flush_recordset(["type_steps"])
    types.invalidate_recordset(["type_steps"])
    changed = sum(1 for t in types if before.get(t.id) != (t.type_steps or None))
    _logger.info("l10n_ve_stock: type_steps recalculado, %s de %s tipos cambiaron", changed, len(types))
