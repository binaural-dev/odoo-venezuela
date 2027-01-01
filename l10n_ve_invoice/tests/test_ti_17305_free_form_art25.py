import re
from lxml import html

from odoo import Command, fields
from odoo.tests import tagged
from odoo.tools.misc import formatLang

from .common import ForeignRateTransactionCase


@tagged("post_install", "-at_install", "l10n_ve_invoice")
class TestTi17305FreeFormArt25(ForeignRateTransactionCase):
    """Ticket #17305: the Art. 25 paragraph in the Free Form invoice report
    must print the invoice total in the foreign currency alongside the BCV
    exchange rate when show_tag_on_usd_invoice is enabled."""

    def setUp(self):
        super().setUp()
        self.company = self.env.user.company_id
        self.vef = self.env.ref("base.VEF")
        self.usd = self.env.ref("base.USD")
        self.company.currency_id = self.vef
        self.company.foreign_currency_id = self.usd
        self.company.show_tag_on_usd_invoice = True

        self.account_receivable = self.env["account.account"].create(
            {
                "name": "Receivable Art25",
                "code": "119925",
                "account_type": "asset_receivable",
                "reconcile": True,
                "company_ids": [Command.set([self.company.id])],
            }
        )
        self.account_revenue = self.env["account.account"].create(
            {
                "name": "Revenue Art25",
                "code": "419925",
                "account_type": "income",
                "company_ids": [Command.set([self.company.id])],
            }
        )
        self.partner = self.env["res.partner"].create(
            {
                "name": "Partner Art25",
                "property_account_receivable_id": self.account_receivable.id,
            }
        )
        self.tax_16 = self.env["account.tax"].create(
            {
                "name": "IVA 16% Art25",
                "amount": 16.0,
                "amount_type": "percent",
                "type_tax_use": "sale",
                "company_id": self.company.id,
            }
        )
        self.product = self.env["product.product"].create(
            {
                "name": "Product Art25",
                "type": "service",
                "property_account_income_id": self.account_revenue.id,
                "taxes_id": [Command.set([self.tax_16.id])],
            }
        )
        self.journal_usd = self.env["account.journal"].create(
            {
                "name": "Sale USD Art25",
                "type": "sale",
                "code": "SU25",
                "currency_id": self.usd.id,
                "company_id": self.company.id,
                "default_account_id": self.account_revenue.id,
            }
        )
        self.journal_vef = self.env["account.journal"].create(
            {
                "name": "Sale VEF Art25",
                "type": "sale",
                "code": "SV25",
                "currency_id": self.vef.id,
                "company_id": self.company.id,
                "default_account_id": self.account_revenue.id,
            }
        )

    def _create_posted_invoice(self, journal, currency):
        inv = (
            self.env["account.move"]
            .with_context(check_move_validity=False)
            .create(
                {
                    "move_type": "out_invoice",
                    "partner_id": self.partner.id,
                    "journal_id": journal.id,
                    "currency_id": currency.id,
                    "invoice_date": fields.Date.today(),
                    "date": fields.Date.today(),
                    "invoice_line_ids": [
                        Command.create(
                            {
                                "product_id": self.product.id,
                                "quantity": 2.0,
                                "price_unit": 100.0,
                                "tax_ids": [Command.set([self.tax_16.id])],
                            }
                        )
                    ],
                }
            )
        )
        inv.with_context(move_action_post_alert=True).action_post()
        return inv

    def _render_coletilla_text(self, invoice):
        rendered, _ = self.env["ir.actions.report"]._render_qweb_html(
            "l10n_ve_invoice.template_invoice_free_form_l10n_ve_invoice",
            invoice.ids,
        )
        tree = html.fromstring(rendered)
        nodes = tree.xpath("//div[@name='coletilla']")
        self.assertEqual(len(nodes), 1, "Expected a single coletilla div in Free Form report")
        return re.sub(r"\s+", " ", nodes[0].text_content()).strip()

    def test_01_usd_invoice_prints_total_and_rate_in_art25(self):
        inv = self._create_posted_invoice(self.journal_usd, self.usd)
        self.assertAlmostEqual(inv.amount_total, 232.0, places=2)

        text = self._render_coletilla_text(inv)
        expected_total = re.sub(
            r"\s+",
            " ",
            formatLang(self.env, inv.amount_total, currency_obj=self.usd),
        ).strip()
        rate = (
            inv.foreign_rate
            if (inv.foreign_rate and inv.currency_id == inv.foreign_currency_id)
            else inv.company_currency_rate
        )
        expected_rate = formatLang(self.env, rate, digits=4)

        self.assertIn("Art. 25", text)
        self.assertIn("USD", text)
        self.assertIn(expected_total, text)
        self.assertIn(expected_rate, text)

    def test_02_vef_invoice_hides_art25(self):
        inv = self._create_posted_invoice(self.journal_vef, self.vef)
        text = self._render_coletilla_text(inv)
        self.assertEqual(text, "")

    def test_03_usd_invoice_setting_off_hides_art25(self):
        self.company.show_tag_on_usd_invoice = False
        inv = self._create_posted_invoice(self.journal_usd, self.usd)
        text = self._render_coletilla_text(inv)
        self.assertEqual(text, "")
