"""Removes the stored copy of the receipt view that prints the change, so the
module loads it again from its data file.

What: deletes the view ``l10n_ve_pos.pos_order_receipt_change_foreign`` and its
xmlid via SQL. Loading this module right after creates it again, with the
current xpath.

Why: on 2026-11-30 Odoo 20 rewrote the change row of
``point_of_sale.pos_order_receipt`` (odoo/odoo@ba99d1c232): one cell instead of
the ``t-if``/``t-else`` pair the old xpath anchored to. While this module loads,
the first template of ``report/pos_order_receipt.xml`` is written before this
one, and Odoo validates the whole receipt with every view of the module still
as stored in the database. The stored copy of this view cannot find its anchor
and the ParseError aborts the update, even though the data file already has
the new xpath.

If it does not run: the -u of this module (or a -u all) dies on
``report/pos_order_receipt.xml`` line 3 with "Element '<xpath
expr="//td[@name='change']/following-sibling::td[@t-else]">' cannot be located
in parent view", as it did on Odoo.sh on 2026-12-09.

Why a pre- script of this same module is enough: during an update Odoo only
applies the views of the modules already loaded and of the one being loaded.
This module's views do not count until it loads, and this script runs right
before that.

Why SQL and not the ORM: in a pre- script the model is not fully set up yet,
and an unlink() on ir.ui.view validates the tree against it. The view has no
inheriting views: nothing points to it.

How to revert: not needed. Loading the module creates the view again.
"""

MODULE = "l10n_ve_pos"
VIEW = "pos_order_receipt_change_foreign"


def migrate(cr, version):
    cr.execute(
        """
        DELETE FROM ir_ui_view
         WHERE id IN (
                SELECT res_id
                  FROM ir_model_data
                 WHERE module = %s AND name = %s AND model = 'ir.ui.view'
               )
        """,
        (MODULE, VIEW),
    )
    cr.execute(
        "DELETE FROM ir_model_data WHERE module = %s AND name = %s AND model = 'ir.ui.view'",
        (MODULE, VIEW),
    )
