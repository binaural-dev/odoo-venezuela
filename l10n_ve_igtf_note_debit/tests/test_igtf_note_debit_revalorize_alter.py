"""Ticket 88205 bajo el modo 'debit_note': la opción elegida en el wizard «Ajuste de Conversión de moneda
alterna» también manda en el cruce del anticipo (este módulo reescribe `_create_advance_payment_move`)."""
from odoo.tests import tagged

from odoo.addons.l10n_ve_igtf.tests import test_revalorize_alter_advance_wizard as _wiz

# Referenciada por módulo para que el cargador no la ejecute también desde este archivo.
_Base = _wiz.TestRevalorizeAlterAdvanceWizard


@tagged("igtf_note_debit", "-at_install", "post_install")
class TestIgtfNoteDebitRevalorizeAlter(_Base):

    # Solo se heredan las fixtures y los ayudantes, no las pruebas del módulo base.
    for _n in dir(_Base):
        if _n.startswith("test_"):
            locals()[_n] = None
    del _n

    def setUp(self):
        super().setUp()
        product = self.env["product.product"].create({
            "name": "Percepción de IGTF (88205)", "type": "service",
            "taxes_id": [(6, 0, self.product.taxes_id.ids)],
            "supplier_taxes_id": [(6, 0, self.product.supplier_taxes_id.ids)],
        })
        self.company.write({"igtf_note_debit_mode": "debit_note", "igtf_note_debit_product_id": product.id})

    def test_01_wizard_choice_revalorized_over_historic_payment(self):
        """Anticipo marcado histórico, el usuario elige Ajuste de Conversión en el wizard: manda el wizard."""
        self.assertEqual(self.company.igtf_note_debit_mode, "debit_note")
        payment = self._advance("mixed", revalorize=False)
        invoice = self._invoice_bs()
        cross = self._apply(invoice, payment, choice="revalorized")
        self._assert_cross_entry(cross, 10.82, "2026-11-26")
        self.assertAlmostEqual(invoice.amount_residual, 10.82, 2)

    def test_02_wizard_choice_historic_over_revalorized_payment(self):
        payment = self._advance("mixed", revalorize=True)
        invoice = self._invoice_bs()
        cross = self._apply(invoice, payment, choice="historic")
        self._assert_cross_entry(cross, 11.25, "2026-10-31")
        self.assertAlmostEqual(invoice.amount_residual, 10.39, 2)
