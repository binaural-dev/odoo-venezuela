from lxml import etree

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "l10n_ve_stock_account")
class TestGuideNumberView(TransactionCase):
    """The dispatch guide number is shown in the right column, below the
    order number, and only when the invoice has one."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        view = cls.env.ref("account.view_move_form")
        arch = cls.env["account.move"].get_view(view.id, "form")["arch"]
        cls.arch = etree.fromstring(arch)

    def test_guide_number_below_order_number(self):
        right_group = self.arch.xpath("//group[@id='header_right_group']")[0]
        names = [child.get("name") for child in right_group]
        self.assertIn("guide_number", names, "The guide number must be in the right column")
        self.assertEqual(
            names.index("guide_number"),
            names.index("invoice_origin") + 1,
            "The guide number must sit right below the order number",
        )

    def test_guide_number_not_in_left_column(self):
        left_group = self.arch.xpath("//group[@id='header_left_group']")[0]
        self.assertFalse(left_group.xpath(".//field[@name='guide_number']"))
        self.assertEqual(len(self.arch.xpath("//field[@name='guide_number']")), 1)

    def test_guide_number_hidden_when_empty(self):
        node = self.arch.xpath("//group[@id='header_right_group']/field[@name='guide_number']")[0]
        self.assertEqual(node.get("invisible"), "not guide_number")
