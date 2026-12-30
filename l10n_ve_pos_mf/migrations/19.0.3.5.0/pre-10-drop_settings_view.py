"""Delete the Settings view of the fiscal machine before the module is loaded.

What:
    Deletes l10n_ve_pos_mf.view_res_config_settings_pos_mf and its external id.

Why:
    This version removes the view and its fields (pos_access_button_mf, message_in_head) from
    Settings. Odoo deletes the views a module no longer has when the whole update ends, and the
    modules loaded in between (l10n_ve_pos_self_order) validate the Settings form with it: the
    update stopped with 'Field "pos_access_button_mf" does not exist'.

If it does not run: the update fails with that error if l10n_ve_pos_self_order is installed.

How to revert: update to the previous version of the module, which creates the view again.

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
