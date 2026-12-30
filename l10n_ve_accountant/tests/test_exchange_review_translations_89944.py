"""TA-89944: los textos de la revisión del diferencial (asistentes «Pagar» y «Agregar») salen
en español."""
from lxml import etree

from odoo.tests import TransactionCase, tagged
from odoo.tools.translate import code_translations


@tagged("post_install", "-at_install", "exchange_review_89944")
class TestExchangeReviewTranslations89944(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["res.lang"]._activate_lang("es_VE")
        cls.env["ir.module.module"]._load_module_terms(["l10n_ve_accountant"], ["es_VE"], overwrite=True)

    def test_review_wizard_fields_in_spanish(self):
        fields = self.env["l10n_ve.exchange.review.wizard"].with_context(lang="es_VE").fields_get(
            ["native", "journal_id"], ["string"])
        self.assertEqual(fields["native"]["string"], "Diferencial cambiario (moneda de la compañía)")
        self.assertEqual(fields["journal_id"]["string"], "Diario")
        fields = self.env["account.payment.register"].with_context(lang="es_VE").fields_get(
            ["l10n_ve_exchange_native"], ["string"])
        self.assertEqual(fields["l10n_ve_exchange_native"]["string"], "Diferencial cambiario (moneda de la compañía)")

    def test_review_wizard_cancel_button_in_spanish(self):
        arch = self.env["l10n_ve.exchange.review.wizard"].with_context(lang="es_VE").get_view(
            self.env.ref("l10n_ve_accountant.view_l10n_ve_exchange_review_wizard_form").id)["arch"]
        strings = [b.get("string") for b in etree.fromstring(arch).iter("button") if b.get("special") == "cancel"]
        self.assertEqual(strings, ["Cancelar"])

    def test_review_titles_in_spanish(self):
        translations = code_translations.get_python_translations("l10n_ve_accountant", "es_VE")
        self.assertEqual(translations.get("Pay"), "Pagar")
        self.assertEqual(translations.get("Review before applying"), "Revisar antes de aplicar")
        self.assertTrue(translations.get(
            "The debit/credit note only carries the native amount; the alternate amount is "
            "recorded apart in a journal entry of %(journal)s dated %(date)s."
        ), "El aviso del alterno aparte debe estar traducido.")
