"""Move four PoS settings from the register (pos.config) to its company (res.company).

What:
    "Allow product creation", "Amount to zero", "Sell Kit From Another Store" and "Activate
    Barcode Strict Mode" become fields of the company. A company gets each one checked if any of
    its active registers had it checked. The companies whose registers did not agree are written
    to the log, because there the setting changes for some registers.

Why:
    pos.config now reads them from the company (related, not stored). The stored columns of
    pos_config keep the old values, but nothing reads them anymore.

If it does not run: the four settings are unchecked in every company until someone checks them.

How to revert: go back to the previous version of the module. The columns of pos_config are not
    touched, so every register recovers its own value.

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
    if not version:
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
