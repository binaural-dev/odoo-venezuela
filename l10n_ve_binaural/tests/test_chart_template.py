from odoo.tests import TransactionCase, tagged

TEMPLATE = "ve_binaural"


@tagged("post_install", "-at_install", "l10n_ve_binaural")
class TestVeBinauralChartTemplate(TransactionCase):
    """El plan "Venezuela - Binaural" se carga completo en una compañía nueva.

    Antes de 19.0.1.0.1 los CSV se llamaban ``*-ve.csv`` y Odoo los busca por
    el código de la plantilla (``*-ve_binaural.csv``): no se cargaba ninguna
    cuenta y fallaba con "External ID not found ... account_activa_account_1122001".
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ves = cls.env.ref("base.VES")
        ves.active = True
        cls.company = cls.env["res.company"].create({
            "name": "VE Binaural Test",
            "country_id": cls.env.ref("base.ve").id,
            "currency_id": ves.id,
        })
        cls.env.user.company_ids |= cls.company
        cls.env["account.chart.template"].try_loading(TEMPLATE, cls.company, install_demo=False)

    def test_template_csv_files_are_found(self):
        chart = self.env["account.chart.template"]
        for model in ("account.account", "account.tax", "account.tax.group"):
            self.assertTrue(chart._parse_csv(TEMPLATE, model), model)

    def test_chart_is_loaded(self):
        self.assertEqual(self.company.chart_template, TEMPLATE)
        chart = self.env["account.chart.template"].with_company(self.company)
        for xmlid in chart._parse_csv(TEMPLATE, "account.account"):
            self.assertTrue(chart.ref(xmlid, raise_if_not_found=False), xmlid)
        partner = self.env["res.partner"].with_company(self.company).create({"name": "Cliente"})
        self.assertEqual(partner.property_account_receivable_id.code, "1122001")
        self.assertEqual(partner.property_account_payable_id.code, "2122001")

    def test_company_defaults(self):
        # El código de la cuenta depende de la compañía (code_store): se lee en la suya.
        company = self.company.with_company(self.company)
        self.assertEqual(company.income_account_id.code, "5111001")
        self.assertEqual(company.expense_account_id.code, "7151001")
        self.assertEqual(company.account_default_pos_receivable_account_id.code, "1122003")
        self.assertEqual(company.income_currency_exchange_account_id.code, "9212003")
        self.assertEqual(company.expense_currency_exchange_account_id.code, "9113006")

    def test_sale_vat_16(self):
        tax = self.company.account_sale_tax_id
        self.assertEqual((tax.type_tax_use, tax.amount), ("sale", 16.0))
        self.assertEqual(self.company.account_purchase_tax_id.amount, 16.0)
        self.assertTrue(all(line.account_id for line in tax.invoice_repartition_line_ids if line.repartition_type == "tax"))

    def test_journals(self):
        types = set(self.env["account.journal"].search([("company_id", "=", self.company.id)]).mapped("type"))
        self.assertTrue({"sale", "purchase", "bank", "cash"} <= types, types)
        cash = self.env["account.journal"].search([("company_id", "=", self.company.id), ("type", "=", "cash")])
        self.assertTrue(cash.default_account_id.with_company(self.company).code.startswith("1111"))
