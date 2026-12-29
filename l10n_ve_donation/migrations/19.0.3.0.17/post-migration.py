from odoo import SUPERUSER_ID, api

# Label of the reference of the withdrawal document in the donation receipt.
# The term of a QWeb view is the whole inline element.
SOURCE_TERM = '<span class="fw-bold">Inventory withdrawal document:</span>'
TRANSLATION = '<span class="fw-bold">Documento de retiro de inventario:</span>'
ENGLISH_TEXT = "Inventory withdrawal document"


def migrate(cr, version):
    """Translate the label of the withdrawal document in the donation receipt.

    The Spanish value of the view of the receipt kept the English text: the
    first versions of the module shipped the label with a translation entry
    that did not match its term, and later the text of the term changed (a
    space inside the element was removed). The Spanish value then holds the old
    term, which no longer is the source term, and neither loading the corrected
    `.po` nor the previous version of this migration (it looked for the exact
    source term in the Spanish value) replaced it. The translation of the
    current term is written here, for the Spanish languages in use, whenever
    the Spanish value still shows the English text.
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    view = env.ref("l10n_ve_donation.donation_receipt_body", raise_if_not_found=False)
    if not view:
        return
    langs = env["res.lang"].search([("active", "=", True), ("code", "=like", "es%")]).mapped("code")
    for lang in langs:
        current = view.with_context(lang=lang).arch_db
        if ENGLISH_TEXT in current and TRANSLATION not in current:
            view.update_field_translations("arch_db", {lang: {SOURCE_TERM: TRANSLATION}})
