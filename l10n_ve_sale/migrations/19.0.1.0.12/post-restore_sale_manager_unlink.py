"""Give the sales manager back the native delete permission on sale orders (task 87425).

What: sets the delete operation on sale.sale_order_see_all_1 (the ir.access of the sales manager on
    sale.order), which the former override of l10n_ve_sale left as "cru".

Why: l10n_ve_sale no longer redefines that access, but the record belongs to the sale module and
    keeps "cru" until sale itself is updated. Updating only l10n_ve_sale would leave the manager
    without delete.

If it does not run: the manager cannot delete draft or cancelled quotations until the sale module
    is updated.

How to revert: untick Delete on that access in Settings > Technical > Access.
"""

from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    access = env.ref("sale.sale_order_see_all_1", raise_if_not_found=False)
    if access and access._name == "ir.access" and not access.for_unlink:
        access.for_unlink = True
