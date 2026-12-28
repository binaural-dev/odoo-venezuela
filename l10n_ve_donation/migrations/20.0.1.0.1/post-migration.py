import json
from ast import literal_eval

from odoo import SUPERUSER_ID, api

OLD_SCRAP_DOMAIN = [("is_scrap", "=", True), ("is_donation", "=", False)]
SCRAP_DOMAIN = "[('is_scrap', '=', True)]"


def migrate(cr, version):
    """The native action of the scraps (`stock.stock_scrapped_moves_action`, a list of
    `stock.move` in Odoo 20) keeps the domain that the donation by scrap wrote on it: updating
    `stock` does not reset it, because the action is not declared again. With
    `stock.move.is_donation` gone (the donation by scrap left the module), opening Inventory >
    Scrap fails with `Invalid field stock.move.is_donation`.

    The domain goes back to the one of the core only if it still is the one the module wrote, so a
    domain somebody set on purpose is left alone.
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    action = env.ref("stock.stock_scrapped_moves_action", raise_if_not_found=False)
    if not action or not action.domain:
        return
    try:
        domain = literal_eval(action.domain)
    except (ValueError, SyntaxError):
        try:
            domain = json.loads(action.domain)
        except ValueError:
            return
    if not isinstance(domain, list):
        return
    if [tuple(leaf) if isinstance(leaf, list) else leaf for leaf in domain] == OLD_SCRAP_DOMAIN:
        action.domain = SCRAP_DOMAIN
