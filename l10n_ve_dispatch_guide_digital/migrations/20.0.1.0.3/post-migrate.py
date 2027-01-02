"""Mark the dispatch guides whose last TFHKA submission got no answer.

What: fills ``tfhka_sent_number`` on the pickings whose last ``/Emision`` call in
``tfhka.api.log`` has no definitive answer.

Why: the field is new, so a guide left in error before this version carries no trace
of the number it sent, and retrying it could issue it twice.

If it does not run: those guides are retried without asking TFHKA first.

How to revert: empty ``tfhka_sent_number`` on the pickings.
"""

from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["stock.picking"]._tfhka_backfill_sent_number()
