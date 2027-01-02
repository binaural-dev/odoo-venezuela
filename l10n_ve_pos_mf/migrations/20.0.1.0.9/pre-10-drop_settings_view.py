"""Delete the Settings view of the fiscal machine on databases that were already in 20.0.

Odoo does not run migrations/19.0.3.5.0 when the installed version is already 20.0, so this
script does the same there, before the module is loaded: the view uses fields this version
removes, and the modules loaded before the update ends validate the Settings form with it.

Task: https://binaural.odoo.com/odoo/project.task/86801
"""

from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    view = env.ref("l10n_ve_pos_mf.view_res_config_settings_pos_mf", raise_if_not_found=False)
    if view:
        view.unlink()
