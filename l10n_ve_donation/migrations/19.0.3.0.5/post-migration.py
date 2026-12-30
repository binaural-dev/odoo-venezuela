from ast import literal_eval

from odoo import SUPERUSER_ID, api

# Domain that version 17 of the module wrote on the native Scrap action to keep
# the donation scraps out of it. Version 19 has no donation by scrap and
# `stock.scrap.is_donation` no longer exists.
OLD_SCRAP_DOMAIN = [("is_donation", "=", False)]


def migrate(cr, version):
    """The native action `stock.action_stock_scrap` keeps the domain that
    version 17 of this module wrote on it: updating `stock` does not reset it,
    because its XML does not declare a domain. With the field gone, opening
    Inventory or Manufacturing > Scrap fails with `Invalid field
    stock.scrap.is_donation`.

    The domain is emptied (as on a new install, where the action has none) only
    if it still is the one the module wrote, so a domain somebody set on
    purpose is left alone.
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    action = env.ref("stock.action_stock_scrap", raise_if_not_found=False)
    if not action or not action.domain:
        return
    try:
        domain = literal_eval(action.domain)
    except (ValueError, SyntaxError):
        return
    if not isinstance(domain, list):
        return
    if [tuple(leaf) if isinstance(leaf, list) else leaf for leaf in domain] == OLD_SCRAP_DOMAIN:
        action.domain = False
