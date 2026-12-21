"""Create the payment rate columns with the rate of each payment's move, before the ORM recomputes them.

What: creates whichever of foreign_currency_id, foreign_rate and foreign_inverse_rate
    account_payment lacks, and fills it from the payment's journal entry (account_move), which
    already keeps the rate the payment was posted with. Where the move has foreign_rate = 0 but an
    inverse rate, foreign_rate is taken as 1 / foreign_inverse_rate. Where the move has no
    alternate currency, the one of the payment's company is used.

Why: databases of the operativa line (binaural_* base modules, no odoo-venezuela) come out of
    the Odoo upgrade service without these payment columns (binaural_accountant declared them in
    v16/v17, but the service drops the columns of modules it does not know). In v19 this module
    declares them stored and computed by _compute_rate, so when the ORM creates the columns it recomputes them on every payment through
    res.currency.rate.compute_rate, which looks for a rate dated exactly on the payment date and
    raises otherwise. Any payment on a day without a rate (weekends, holidays) stops the whole
    update: castic_19_operativo had 646 payments on 139 such dates, the first on 2024-03-18
    ("There is no rate assigned for USD on 2024-03-18"). Even where a rate exists, the recompute
    would replace the rate the payment was really posted with by the one in the rate table, and
    compute_rate looks it up in the active company (the main one during the update), not in the
    payment's.

    The ORM does not recompute a stored computed field whose column already exists when the model
    is loaded, so the columns are created here, in pre-.

    It does not depend on the version the module comes from: the operativa databases arrive with
    the binaural_* versions (16.0.x or 17.0.x). On a database of the homologated line, or one
    born in 19, the column already exists and nothing is done. It does not need upgrade-util.

    The move and company columns it reads come from the same v16/v17 module, so the service may
    have dropped them too: each one is only read if it exists. A payment whose move has no rate
    left keeps its columns empty, and the count is logged.

If it does not run: on an operativa database the update stops in l10n_ve_accountant with
    "There is no rate assigned for USD on <date>" as soon as one payment falls on a day without a
    rate; where it does not stop, every payment gets the rate-table rate instead of its own.

How to revert: restore the database. The moves are only read.

Task: https://binaural.odoo.com/odoo/action-1963/4199/action-345/82849
"""

import logging

from odoo.tools.sql import column_exists, create_column

_logger = logging.getLogger(__name__)

TABLE = "account_payment"
COLUMN_TYPES = {
    "foreign_currency_id": "int4",
    "foreign_rate": "numeric",
    "foreign_inverse_rate": "numeric",
}


def _source_expressions(cr):
    """Return the SQL that gives each payment column from the move (m) and its company (c).

    Only the source columns that exist are used; a column with no source left is NULL.
    """
    move = {
        name: column_exists(cr, "account_move", name)
        for name in ("foreign_currency_id", "foreign_rate", "foreign_inverse_rate")
    }
    currencies = [
        source
        for source, exists in (
            ("m.foreign_currency_id", move["foreign_currency_id"]),
            ("c.foreign_currency_id", column_exists(cr, "res_company", "foreign_currency_id")),
        )
        if exists
    ]
    from_inverse = "NULL::numeric"
    inverse = "NULL::numeric"
    if move["foreign_inverse_rate"]:
        from_inverse = (
            "CASE WHEN COALESCE(m.foreign_inverse_rate, 0) <> 0 THEN 1 / m.foreign_inverse_rate END"
        )
        inverse = "m.foreign_inverse_rate"
    rate = from_inverse
    if move["foreign_rate"]:
        rate = "COALESCE(CASE WHEN COALESCE(m.foreign_rate, 0) = 0 THEN %s END, m.foreign_rate)" % (
            from_inverse
        )
        if not move["foreign_inverse_rate"]:
            inverse = "CASE WHEN COALESCE(m.foreign_rate, 0) <> 0 THEN 1 / m.foreign_rate END"
    return {
        "foreign_currency_id": "COALESCE(%s)" % ", ".join(currencies) if currencies else "NULL",
        "foreign_rate": rate,
        "foreign_inverse_rate": inverse,
    }


def migrate(cr, version):
    """Create and fill each missing payment column on its own.

    The two rates share _compute_rate: if only one is missing, the ORM would create it and
    recompute both.
    """
    missing = [name for name in COLUMN_TYPES if not column_exists(cr, TABLE, name)]
    if not missing:
        return

    for name in missing:
        create_column(cr, TABLE, name, COLUMN_TYPES[name])
    sources = _source_expressions(cr)
    cr.execute(
        """
        UPDATE account_payment p
           SET %s
          FROM account_move m
          JOIN res_company c ON c.id = m.company_id
         WHERE m.id = p.move_id
        """
        % ", ".join("%s = %s" % (name, sources[name]) for name in missing)
    )
    _logger.info(
        "Payment columns %s taken from their move on %s payments", ", ".join(missing), cr.rowcount
    )

    if "foreign_currency_id" in missing and column_exists(cr, "res_company", "foreign_currency_id"):
        cr.execute(
            """
            UPDATE account_payment p
               SET foreign_currency_id = c.foreign_currency_id
              FROM res_company c
             WHERE c.id = p.company_id
               AND p.foreign_currency_id IS NULL
            """
        )
    if "foreign_rate" not in missing:
        return
    cr.execute("SELECT count(*) FROM account_payment WHERE COALESCE(foreign_rate, 0) = 0")
    without_rate = cr.fetchone()[0]
    if without_rate:
        _logger.warning(
            "%s payments have no rate in their move either; they keep foreign_rate = 0", without_rate
        )
