"""Show the fiscal machine button in every register that is not a kiosk.

What:
    Sets access_button_mf in the registers that had it unchecked, except the kiosks.

Why:
    The option is no longer in Settings: a register always shows the button (the digital and the
    operative ones hide it on their own), so an unchecked one could not be checked again. In a
    kiosk the option decides whether the fiscal invoice is printed, so its value is kept.

If it does not run: the registers with the option unchecked stay without the button, and without
    the connection to the fiscal machine that comes with it.

How to revert: uncheck access_button_mf in the registers named in the log.

Task: https://binaural.odoo.com/odoo/project.task/86801
"""

import logging

from odoo.tools import SQL
from odoo.tools.sql import column_exists

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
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
