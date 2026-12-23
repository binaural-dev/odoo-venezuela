"""Keep account.tax.fiscal_code now that l10n_ve_mf_base defines it.

What: if it does not exist, creates the xmlid l10n_ve_mf_base.field_account_tax__fiscal_code
    pointing to the field already in the database.

Why: up to the previous version this module defined the field. When only this module is updated,
    its own xmlid of the field is no longer loaded and _process_end removes it; if the field has no
    other xmlid, Odoo also drops the column, with the codes configured on the taxes.

If it does not run: updating this module without l10n_ve_mf_base silently deletes the fiscal code
    of every tax, and the fiscal printer prints all the lines as exempt.

How to revert: not needed. Updating l10n_ve_mf_base creates the same xmlid.

Ticket: https://binaural.odoo.com/odoo/all-tickets/17191
"""


def migrate(cr, version):
    cr.execute(
        """
        INSERT INTO ir_model_data (module, name, model, res_id, noupdate)
             SELECT 'l10n_ve_mf_base', 'field_account_tax__fiscal_code',
                    'ir.model.fields', id, false
               FROM ir_model_fields
              WHERE model = 'account.tax' AND name = 'fiscal_code'
        ON CONFLICT (module, name) DO NOTHING
        """
    )
