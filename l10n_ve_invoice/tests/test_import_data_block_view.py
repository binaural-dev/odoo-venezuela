from lxml import etree

from odoo.tests import TransactionCase, tagged

IMPORT_FIELDS = (
    "declaration_unique_of_customs",
    "import_file_number_purchase_international",
)


@tagged("post_install", "-at_install", "l10n_ve_invoice")
class TestImportDataBlockView(TransactionCase):
    """The customs fields of an international purchase are grouped in an
    'Import data' block in the left column of the vendor bill form."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        view = cls.env.ref("account.view_move_form")
        arch = cls.env["account.move"].get_view(view.id, "form")["arch"]
        cls.arch = etree.fromstring(arch)
        cls.left_group = cls.arch.xpath("//group[@id='header_left_group']")[0]
        cls.right_group = cls.arch.xpath("//group[@id='header_right_group']")[0]

    def _children_names(self, node):
        return [child.get("name") for child in node]

    def test_block_is_in_left_column_before_tax_base(self):
        separator = self.left_group.xpath("./separator[@name='import_data_separator']")
        self.assertEqual(len(separator), 1, "The import data block must be in the left column")

        names = self._children_names(self.left_group)
        separator_idx = names.index("import_data_separator")
        tax_base_idx = names.index("tax_base_for_international_purchase")
        # Other modules may add their own import fields to the block, after these ones
        self.assertEqual(
            names[separator_idx + 1 : separator_idx + 1 + len(IMPORT_FIELDS)],
            list(IMPORT_FIELDS),
            "The customs fields must open the block, right after its title",
        )
        self.assertGreater(
            tax_base_idx,
            separator_idx + len(IMPORT_FIELDS),
            "The block must end before the tax base",
        )

    def test_customs_fields_left_the_right_column(self):
        for field_name in IMPORT_FIELDS:
            with self.subTest(field=field_name):
                self.assertFalse(
                    self.right_group.xpath(f".//field[@name='{field_name}']"),
                    f"{field_name} must no longer be in the right column",
                )
                self.assertEqual(
                    len(self.arch.xpath(f"//field[@name='{field_name}']")),
                    1,
                    f"{field_name} must appear only once in the form",
                )

    def test_block_only_on_international_purchases(self):
        separator = self.left_group.xpath("./separator[@name='import_data_separator']")[0]
        self.assertEqual(separator.get("invisible"), "not is_purchase_international")
        for field_name in IMPORT_FIELDS:
            with self.subTest(field=field_name):
                node = self.left_group.xpath(f"./field[@name='{field_name}']")[0]
                self.assertEqual(node.get("invisible"), "not is_purchase_international")
                self.assertEqual(node.get("required"), "is_purchase_international")
                self.assertEqual(node.get("readonly"), "state == 'posted'")
