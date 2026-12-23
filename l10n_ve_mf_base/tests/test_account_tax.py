from lxml import etree

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestAccountTaxFiscalCode(TransactionCase):
    def test_fiscal_code_once_in_tax_form(self):
        """El código fiscal sale una sola vez en el formulario del impuesto,
        sin importar qué módulos de máquina fiscal estén instalados."""
        arch = self.env["account.tax"].get_view(
            self.env.ref("account.view_tax_form").id, "form"
        )["arch"]
        nodes = etree.fromstring(arch).xpath("//field[@name='fiscal_code']")
        self.assertEqual(len(nodes), 1)

    def test_fiscal_code_belongs_to_mf_base(self):
        """El campo es de este módulo: ningún otro lo vuelve a definir."""
        self.assertEqual(
            set(self.env["account.tax"]._fields["fiscal_code"]._modules),
            {"l10n_ve_mf_base"},
        )
