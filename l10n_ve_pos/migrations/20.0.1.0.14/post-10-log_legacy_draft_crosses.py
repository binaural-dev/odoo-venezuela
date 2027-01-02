"""Log the draft cross moves of before task 86801 on databases that were already in 20.0.

Odoo does not run migrations/19.0.1.38.0 when the installed version is already 20.0, so this
script does the same there: it only writes to the log, see that script for the details. A
database that comes from 19.0 has them logged already.

Task: https://binaural.odoo.com/odoo/project.task/86801
"""

from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    if not version or not version.startswith("20."):
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["account.move"]._l10n_ve_pos_log_legacy_draft_crosses()
