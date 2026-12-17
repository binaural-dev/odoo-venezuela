from odoo import fields
from odoo.tests import Form, tagged

from .test_indexed_payments import TestIndexedPayments

RATE = 939.3233


@tagged("post_install", "-at_install", "l10n_ve_accountant_usd_bill_single_save")
class TestUsdBillSingleSave(TestIndexedPayments):
    """
    Factura de proveedor armada desde el formulario: el borrador se guarda sin
    proveedor y en VEF, y luego proveedor, moneda USD y líneas con IVA llegan en
    un mismo guardado. Al crear la línea de CxP el núcleo escribe sobre la
    factura (``tax_country_id``) y abre una sincronización anidada con el
    asiento incompleto; esa no debe repartir el residuo como redondeo.
    """

    def setUp(self):
        super().setUp()
        self.today = fields.Date.context_today(self.env.user)
        self._set_rate(self.currency_usd, self.today, RATE)
        self.account_payable = self.env["account.account"].create({
            "name": "Payable",
            "code": "210000",
            "account_type": "liability_payable",
            "reconcile": True,
            "company_ids": [(6, 0, [self.company.id])],
        })
        self.account_vat = self.env["account.account"].create({
            "name": "IVA crédito fiscal",
            "code": "113000",
            "account_type": "asset_current",
            "company_ids": [(6, 0, [self.company.id])],
        })
        self.env["account.journal"].sudo().create({
            "name": "Purchases Test",
            "code": "PRTST",
            "type": "purchase",
            "company_id": self.company.id,
            "default_account_id": self.account_income.id,
        })
        self.partner.property_account_payable_id = self.account_payable
        repartition = [
            (0, 0, {"repartition_type": "base"}),
            (0, 0, {"repartition_type": "tax", "account_id": self.account_vat.id}),
        ]
        vat16 = self.env["account.tax"].create({
            "name": "IVA 16%",
            "amount": 16,
            "amount_type": "percent",
            "type_tax_use": "purchase",
            "company_id": self.company.id,
            "tax_group_id": self.test_tax_group.id,
            "invoice_repartition_line_ids": repartition,
            "refund_repartition_line_ids": repartition,
        })
        self.product.supplier_taxes_id = [(6, 0, [vat16.id])]

    def _create_bill(self, lines, save_before_lines=False):
        bill_form = Form(self.env["account.move"].with_context(default_move_type="in_invoice"))
        bill_form.save()
        bill_form.partner_id = self.partner
        bill_form.currency_id = self.currency_usd
        if save_before_lines:
            bill_form.save()
        for quantity, price_unit in lines:
            with bill_form.invoice_line_ids.new() as line:
                line.product_id = self.product
                line.quantity = quantity
                line.price_unit = price_unit
        bill = bill_form.save()
        bill.invoice_date = self.today
        bill.action_post()
        return bill

    def _assert_consistent(self, bill):
        self.assertEqual(bill.state, "posted")
        self.assertAlmostEqual(sum(bill.line_ids.mapped("balance")), 0.0, places=2)
        for line in bill.line_ids:
            self.assertGreaterEqual(
                line.balance * line.amount_currency, 0.0,
                f"{line.display_type}: saldo {line.balance} e importe en USD "
                f"{line.amount_currency} con signos opuestos.",
            )
        for line in bill.line_ids.filtered(lambda l: l.display_type == "product"):
            self.assertAlmostEqual(
                line.balance, self.company.currency_id.round(line.amount_currency * RATE),
                delta=0.01 * len(bill.line_ids),
                msg="El saldo en Bs. de la línea es su importe en USD por la tasa.",
            )

    def test_single_save_one_line(self):
        self._assert_consistent(self._create_bill([(1, 35676.35)]))

    def test_single_save_several_lines(self):
        self._assert_consistent(self._create_bill([(3, 1234.57), (10, 2233.90), (1, 9876.54)]))

    def test_saved_before_lines(self):
        self._assert_consistent(
            self._create_bill([(3, 1234.57), (10, 2233.90), (1, 9876.54)], save_before_lines=True)
        )
