"""Keep account.tax.fiscal_code on databases that were already in 20.0.

Odoo does not run migrations/19.0.3.4.0 when the installed version is already 20.0, so this
script does the same there: if it does not exist, it creates the xmlid
l10n_ve_mf_base.field_account_tax__fiscal_code pointing to the field already in the database.
Without it, updating this module without l10n_ve_mf_base drops the column with the fiscal code of
every tax, and the fiscal printer prints all the lines as exempt. A database that comes from 19.0
already has the xmlid and nothing changes.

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
