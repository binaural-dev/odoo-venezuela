"""Log, per company, the PoS cross moves left in draft before task 86801.

What:
    Calls account.move._l10n_ve_pos_log_legacy_draft_crosses once: it finds the draft cross moves
    (in the cross_account_journal of a payment method, recognized by the references 19.0 gave them)
    that have no pos_cross_session_id, and writes them to the log per company, split into sales (and,
    among them, the cash ones with the sign of ticket 15219) and the rest (cash in/out,
    differences). It does not post, cancel or change anything.

Why:
    Before this version every cross move was created in draft. Posted now, those drafts do not
    create their line in the real journal (they lack pos_cross_session_id and
    pos_cross_payment_method_id), and the cash sale ones carry the sign of ticket 15219, which
    this version fixes: posting them loads the method's transitory account twice. Accounting has
    to handle them by hand following the deployment checklist (cancel the sales and differences,
    post the cash in/out), and this log tells which ones they are.

If it does not run: nothing changes in the data; the drafts have to be found by hand in the
    cross journals.

How to revert: nothing to revert, it only writes to the log.

Task: https://binaural.odoo.com/odoo/project.task/86801
"""

from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["account.move"]._l10n_ve_pos_log_legacy_draft_crosses()
