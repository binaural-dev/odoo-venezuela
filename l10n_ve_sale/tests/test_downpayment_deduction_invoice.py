from odoo import fields
from odoo.exceptions import ValidationError
from odoo.fields import Command
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install")
class TestDownpaymentDeductionInvoice(TransactionCase):
    """``_check_price_in_zero`` (``l10n_ve_invoice``) rechaza las líneas con
    subtotal <= 0, salvo las de descuento y las del anticipo descontado: una
    línea ``is_downpayment`` (campo de ``sale``) con subtotal negativo. Así
    llega el anticipo a la factura del PdV que liquida una orden de venta
    (``pos_sale``) y a la factura final de una orden con anticipo (``sale``)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Mismo respaldo de tasa del día que test_create_invoices_note_lines
        company = cls.env.company
        currency = company.foreign_currency_id or cls.env.ref("base.VEF")
        if not cls.env["res.currency.rate"].search_count(
            [
                ("currency_id", "=", currency.id),
                ("company_id", "=", company.id),
                ("name", "=", fields.Date.today()),
            ]
        ):
            cls.env["res.currency.rate"].create(
                {
                    "currency_id": currency.id,
                    "company_id": company.id,
                    "name": fields.Date.today(),
                    "inverse_company_rate": 50.0,
                }
            )
        cls.customer = cls.env["res.partner"].create({"name": "Cliente Anticipo l10n_ve"})
        cls.product = cls.env["product.product"].create(
            {"name": "Producto Anticipo l10n_ve", "type": "service", "taxes_id": [Command.clear()]}
        )
        cls.dp_product = cls.env["product.product"].create(
            {"name": "Anticipo l10n_ve", "type": "service", "taxes_id": [Command.clear()]}
        )

    def _invoice(self, *lines):
        """Factura de cliente con ``(producto, cantidad, precio, is_downpayment)``."""
        return self.env["account.move"].create(
            {
                "move_type": "out_invoice",
                "partner_id": self.customer.id,
                "invoice_line_ids": [
                    Command.create(
                        {
                            "product_id": product.id,
                            "quantity": quantity,
                            "price_unit": price_unit,
                            "tax_ids": [Command.clear()],
                            "is_downpayment": is_downpayment,
                        }
                    )
                    for product, quantity, price_unit, is_downpayment in lines
                ],
            }
        )

    def test_deduction_by_negative_quantity_is_accepted(self):
        """Factura final de ``sale`` y liquidación en el PdV: cantidad -1."""
        invoice = self._invoice((self.product, 1.0, 100.0, False), (self.dp_product, -1.0, 30.0, True))
        self.assertAlmostEqual(invoice.amount_untaxed, 70.0)

    def test_deduction_by_negative_price_is_accepted(self):
        """Anticipo que ``pos_sale`` agrega con precio negativo."""
        invoice = self._invoice((self.product, 1.0, 100.0, False), (self.dp_product, 1.0, -30.0, True))
        self.assertAlmostEqual(invoice.amount_untaxed, 70.0)

    def test_zero_downpayment_line_is_still_rejected(self):
        with self.assertRaisesRegex(ValidationError, "price of zero"):
            self._invoice((self.product, 1.0, 100.0, False), (self.dp_product, 1.0, 0.0, True))

    def test_negative_line_without_downpayment_is_still_rejected(self):
        with self.assertRaisesRegex(ValidationError, "price of zero"):
            self._invoice((self.product, 1.0, 100.0, False), (self.dp_product, -1.0, 30.0, False))
