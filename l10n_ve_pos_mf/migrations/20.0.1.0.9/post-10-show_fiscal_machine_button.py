"""Show the fiscal machine button in every register on databases that were already in 20.0.

Odoo does not run migrations/19.0.3.5.0 when the installed version is already 20.0, so this
script does the same there: it sets access_button_mf in the registers that had it unchecked,
except the kiosks. A database that comes from 19.0 has it set already.

Task: https://binaural.odoo.com/odoo/project.task/86801
"""

import logging

from odoo.tools import SQL
from odoo.tools.sql import column_exists

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version or not version.startswith("20."):
        return
    # self_ordering_mode belongs to pos_self_order, which may not be installed.
    not_kiosk = SQL()
    if column_exists(cr, "pos_config", "self_ordering_mode"):
        not_kiosk = SQL("AND self_ordering_mode IS DISTINCT FROM 'kiosk'")
    cr.execute(SQL(
        """
        UPDATE pos_config
           SET access_button_mf = TRUE
         WHERE access_button_mf IS NOT TRUE %s
     RETURNING id, name
        """,
        not_kiosk,
    ))
    rows = cr.fetchall()
    if rows:
        _logger.warning("PoS that now show the fiscal machine button: %s", rows)
