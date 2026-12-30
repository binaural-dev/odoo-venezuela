from odoo import api, models

# Models whose alternate-currency fields are hidden from the import wizard.
ALTERNATE_CURRENCY_MODELS = ("account.move", "account.move.line")

# Prefixes of the alternate-currency fields: computed from the native amounts
# and the rate of the date (foreign_rate, foreign_price, foreign_balance,
# foreign_debit, ...) or only set by code (exchange difference links).
HIDDEN_IMPORT_FIELD_PREFIXES = ("foreign_", "l10n_ve_exchange_foreign_")

# Technical flags that only code sets, never a view.
HIDDEN_IMPORT_FIELDS = {
    "manually_set_rate",
    "last_foreign_rate",
    "not_foreign_recalculate",
}

# Alternate-currency fields the journal items form lets the user edit: the
# manual adjustments stay importable.
IMPORTABLE_ALTERNATE_FIELDS = {
    "foreign_debit_adjustment",
    "foreign_credit_adjustment",
}


class BaseImportImport(models.TransientModel):
    _inherit = "base_import.import"

    @api.model
    def _is_hidden_import_field(self, model, field_name):
        """True if ``field_name`` of ``model`` must not be offered by the
        import wizard (ticket 16898): it is computed by the localization or
        only set by code, so an imported value would contradict the native
        amounts or freeze their recomputation."""
        if model not in ALTERNATE_CURRENCY_MODELS:
            return False
        if field_name in IMPORTABLE_ALTERNATE_FIELDS:
            return False
        return field_name in HIDDEN_IMPORT_FIELDS or field_name.startswith(
            HIDDEN_IMPORT_FIELD_PREFIXES
        )

    @api.model
    def get_fields_tree(self, model, depth=None):
        """Drop the alternate-currency fields of invoices and their lines from
        the fields the wizard can map a column to. The method is recursive,
        so the lines of ``invoice_line_ids`` / ``line_ids`` are filtered too.
        A column named after a hidden field is left unmapped and not
        imported."""
        if depth is None:
            fields_tree = super().get_fields_tree(model)
        else:
            fields_tree = super().get_fields_tree(model, depth=depth)
        return [
            field
            for field in fields_tree
            if not self._is_hidden_import_field(model, field["name"])
        ]
