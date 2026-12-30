from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from .test_accounting_reports import TestAccountingReports

REPORT_XMLID = "l10n_ve_invoice.action_report_fiscal_book"


@tagged("post_install", "-at_install", "l10n_ve_invoice", "fiscal_books_pdf")
class TestFiscalBooksPdf(TransactionCase):
    # Fixtures are borrowed from TestAccountingReports without inheriting from
    # it: subclassing a TestCase would re-run all of its test_* methods here.
    setUp = TestAccountingReports.setUp
    _create_move_vals = TestAccountingReports._create_move_vals
    _create_move = TestAccountingReports._create_move
    _create_wizard = TestAccountingReports._create_wizard

    def _create_posted_move(self, move_type, journal, tax_ids, correlative="00001",
                            invoice_date_display=None, **kwargs):
        move = self._create_move(
            move_type, journal, tax_ids, correlative, invoice_date_display, **kwargs
        )
        move._post(soft=False)
        if not move.correlative or move.correlative == "/":
            move.correlative = correlative
        return move

    def _create_posted_refund(self, origin, correlative="00002"):
        move_type = "out_refund" if origin.move_type == "out_invoice" else "in_refund"
        return self._create_posted_move(
            move_type,
            origin.journal_id,
            origin.invoice_line_ids.tax_ids.ids,
            correlative=correlative,
            reversed_entry_id=origin.id,
        )

    def test_generate_pdf_report_action_sale_and_purchase(self):
        self._create_posted_move("out_invoice", self.journal_sale, [self.tax_sale_16.id], "S0001")
        self._create_posted_move("in_invoice", self.journal_purchase, [self.tax_purchase_16.id], "P0001")

        sale_wizard = self._create_wizard("sale")
        sale_action = sale_wizard.generate_pdf_report()
        self.assertEqual(sale_action["type"], "ir.actions.report")
        self.assertEqual(sale_action["report_type"], "qweb-pdf")
        self.assertEqual(sale_action["report_name"], "l10n_ve_invoice.report_fiscal_book_template")

        purchase_wizard = self._create_wizard("purchase")
        purchase_action = purchase_wizard.generate_pdf_report()
        self.assertEqual(purchase_action["type"], "ir.actions.report")
        self.assertEqual(purchase_action["report_type"], "qweb-pdf")
        self.assertEqual(purchase_action["report_name"], "l10n_ve_invoice.report_fiscal_book_template")

    def test_generate_pdf_report_empty_raises(self):
        empty_from = fields.Date.today() - timedelta(days=365)
        empty_to = fields.Date.today() - timedelta(days=360)

        sale_wizard = self._create_wizard("sale", date_from=empty_from, date_to=empty_to)
        with self.assertRaises(UserError):
            sale_wizard.generate_pdf_report()

        purchase_wizard = self._create_wizard("purchase", date_from=empty_from, date_to=empty_to)
        with self.assertRaises(UserError):
            purchase_wizard.generate_pdf_report()

    def test_sale_book_pdf_data_and_html_render(self):
        self.company.street = "Av. Principal Caracas"
        self.company.vat = "J-99999999-0"
        inv = self._create_posted_move("out_invoice", self.journal_sale, [self.tax_sale_16.id], "S0010")
        self._create_posted_move("out_invoice", self.journal_sale, [self.tax_sale_exempt.id], "S0011")

        wizard = self._create_wizard("sale")
        data = wizard._prepare_fiscal_book_pdf_data()
        expected_lines = wizard.parse_sale_book_data()
        expected_groups = wizard._get_sale_book_field_groups()

        self.assertEqual(data["title"], "Libro de Ventas")
        self.assertIn("J-99999999-0", data["company_header"])
        self.assertEqual(data["company_street"], "Av. Principal Caracas")
        self.assertEqual(len(data["rows"]), len(expected_lines))
        self.assertEqual(len(data["groups"]), len([g for g in expected_groups if g.get("fields")]))
        self.assertTrue(data["has_totals"])
        for col_idx, field in enumerate(data["flat_fields"]):
            if field.get("format") == "number" or field.get("field") == "igtf":
                expected_sum = sum(
                    float(line.get(field["field"]) or 0.0)
                    for line in expected_lines
                    if isinstance(line.get(field["field"]), (int, float))
                    and not isinstance(line.get(field["field"]), bool)
                )
                self.assertAlmostEqual(data["numeric_totals"][col_idx], expected_sum, places=2)

        report = self.env.ref(REPORT_XMLID)
        html, _ = report._render_qweb_html(report.report_name, wizard.ids)
        html_text = html.decode("utf-8")
        self.assertIn("Libro de Ventas", html_text)
        self.assertIn("J-99999999-0", html_text)
        self.assertIn("Av. Principal Caracas", html_text)
        self.assertIn(inv.name, html_text)
        self.assertIn("TOTAL", html_text)
        self.assertIn("Resumen", html_text)
        self.assertIn("Total Ventas y Débitos Fiscales del Periodo", html_text)

    def test_purchase_book_pdf_data_resume_and_html_render(self):
        inv = self._create_posted_move("in_invoice", self.journal_purchase, [self.tax_purchase_16.id], "P0010")
        self._create_posted_refund(inv, correlative="P0011")

        wizard = self._create_wizard("purchase")
        data = wizard._prepare_fiscal_book_pdf_data()
        self.assertEqual(data["title"], "Libro de Compras")
        self.assertEqual(len(data["rows"]), 2)
        total_idx = next(i for i, r in enumerate(data["resume_rows"]) if r["is_total"])
        total_row = data["resume_rows"][total_idx]
        preceding_rows = [r for r in data["resume_rows"][:total_idx] if not r["is_total"]]
        for col_idx in range(6):
            expected_sum = sum(r["raw_values"][col_idx] for r in preceding_rows)
            self.assertAlmostEqual(total_row["raw_values"][col_idx], expected_sum, places=2)

        report = self.env.ref(REPORT_XMLID)
        html, _ = report._render_qweb_html(report.report_name, wizard.ids)
        html_text = html.decode("utf-8")
        self.assertIn("Libro de Compras", html_text)
        self.assertIn(inv.name, html_text)
        self.assertIn("Crédito Fiscal", html_text)
        self.assertIn("Total Neto", html_text)

    def test_sale_book_pdf_respects_hidden_aliquot_settings(self):
        self._create_posted_move("out_invoice", self.journal_sale, [self.tax_sale_16.id], "S0020")
        self.company.not_show_reduced_aliquot_sale = True
        self.company.not_show_extend_aliquot_sale = True

        wizard = self._create_wizard("sale")
        data = wizard._prepare_fiscal_book_pdf_data()
        headers = [g["header"] for g in data["groups"]]
        self.assertNotIn("ALÍCUOTA REDUCIDA (8%)", headers)
        self.assertNotIn("ALÍCUOTA ADICIONAL (31%)", headers)

    def test_fiscal_book_pdf_render_returns_content(self):
        self._create_posted_move("out_invoice", self.journal_sale, [self.tax_sale_16.id], "S0030")
        self._create_posted_move("in_invoice", self.journal_purchase, [self.tax_purchase_16.id], "P0030")

        report = self.env.ref(REPORT_XMLID)
        for kind, title in (("sale", b"Libro de Ventas"), ("purchase", b"Libro de Compras")):
            wizard = self._create_wizard(kind)
            content, rtype = report._render_qweb_pdf(report.report_name, wizard.ids)
            self.assertTrue(content)
            # Odoo test mode stubs wkhtmltopdf and returns the HTML instead.
            if rtype == "pdf":
                self.assertTrue(content.startswith(b"%PDF-"))
            else:
                self.assertEqual(rtype, "html")
                self.assertIn(title, content)

    def test_generate_pdf_report_checks_company_access(self):
        self._create_posted_move("out_invoice", self.journal_sale, [self.tax_sale_16.id], "S0040")
        wizard = self._create_wizard("sale")
        other = self.env["res.company"].create({"name": "Other company"})
        # Creating a company links it to the current user; unlink it again.
        self.env.user.sudo().write({"company_ids": [(3, other.id)]})
        with patch.object(type(wizard), "_get_scope_companies", return_value=other):
            with self.assertRaises(UserError):
                wizard.generate_pdf_report()
