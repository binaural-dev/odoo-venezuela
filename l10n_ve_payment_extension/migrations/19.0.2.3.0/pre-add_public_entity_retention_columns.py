"""Create the new stored columns of invoices and contacts before the update.

What: adds to account_move the columns of the stamp tax (1x1000) and social
    responsibility retentions (rates, base and amortized advance) and to
    res_partner the stamp tax and social responsibility rates and base, all
    empty.

Why: they are stored computed fields. Without the columns, the update would
    compute them for every existing invoice and contact. Existing records are
    not invoices to public entities yet, so empty is already their value.

If it does not run: the update computes them record by record. The result is
    the same, it only takes longer on large databases.

How to revert: nothing to revert; the columns are dropped with the module.

Task: ta 88808
"""

from odoo.tools import sql

COLUMNS = {
    "account_move": {
        "advance_amortized_amount": "numeric",
        "stamp_rate": "double precision",
        "stamp_base": "varchar",
        "social_resp_rate": "double precision",
    },
    "res_partner": {
        "stamp_rate": "double precision",
        "stamp_base": "varchar",
        "social_resp_rate": "double precision",
    },
}


def migrate(cr, version):
    for table, columns in COLUMNS.items():
        for column, column_type in columns.items():
            if not sql.column_exists(cr, table, column):
                sql.create_column(cr, table, column, column_type)
