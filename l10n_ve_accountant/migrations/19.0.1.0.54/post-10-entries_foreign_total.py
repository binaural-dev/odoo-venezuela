"""Fill foreign_total_billed on the entries (account.move with move_type = 'entry') that have it at 0.

What: for every entry whose foreign_total_billed is 0 it stores the sum of foreign_debit of its
    lines. It is a single SQL UPDATE, so no entry is recomputed in Python. Invoices are not
    touched, and neither are the entries that already have a value, so running it twice changes
    nothing.

Why: foreign_total_billed was only computed for invoices; every other entry (payments, POS
    closings, manual entries) was left with 0 stored. The "Total USD" column of the journal
    entries list reads that field, so it showed 0.00 even though the lines had the alternate
    amount (ticket #16650). The compute is fixed in this version; the entries already created keep
    the 0 until this runs.

If it does not run: the old entries keep "Total USD" at 0.00 in the list (a view problem only:
    balances and reports do not use the field). New entries are fine.

How to revert: it is not reverted. It overwrites 0, which is the bug itself, with the sum of the
    alternate debit of the lines.

Task: https://www.binauraldev.com/odoo/helpdesk/89/tickets/16612
"""

import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    cr.execute(
        """
        UPDATE account_move move
           SET foreign_total_billed = totals.total
          FROM (
                SELECT line.move_id, SUM(line.foreign_debit) AS total
                  FROM account_move_line line
                 GROUP BY line.move_id
               ) totals
         WHERE totals.move_id = move.id
           AND move.move_type = 'entry'
           AND COALESCE(move.foreign_total_billed, 0) = 0
           AND COALESCE(totals.total, 0) <> 0
        """
    )
    _logger.info("foreign_total_billed filled on %s entries", cr.rowcount)
