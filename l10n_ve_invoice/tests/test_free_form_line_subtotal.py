from odoo import Command, fields
from odoo.tests import tagged

from .common import ForeignRateTransactionCase


@tagged("post_install", "-at_install", "l10n_ve_invoice")
class TestFreeFormLineSubtotal(ForeignRateTransactionCase):
    """TI 17304: la Forma Libre debe mostrar la columna de subtotal por línea
    según el ajuste de la compañía (account_price_include), ya que Odoo 19
    eliminó los grupos group_show_line_subtotals_tax_excluded/included."""

    REPORT = "l10n_ve_invoice.template_invoice_free_form_l10n_ve_invoice"

    def setUp(self):
        super().setUp()
        self.company = self.env.company
        self.partner = self.env["res.partner"].create({"name": "Cliente 17304"})
        self.tax = self.env["account.tax"].create({
            "name": "IVA 16% 17304",
            "amount": 16.0,
            "amount_type": "percent",
            "type_tax_use": "sale",
        })
        self.product = self.env["product.product"].create({
            "name": "Producto 17304", "type": "service",
        })

    def _render_free_form(self):
        invoice = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [Command.create({
                "product_id": self.product.id,
                "quantity": 3,
                "price_unit": 100.0,
                "tax_ids": [Command.set(self.tax.ids)],
            })],
        })
        invoice.with_context(move_action_post_alert=True).action_post()
        html, _ = self.env["ir.actions.report"]._render_qweb_html(
            self.REPORT, invoice.ids
        )
        return html.decode()

    def test_column_tax_excluded(self):
        self.company.account_price_include = "tax_excluded"
        html = self._render_free_form()
        self.assertIn('name="th_subtotal"', html)
        self.assertIn("Subtotal", html.split('name="th_subtotal"')[1][:200])
        self.assertIn("o_price_total", html)

    def test_column_tax_included(self):
        self.company.account_price_include = "tax_included"
        html = self._render_free_form()
        self.assertIn("Total", html.split('name="th_subtotal"')[1][:200])
        self.assertIn("o_price_total", html)
