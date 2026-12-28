from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["pos.config"].with_context(active_test=False).search(
        [("self_ordering_mode", "!=", "nothing")]
    )._translate_self_order_custom_btn()
