"""Uninstall the Binaural modules that were dropped in v20 without a successor.

What: marks as "to remove" the modules of MODULES_TO_RETIRE that are still installed, together
    with the installed modules that depend on them; Odoo uninstalls them at the end of the -u
    (step 5 of load_modules) and their records go with them (views, actions, menus, access rules).
    Same pattern as 19.0.1.0.2 end-10-retire_modules_without_successor.py, written with plain SQL
    because odoo.upgrade.util only exists on the upgrade platform, not on a regular Odoo.sh deploy.
    - l10n_ve_stock_reports: removed in binaural-dev/odoo-venezuela#1668 (task 85215). It relied on
      stock.valuation.layer and duplicated the wizard.stock.book.report model of
      l10n_ve_inventory_book, which is the inventory book in use. It keeps no data of its own: its
      only model is a wizard.

Why: removing the code leaves the module installed in the databases that had it. Every start logs
    "Some modules are not loaded", and every update that marks it "to upgrade" ends with "Some
    modules have inconsistent states", which fails the Odoo.sh build (20.0-alpha.1, 2026-11-30).

    It is a "pre" script on purpose: the module leaves the "installed" and "to upgrade" states
    before load_modules checks them, so the update that retires it logs no error. Uninstalling works
    without the code on disk: module_uninstall() works from ir_model_data, and a record that another
    module also declares (the wizard.stock.book.report model of l10n_ve_inventory_book) is kept.

If it does not run: the module stays installed without its code, and every Odoo.sh build that
    updates it fails.

How to revert: nothing to restore; the module had no stored data.
"""

import logging

_logger = logging.getLogger(__name__)

MODULES_TO_RETIRE = [
    "l10n_ve_stock_reports",
]

INSTALLED_STATES = ("installed", "to upgrade", "to install")


def migrate(cr, version):
    if not version:
        return

    cr.execute(
        """
        WITH RECURSIVE retire(name) AS (
            SELECT unnest(%s::varchar[])
             UNION
            SELECT m.name
              FROM ir_module_module m
              JOIN ir_module_module_dependency d ON d.module_id = m.id
              JOIN retire r ON d.name = r.name
        )
        SELECT m.name
          FROM ir_module_module m
          JOIN retire r ON r.name = m.name
         WHERE m.state IN %s
        """,
        [MODULES_TO_RETIRE, INSTALLED_STATES],
    )
    names = sorted(name for (name,) in cr.fetchall())
    if not names:
        return

    cr.execute("UPDATE ir_module_module SET state = 'to remove' WHERE name IN %s", [tuple(names)])
    _logger.info(
        "Retired modules (dropped in v20 without a successor), uninstalled at the end of the update: %s",
        ", ".join(names),
    )

    dependants = sorted(set(names) - set(MODULES_TO_RETIRE))
    if dependants:
        _logger.warning(
            "Uninstalled because they depend on a retired module, check they were not needed: %s",
            ", ".join(dependants),
        )
