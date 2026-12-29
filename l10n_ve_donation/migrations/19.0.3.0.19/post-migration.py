from odoo import SUPERUSER_ID, api

# Label of the reference of the withdrawal document in the donation receipt.
# The term of a QWeb view is the whole inline element.
SOURCE_TERM = '<span class="fw-bold">Inventory withdrawal document:</span>'
TRANSLATION = '<span class="fw-bold">Documento de retiro de inventario:</span>'


def migrate(cr, version):
    """Translate the label of the withdrawal document in the donation receipt.

    A first version of the module shipped this label with a translation entry
    that did not match its term, so the database kept the English text as the
    Spanish value. Loading the corrected `.po` does not replace a value that
    already exists (only an update with the overwrite option would), so the
    label stayed in English after the update. The translation is written here,
    for the Spanish languages in use; a value somebody changed by hand to
    something else than the English source is left alone.
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    view = env.ref("l10n_ve_donation.donation_receipt_body", raise_if_not_found=False)
    if not view:
        return
    langs = env["res.lang"].search([("active", "=", True), ("code", "=like", "es%")]).mapped("code")
    for lang in langs:
        current = view.with_context(lang=lang).arch_db
        if SOURCE_TERM in current:
            view.update_field_translations("arch_db", {lang: {SOURCE_TERM: TRANSLATION}})
