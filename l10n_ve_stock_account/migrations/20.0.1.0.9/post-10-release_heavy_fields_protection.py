"""Release the protection StockPicking._auto_init pushed for this module's heavy fields.

What: calls StockPicking._l10n_ve_stock_account_release_heavy_fields_protection(), which pops
the env.transaction.protected layer _l10n_ve_stock_account_protect_heavy_fields pushed and
deliberately left pushed, now that this module's own data/views have finished loading too on an
upgrade. No-op if that method never pushed one this run.

Why this only covers an upgrade: this script runs through Odoo's migration framework, which
odoo/modules/loading.py only invokes when the module's state is 'to upgrade' (see
odoo/modules/migration.py MigrationManager.migrate_module) -- never on a fresh install. The
fresh-install case is covered by __init__.py's post_init_hook instead, which calls the same
method; see _l10n_ve_stock_account_release_heavy_fields_protection's docstring in
models/stock_picking.py for why both are needed.

Same script as migrations/19.0.2.1.14/, which does not run on a database that is already on
19.0.2.1.14 or later, or on the 20.0 series.

Task: https://binaural.odoo.com/odoo/action-341/87317
"""

from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["stock.picking"]._l10n_ve_stock_account_release_heavy_fields_protection()
