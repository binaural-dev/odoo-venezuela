from datetime import timedelta
import re

from lxml import html

from odoo import Command, fields
from odoo.tests import tagged

from .common import ForeignRateTransactionCase


@tagged("post_install", "-at_install", "l10n_ve_invoice")
class TestTi17381FreeFormDates(ForeignRateTransactionCase):
    """Ticket #17381 (#17419) / task #65755: Free Form report dates.

    - Invoice: ``Fecha de emisión`` prints ``invoice_date_display`` (the
      invoice's fiscal date), never the accounting ``date``.
    - Credit/Debit Notes: ``Fecha de la factura`` prints the affected
      invoice's ``invoice_date_display``, and ``Fecha de emisión`` prints the
      note's own ``invoice_date_display`` (not its accounting ``date``).
    - Debit Note without ``debit_origin_id.invoice_date_display`` renders
      without raising ``AttributeError``.
    """

    def setUp(self):
        super().setUp()
        self.company = self.env.ref("base.main_company")
        self.vef = self.env.ref("base.VEF")
        self.company.currency_id = self.vef

        self.account_receivable = self.env["account.account"].create(
            {
                "name": "Receivable TI17381",
                "code": "119981",
                "account_type": "asset_receivable",
                "reconcile": True,
                "company_ids": [Command.set([self.company.id])],
            }
        )
        self.account_revenue = self.env["account.account"].create(
            {
                "name": "Revenue TI17381",
                "code": "419981",
                "account_type": "income",
                "company_ids": [Command.set([self.company.id])],
            }
        )
        self.partner = self.env["res.partner"].create(
            {
                "name": "Partner TI17381",
                "property_account_receivable_id": self.account_receivable.id,
            }
        )
        self.tax_16 = self.env["account.tax"].create(
            {
                "name": "IVA 16% TI17381",
                "amount": 16.0,
                "amount_type": "percent",
                "type_tax_use": "sale",
                "company_id": self.company.id,
            }
        )
        self.product = self.env["product.product"].create(
            {
                "name": "Product TI17381",
                "type": "service",
                "property_account_income_id": self.account_revenue.id,
                "taxes_id": [Command.set([self.tax_16.id])],
            }
        )
        self.journal_sale = self.env["account.journal"].create(
            {
                "name": "Sale TI17381",
                "type": "sale",
                "code": "SV81",
                "currency_id": self.vef.id,
                "company_id": self.company.id,
                "default_account_id": self.account_revenue.id,
            }
        )
        self.journal_debit = self.env["account.journal"].create(
            {
                "name": "Debit TI17381",
                "type": "sale",
                "code": "ND81",
                "is_debit": True,
                "currency_id": self.vef.id,
                "company_id": self.company.id,
                "default_account_id": self.account_revenue.id,
            }
        )

        today = fields.Date.context_today(self.env["account.move"])
        self.origin_invoice_date = today - timedelta(days=4)
        self.origin_accounting_date = today - timedelta(days=9)
        self.note_invoice_date = today - timedelta(days=2)
        self.note_accounting_date = today

    def _create_posted_invoice(self, journal=None, invoice_date_display=None, date=None):
        inv_date = invoice_date_display or self.origin_invoice_date
        move = self.env["account.move"].create(
            {
                "move_type": "out_invoice",
                "partner_id": self.partner.id,
                "journal_id": (journal or self.journal_sale).id,
                "currency_id": self.vef.id,
                "invoice_date": inv_date,
                "invoice_date_display": inv_date,
                "date": date or self.origin_accounting_date,
                "invoice_line_ids": [
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "quantity": 1.0,
                            "price_unit": 100.0,
                            "tax_ids": [Command.set([self.tax_16.id])],
                        }
                    )
                ],
            }
        )
        move.with_context(move_action_post_alert=True).action_post()
        return move

    def _render_header_right_text(self, move):
        rendered, _ = self.env["ir.actions.report"]._render_qweb_html(
            "l10n_ve_invoice.template_invoice_free_form_l10n_ve_invoice",
            move.ids,
        )
        tree = html.fromstring(rendered)
        nodes = tree.xpath("//div[@name='header_right']")
        self.assertEqual(len(nodes), 1, "Expected a single header_right div in Free Form report")
        return re.sub(r"\s+", " ", nodes[0].text_content()).strip()

    def _extract_date(self, text, label):
        match = re.search(rf"{re.escape(label)}\s*(\d{{2}}/\d{{2}}/\d{{4}})", text)
        return match.group(1) if match else False

    def test_01_invoice_emission_date_uses_invoice_date_display(self):
        inv = self._create_posted_invoice(
            invoice_date_display=self.origin_invoice_date,
            date=self.origin_accounting_date,
        )
        self.assertNotEqual(inv.invoice_date_display, inv.date)

        header = self._render_header_right_text(inv)
        self.assertEqual(
            self._extract_date(header, "Fecha de emisión:"),
            self.origin_invoice_date.strftime("%d/%m/%Y"),
        )
        self.assertNotEqual(
            self._extract_date(header, "Fecha de emisión:"),
            self.origin_accounting_date.strftime("%d/%m/%Y"),
        )

    def test_02_credit_note_prints_origin_invoice_date_and_note_emission_date(self):
        inv = self._create_posted_invoice(
            invoice_date_display=self.origin_invoice_date,
            date=self.origin_accounting_date,
        )
        wizard = (
            self.env["account.move.reversal"]
            .with_context(active_model="account.move", active_ids=inv.ids, active_id=inv.id)
            .create({"journal_id": inv.journal_id.id, "date": self.note_invoice_date})
        )
        credit_note = self.env["account.move"].browse(wizard.refund_moves()["res_id"])
        credit_note.date = self.note_accounting_date
        credit_note.with_context(move_action_post_alert=True).action_post()

        self.assertEqual(credit_note.reversed_entry_id, inv)
        self.assertEqual(credit_note.invoice_date_display, self.note_invoice_date)
        self.assertEqual(credit_note.date, self.note_accounting_date)

        header = self._render_header_right_text(credit_note)
        self.assertEqual(
            self._extract_date(header, "Fecha de la factura:"),
            self.origin_invoice_date.strftime("%d/%m/%Y"),
        )
        self.assertEqual(
            self._extract_date(header, "Fecha de emisión:"),
            self.note_invoice_date.strftime("%d/%m/%Y"),
        )

    def test_03_debit_note_prints_origin_invoice_date_and_note_emission_date(self):
        inv = self._create_posted_invoice(
            invoice_date_display=self.origin_invoice_date,
            date=self.origin_accounting_date,
        )
        wizard = (
            self.env["account.debit.note"]
            .with_context(active_model="account.move", active_ids=inv.ids, active_id=inv.id)
            .create({"copy_lines": True, "date": self.note_invoice_date})
        )
        debit_note = self.env["account.move"].browse(wizard.create_debit()["res_id"])
        debit_note.date = self.note_accounting_date
        debit_note.with_context(move_action_post_alert=True).action_post()

        self.assertEqual(debit_note.debit_origin_id, inv)
        self.assertEqual(debit_note.invoice_date_display, self.note_invoice_date)
        self.assertEqual(debit_note.date, self.note_accounting_date)

        header = self._render_header_right_text(debit_note)
        self.assertEqual(
            self._extract_date(header, "Fecha de la factura:"),
            self.origin_invoice_date.strftime("%d/%m/%Y"),
        )
        self.assertEqual(
            self._extract_date(header, "Fecha de emisión:"),
            self.note_invoice_date.strftime("%d/%m/%Y"),
        )

    def test_04_standalone_debit_note_without_origin_renders_cleanly(self):
        debit_note = self._create_posted_invoice(
            journal=self.journal_debit,
            invoice_date_display=self.note_invoice_date,
            date=self.note_accounting_date,
        )
        self.assertTrue(debit_note._is_debit_note())
        self.assertFalse(debit_note.debit_origin_id)

        header = self._render_header_right_text(debit_note)
        self.assertFalse(self._extract_date(header, "Fecha de la factura:"))
        self.assertEqual(
            self._extract_date(header, "Fecha de emisión:"),
            self.note_invoice_date.strftime("%d/%m/%Y"),
        )
