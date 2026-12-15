"""Absorb binaural_pos_orden_cuadrada, whose code now lives in l10n_ve_pos.

What: hands the external ids of binaural_pos_orden_cuadrada over to l10n_ve_pos (the ones l10n_ve_pos
    already has are dropped) and deletes the module record.

Why: the option "Require Zero Change to Validate" (pos.config.require_zero_change) moved here and the
    module was removed from integra-addons. A database that had it installed would keep a module with
    no code ("Some modules are not loaded, some dependencies or manifest may be missing") and its
    settings view, which shows the option twice. The column keeps its name, so each point of sale
    keeps the value it had.

Why a pre- script: Odoo logs that error before running the end- scripts. And it is not a regular
    uninstall, so nothing the module created is dropped before l10n_ve_pos takes it over.

The view of the old module becomes an external id that l10n_ve_pos does not declare, so Odoo deletes
it at the end of the update (ir.model.data._process_end).

If it does not run: the option still works, with the error and the duplicated setting above.

How to revert: nothing to revert, no business data is changed.

Task: https://binaural.odoo.com/odoo/project.task/85637
"""

ABSORBED = "binaural_pos_orden_cuadrada"
INTO = "l10n_ve_pos"


def migrate(cr, version):
    if not version:
        return
    cr.execute(
        """
        DELETE FROM ir_model_data old
              USING ir_model_data new
              WHERE old.module = %s
                AND new.module = %s
                AND new.name = old.name
        """,
        [ABSORBED, INTO],
    )
    cr.execute("UPDATE ir_model_data SET module = %s WHERE module = %s", [INTO, ABSORBED])
    cr.execute(
        "DELETE FROM ir_model_data WHERE module = 'base' AND name = %s", [f"module_{ABSORBED}"]
    )
    cr.execute("DELETE FROM ir_module_module WHERE name = %s", [ABSORBED])
