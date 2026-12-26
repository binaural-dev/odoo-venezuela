from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["account.move"]._tfhka_backfill_sent_number()
    env["account.retention"]._tfhka_backfill_sent_number()
