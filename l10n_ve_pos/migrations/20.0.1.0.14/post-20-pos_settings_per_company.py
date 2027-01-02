"""Move four PoS settings to the company on databases that were already in 20.0.

Odoo does not run migrations/19.0.1.38.0 when the installed version is already 20.0, so this
script does the same there: a company gets each setting checked if any of its active registers
had it checked, and the companies whose registers did not agree are written to the log. A
database that comes from 19.0 has them moved already, and the old columns of pos_config must not
rewrite what the company chose after that.

Task: https://binaural.odoo.com/odoo/project.task/86801
"""

import logging

from odoo.tools import SQL
from odoo.tools.sql import column_exists

_logger = logging.getLogger(__name__)

# Column of pos_config -> column of res_company
SETTINGS = {
    "allow_product_creation_in_pos": "pos_allow_product_creation",
    "amount_to_zero": "pos_amount_to_zero",
    "sell_kit_from_another_store": "pos_sell_kit_from_another_store",
    "activate_barcode_strict_mode": "pos_activate_barcode_strict_mode",
}


def migrate(cr, version):
    if not version or not version.startswith("20."):
        return
    for old, new in SETTINGS.items():
        if not column_exists(cr, "pos_config", old):
            continue
        cr.execute(SQL(
            """
            SELECT company_id,
                   array_agg(name) FILTER (WHERE %(old)s IS TRUE),
                   array_agg(name) FILTER (WHERE %(old)s IS NOT TRUE)
              FROM pos_config
             WHERE active
          GROUP BY company_id
            HAVING bool_or(%(old)s IS TRUE)
            """,
            old=SQL.identifier(old),
        ))
        for company_id, checked, unchecked in cr.fetchall():
            cr.execute(SQL(
                "UPDATE res_company SET %s = TRUE WHERE id = %s", SQL.identifier(new), company_id
            ))
            if unchecked:
                _logger.warning(
                    "PoS setting %s is now per company and is checked in company %s: it was "
                    "checked in %s and it was not in %s.",
                    old, company_id, checked, unchecked,
                )
