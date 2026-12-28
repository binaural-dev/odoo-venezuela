from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install", "l10n_ve_igtf_suggested_sale_order")
class TestIgtfSuggestedSaleOrder(TransactionCase):
    """Suggested IGTF of documents that are not invoices.

    The tax totals of a sale order used to take the IGTF base from an empty
    invoice: the "IGTF(sugerido)" row showed 0.00 on every order and the
    company setting show_igtf_suggested_sale_order was ignored. The order is
    built with new() so the test does not depend on the sale flow (rates,
    warehouses) of the database.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if "sale.order" not in cls.env:
            cls.skipTest(cls, "sale is not installed")
        cls.company = cls.env.company
        cls.company.igtf_percentage = 3.0
        cls.currency = cls.company.currency_id
        cls.tax_model = cls.env["account.tax"]
        cls.order = cls.env["sale.order"].new({"company_id": cls.company.id})

    def _summary(self, order):
        res = {"total_amount_currency": 200.0, "total_amount": 200.0}
        return self.tax_model._igtf_add_order_summary(res, order, self.currency, self.company)

    def test_01_order_with_setting_suggests_percentage_of_total(self):
        self.company.show_igtf_suggested_sale_order = True
        res = self._summary(self.order)
        self.assertTrue(res["igtf"]["igtf_show"])
        self.assertFalse(res["igtf"]["apply_igtf"])
        self.assertAlmostEqual(res["igtf"]["igtf_amount"], 6.0)
        self.assertAlmostEqual(res["igtf"]["foreign_igtf_amount"], 6.0)
        self.assertAlmostEqual(res["amount_total_igtf"], 206.0)
        self.assertAlmostEqual(res["foreign_amount_total_igtf"], 206.0)

    def test_02_order_without_setting_hides_suggestion(self):
        self.company.show_igtf_suggested_sale_order = False
        res = self._summary(self.order)
        self.assertFalse(res["igtf"]["igtf_show"])
        self.assertEqual(res["igtf"]["igtf_amount"], 0.0)

    def test_03_other_documents_hide_suggestion(self):
        """A document without invoice or sale order lines (e.g. a purchase
        order) must not show a suggested IGTF of 0.00."""
        self.company.show_igtf_suggested_sale_order = True
        res = self.tax_model._get_tax_totals_summary([], self.currency, self.company)
        self.assertFalse(res["igtf"]["igtf_show"])
        self.assertFalse(res["igtf"]["apply_igtf"])
