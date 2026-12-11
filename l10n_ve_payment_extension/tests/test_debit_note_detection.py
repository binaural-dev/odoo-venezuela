import random
import unicodedata

from lxml import html as lxml_html

from odoo import fields
from odoo.tests import Form, tagged
from odoo.tools.safe_eval import safe_eval

from .retention_flow_helpers import RetentionFlowHelpers
from .test_withholding_common_VEF import RetentionTestCommon

VOUCHER_REF = "l10n_ve_payment_extension.retention_voucher_template"
PDF_REF = "account.report_invoice_with_payments"
FREE_FORM_REF = "l10n_ve_invoice.template_invoice_free_form_l10n_ve_invoice"

COL_DATE, COL_INVOICE, COL_DEBIT, COL_CREDIT, COL_TYPE, COL_AFFECTED, COL_BASE = 0, 1, 3, 4, 5, 6, 9
COL_ISLR_TD, COL_ISLR_NUMBER = 0, 1


def _nfc(text):
    return unicodedata.normalize("NFC", " ".join(text.split()))


@tagged("post_install", "-at_install", "debit_note_detection")
class TestDebitNoteDetection(RetentionFlowHelpers, RetentionTestCommon):
    """A debit note is told by the document (``debit_origin_id``), not by the
    journal (ticket #16372 of 19, with the rule of 20 from C-175).

    The native debit note (``account.debit.note``) is created in the journal of
    its invoice, which is not marked «Es débito», and a sales journal marked
    «Es débito» (the exchange difference needs one) holds ordinary invoices.
    The retention vouchers, the IVA retention TXT, the books, the standard PDF
    and the free form decide «debit note» with ``account.move._is_debit_note``.
    """

    def setUp(self):
        super().setUp()
        self.accounting_date = fields.Date.today()
        self.doc_date = fields.Date.subtract(self.accounting_date, days=3)
        self._set_rates(380.0, 400.0)
        self.company.account_fiscal_country_id = self.company.country_id
        self.IvaWizard = self.env["wizard.retention.iva"]

    def _voucher_rows(self, retention):
        content, _ = self.env["ir.actions.report"]._render_qweb_html(VOUCHER_REF, retention.ids)
        rows = []
        for tr in lxml_html.fromstring(content).xpath("//tr"):
            tds = [" ".join(td.text_content().split()) for td in tr.xpath("./td")]
            if len(tds) >= 8:
                rows.append(tds)
        return rows

    def _row_for(self, rows, document):
        for tds in rows:
            if document.name in (tds[COL_INVOICE], tds[COL_DEBIT], tds[COL_CREDIT]):
                return tds
        self.fail("The voucher has no row for %s: %s" % (document.name, rows))

    def _assert_voucher_row(self, rows, document, kind):
        tds = self._row_for(rows, document)
        name = document.name
        if kind == "invoice":
            expected = (name, "--", "--", "01-REG", "--")
        elif kind == "debit":
            self.assertTrue(document.debit_origin_id, name)
            expected = ("--", name, "--", "02-REG", document.debit_origin_id.name)
        else:
            self.assertTrue(document.reversed_entry_id, "The credit note %s comes from an invoice." % name)
            expected = ("--", "--", name, "03-REG", document.reversed_entry_id.name)
        got = (tds[COL_INVOICE], tds[COL_DEBIT], tds[COL_CREDIT], tds[COL_TYPE], tds[COL_AFFECTED])
        self.assertEqual(got, expected, "Voucher row of %s (%s)" % (name, kind))
        base = tds[COL_BASE]
        self.assertTrue(any(c in "123456789" for c in base), "Zero taxable base in %s: %s" % (name, base))
        self.assertEqual(base.startswith("-"), kind == "credit", "Sign of the base of %s (%s): %s" % (name, kind, base))

    def _credit(self, doc_type, auto_iva=False):
        """Posted partial credit note created with the reversal wizard from a
        posted invoice, as the user creates it (with ``reversed_entry_id``).
        A full one would leave the invoice paid and out of the IVA retention."""
        origin = self._document(doc_type.replace("_refund", "_invoice"), "iva")
        wizard = Form(self.env["account.move.reversal"].with_context(
            active_model="account.move", active_ids=origin.ids,
        ))
        wizard.reason = "Devolucion"
        wizard.journal_id = origin.journal_id
        action = wizard.save().refund_moves()
        credit = self.env["account.move"].browse(action["res_id"])
        with Form(credit) as form_credit:
            if doc_type.startswith("in_"):
                form_credit.correlative = str(random.randint(10000000000000, 99999999999999))
            with form_credit.invoice_line_ids.edit(0) as line:
                line.price_unit = self.AMOUNT / 2
        credit.write({
            "date": self.doc_date, "invoice_date": self.doc_date, "invoice_date_display": self.doc_date,
            **({"generate_iva_retention": True} if auto_iva else {}),
        })
        credit.with_context(move_action_post_alert=True).action_post()
        self.assertEqual(credit.move_type, doc_type)
        self.assertEqual(credit.reversed_entry_id, origin)
        return credit

    def _retention_form_multi(self, documents, side="supplier"):
        """IVA retention created with ``Form`` from its menu action, with
        exactly these documents as lines."""
        action = self.env.ref(f"l10n_ve_payment_extension.action_retention_iva_{side}").read()[0]
        ctx = safe_eval(action.get("context", "{}"))
        view = "l10n_ve_payment_extension.view_retention_iva_form_l10n_ve_payment_extension"
        with Form(self.env[action["res_model"]].with_context(ctx), view=view) as form:
            form.partner_id = documents[0].partner_id
            form.date_accounting = self.accounting_date
            present = self.env["account.move"]
            for idx in reversed(range(len(form.retention_line_ids))):
                with form.retention_line_ids.edit(idx) as line:
                    keep = line.move_id in documents
                    if keep:
                        present |= line.move_id
                if not keep:
                    form.retention_line_ids.remove(idx)
            for document in documents - present:
                with form.retention_line_ids.new() as line:
                    line.move_id = document
        return form.save()

    def _mixed_supplier_documents(self, credit_from_origin=True):
        """Invoices and notes interleaved in creation order: invoice, debit
        note (with its origin), invoice, debit note (with its origin) and
        credit note.

        ``credit_from_origin``: the credit note comes from the reversal wizard
        (with its affected invoice). It is then reconciled with its origin and
        has no balance, and a retention cannot be posted on it, so the posting
        tests use a credit note without origin and with an open balance."""
        inv_a = self._document("in_invoice", "iva")
        nd_b = self._document("in_debit", "iva")
        inv_c = self._document("in_invoice", "iva")
        nd_d = self._document("in_debit", "iva")
        nc_e = self._credit("in_refund") if credit_from_origin else self._document("in_refund", "iva")
        kinds = [
            (inv_a, "invoice"),
            (nd_b.debit_origin_id, "invoice"),
            (nd_b, "debit"),
            (inv_c, "invoice"),
            (nd_d.debit_origin_id, "invoice"),
            (nd_d, "debit"),
            (nc_e, "credit"),
        ]
        if credit_from_origin:
            kinds.insert(-1, (nc_e.reversed_entry_id, "invoice"))
        return kinds

    def test_01_is_debit_note_by_document(self):
        invoice = self._document("in_invoice", "iva")
        debit = self._document("in_debit", "iva")
        credit = self._credit("in_refund")
        self.assertFalse(debit.journal_id.is_debit, "The note is born in the ordinary purchase journal.")
        self.assertEqual(debit.company_id, debit.debit_origin_id.company_id)
        self.assertFalse(invoice._is_debit_note())
        self.assertTrue(debit._is_debit_note())
        self.assertFalse(credit._is_debit_note())
        self.assertFalse(debit.debit_origin_id._is_debit_note())

    def test_02_debit_journal_does_not_make_a_debit_note(self):
        """An invoice without origin in a journal marked «Es débito» is an
        invoice, as in the books since C-175."""
        self.purchase_journal.is_debit = True
        invoice = self._form_document("in_invoice", "iva", 1000.0)
        self.assertFalse(invoice.debit_origin_id)
        self.assertFalse(invoice._is_debit_note())
        debit = self._document("in_debit", "iva")
        self.assertTrue(debit.journal_id.is_debit)
        self.assertTrue(debit._is_debit_note())

    def test_03_credit_note_is_never_debit_note(self):
        credit = self._credit("in_refund")
        credit.journal_id.is_debit = True
        self.assertFalse(credit._is_debit_note())

    def test_04_books_wizard_uses_the_document_rule(self):
        debit = self._document("in_debit", "iva")
        wizard = self.env["wizard.accounting.reports"]
        self.assertTrue(wizard._is_debit_note(debit))
        self.assertFalse(wizard._is_debit_note(debit.debit_origin_id))

    def test_10_supplier_voucher_form_mixed_lines(self):
        kinds = self._mixed_supplier_documents()
        retention = self._retention_form_multi(self.env["account.move"].union(*[d for d, _ in kinds]))
        self.assertEqual(len(retention.retention_line_ids.mapped("move_id")), len(kinds))
        rows = self._voucher_rows(retention)
        for document, kind in kinds:
            self._assert_voucher_row(rows, document, kind)

    def test_11_supplier_payment_sign_unchanged(self):
        """A supplier debit note adds debt like the invoice: its payment goes
        the same way. Only the credit note is inverted."""
        kinds = self._mixed_supplier_documents(credit_from_origin=False)
        retention = self._retention_form_multi(self.env["account.move"].union(*[d for d, _ in kinds]))
        retention.action_post()
        for document, kind in kinds:
            line = retention.retention_line_ids.filtered(lambda l: l.move_id == document)
            self.assertTrue(line.payment_id, document.name)
            expected = "inbound" if kind == "credit" else "outbound"
            self.assertEqual(line.payment_id.payment_type, expected, "%s (%s)" % (document.name, kind))

    def test_12_supplier_voucher_form_single_debit_note(self):
        debit = self._document("in_debit", "iva")
        retention = self._retention_from_form("iva", debit)
        self._assert_voucher_row(self._voucher_rows(retention), debit, "debit")

    def test_13_customer_voucher_form_debit_note(self):
        debit = self._document("out_debit", "iva")
        self.assertFalse(debit.journal_id.is_debit)
        retention = self._retention_from_form("iva", debit)
        self._assert_voucher_row(self._voucher_rows(retention), debit, "debit")

    def test_14_customer_voucher_form_invoice_and_credit_unchanged(self):
        invoice = self._document("out_invoice", "iva")
        credit = self._credit("out_refund")
        self._assert_voucher_row(self._voucher_rows(self._retention_from_form("iva", invoice)), invoice, "invoice")
        self._assert_voucher_row(self._voucher_rows(self._retention_from_form("iva", credit)), credit, "credit")

    def _auto_retention(self, document):
        retention = document.retention_iva_line_ids.mapped("retention_id")
        self.assertTrue(retention, "Posting %s creates its retention." % document.name)
        return retention

    def test_20_supplier_voucher_auto_invoice_debit_credit(self):
        for doc_type, kind in (("in_invoice", "invoice"), ("in_debit", "debit"), ("in_refund", "credit")):
            if kind == "credit":
                document = self._credit(doc_type, auto_iva=True)
            else:
                document = self._document(doc_type, "iva", auto_iva=True)
            retention = self._auto_retention(document)
            self._assert_voucher_row(self._voucher_rows(retention), document, kind)

    def test_21_supplier_auto_debit_note_header_and_lines_like_invoice(self):
        invoice = self._document("in_invoice", "iva", auto_iva=True)
        debit = self._document("in_debit", "iva", auto_iva=True)
        ret_invoice = self._auto_retention(invoice)
        ret_debit = self._auto_retention(debit)
        self.assertEqual(ret_debit.type, ret_invoice.type)
        self.assertEqual(ret_debit.state, ret_invoice.state)
        self.assertEqual(
            ret_debit.retention_line_ids.mapped("retention_amount"),
            ret_invoice.retention_line_ids.mapped("retention_amount"),
        )
        self.assertEqual(
            ret_debit.payment_ids.mapped("payment_type"), ret_invoice.payment_ids.mapped("payment_type"),
        )

    def test_30_voucher_invoice_in_debit_journal(self):
        """An invoice without origin in a journal marked «Es débito» goes to
        the invoice column with 01-REG."""
        self.purchase_journal.is_debit = True
        invoice = self._document("in_invoice", "iva")
        self.assertFalse(invoice.debit_origin_id)
        retention = self._retention_from_form("iva", invoice)
        self._assert_voucher_row(self._voucher_rows(retention), invoice, "invoice")

    def test_31_credit_note_in_debit_journal(self):
        self.purchase_journal.is_debit = True
        credit = self._credit("in_refund")
        self.assertTrue(credit.journal_id.is_debit)
        retention = self._retention_from_form("iva", credit)
        tds = self._row_for(self._voucher_rows(retention), credit)
        self.assertEqual((tds[COL_INVOICE], tds[COL_DEBIT], tds[COL_CREDIT], tds[COL_TYPE]),
                         ("--", "--", credit.name, "03-REG"))
        row = {r["Número de documento"]: r for r in self.IvaWizard._retention_iva(retention)}[credit.name]
        self.assertEqual(row["Tipo de documento"], "03")
        line = next(l for l in self._purchase_book() if credit.name == l["credit_note_number"])
        self.assertEqual((line["move_type"], line["transaction_type"], line["debit_note_number"] or "--"),
                         ("NC", "03-REG", "--"))

    def test_40_txt_document_type_and_affected(self):
        kinds = self._mixed_supplier_documents()
        retention = self._retention_form_multi(self.env["account.move"].union(*[d for d, _ in kinds]))
        data = {row["Número de documento"]: row for row in self.IvaWizard._retention_iva(retention)}
        for document, kind in kinds:
            row = data[document.name]
            if kind == "invoice":
                expected = ("01", "0")
            elif kind == "debit":
                expected = ("02", document.debit_origin_id.name)
            else:
                expected = ("03", document.reversed_entry_id.name)
            self.assertEqual(
                (row["Tipo de documento"], row["Número del documento afectado"]), expected,
                "%s (%s)" % (document.name, kind),
            )

    def test_41_txt_invoice_in_debit_journal(self):
        self.purchase_journal.is_debit = True
        invoice = self._document("in_invoice", "iva")
        retention = self._retention_from_form("iva", invoice)
        row = {r["Número de documento"]: r for r in self.IvaWizard._retention_iva(retention)}[invoice.name]
        self.assertEqual((row["Tipo de documento"], row["Número del documento afectado"]), ("01", "0"))

    def _purchase_book(self):
        wizard = self.env["wizard.accounting.reports"].create({
            "report": "purchase",
            "company_id": self.company.id,
            "date_from": fields.Date.subtract(self.accounting_date, days=30),
            "date_to": self.accounting_date,
        })
        return wizard.parse_purchase_book_data()

    def test_50_purchase_book_debit_note_columns(self):
        kinds = self._mixed_supplier_documents()
        lines = self._purchase_book()
        for document, kind in kinds:
            line = next(
                (l for l in lines if document.name in (
                    l["invoice_number"], l["debit_note_number"], l["credit_note_number"])),
                None,
            )
            self.assertTrue(line, "The purchase book has no %s" % document.name)
            name = document.name
            if kind == "invoice":
                expected = ("FAC", "01-REG", name, "--", "--", "--")
            elif kind == "debit":
                expected = ("ND", "02-REG", "--", name, "--", document.debit_origin_id.name)
            else:
                expected = ("NC", "03-REG", "--", "--", name, document.reversed_entry_id.name)
            got = tuple(
                (line[key] or "--") if line[key] != "" else "--"
                for key in (
                    "move_type", "transaction_type", "invoice_number",
                    "debit_note_number", "credit_note_number", "number_invoice_affected",
                )
            )
            self.assertEqual(got, expected, "%s (%s)" % (name, kind))

    def _sale_book(self):
        wizard = self.env["wizard.accounting.reports"].create({
            "report": "sale",
            "company_id": self.company.id,
            "date_from": fields.Date.subtract(self.accounting_date, days=30),
            "date_to": self.accounting_date,
        })
        return wizard.parse_sale_book_data()

    def _sale_line(self, lines, document):
        line = next((l for l in lines if document.name in (
            l["invoice_number"], l["debit_note_number"], l["credit_note_number"])), None)
        self.assertTrue(line, "The sales book has no %s" % document.name)
        return line

    def test_51_sale_book_native_debit_note(self):
        invoice = self._document("out_invoice", "iva")
        debit = self._document("out_debit", "iva")
        credit = self._credit("out_refund")
        lines = self._sale_book()
        line = self._sale_line(lines, invoice)
        self.assertEqual((line["move_type"], line["transaction_type"], line["number_invoice_affected"]),
                         ("FAC", "01-REG", "--"))
        line = self._sale_line(lines, debit)
        self.assertEqual((line["move_type"], line["transaction_type"], line["debit_note_number"],
                          line["invoice_number"], line["number_invoice_affected"]),
                         ("ND", "02-REG", debit.name, "--", debit.debit_origin_id.name))
        line = self._sale_line(lines, credit)
        self.assertEqual((line["move_type"], line["transaction_type"], line["number_invoice_affected"]),
                         ("NC", "03-REG", credit.reversed_entry_id.name))

    def test_52_sale_book_invoice_in_debit_journal(self):
        self.sale_journal.is_debit = True
        invoice = self._document("out_invoice", "iva")
        self.assertFalse(invoice.debit_origin_id)
        line = self._sale_line(self._sale_book(), invoice)
        self.assertEqual((line["move_type"], line["transaction_type"], line["invoice_number"]),
                         ("FAC", "01-REG", invoice.name))

    def _pdf_title(self, document, lang=None):
        content, _ = self.env["ir.actions.report"].with_context(
            lang=lang or self.env.lang
        )._render_qweb_html(PDF_REF, document.ids)
        return " ".join(lxml_html.fromstring(content).xpath("string(//h2)").split())

    def test_60_standard_pdf_title(self):
        invoice = self._document("in_invoice", "iva")
        debit = self._document("in_debit", "iva")
        credit = self._credit("in_refund")
        self.assertTrue(self._pdf_title(invoice).startswith("Vendor Bill"))
        self.assertTrue(self._pdf_title(debit).startswith("Vendor Debit Note"))
        self.assertTrue(self._pdf_title(credit).startswith("Vendor Credit Note"))

    def test_61_free_form_title(self):
        invoice = self._document("out_invoice", "iva")
        debit = self._document("out_debit", "iva")
        credit = self._credit("out_refund")
        for document, title in ((invoice, "FACTURA"), (debit, "NOTA DE DÉBITO"), (credit, "NOTA DE CRÉDITO")):
            tree = self._free_form(document)
            self.assertEqual(self._free_form_titles(tree), [_nfc(title)], document.name)
            if document == debit:
                self.assertIn(_nfc("Factura afectada: %s" % debit.debit_origin_id.name), _nfc(tree.text_content()))

    def test_62_standard_pdf_title_es_ve(self):
        """In es_VE the ordinary vendor bill keeps the translated title of
        ``account`` and the debit note gets the one of this module."""
        self.env["res.lang"]._activate_lang("es_VE")
        self.env["ir.module.module"].search(
            [("name", "in", ("account", "l10n_ve_invoice"))]
        )._update_translations(["es_VE"], overwrite=True)
        invoice = self._document("in_invoice", "iva")
        debit = self._document("in_debit", "iva")
        invoice.partner_id.lang = "es_VE"
        self.assertEqual(self._pdf_title(invoice, "es_VE").split(" ")[:3], ["Factura", "de", "proveedor"])
        self.assertTrue(self._pdf_title(debit, "es_VE").startswith("Nota de débito de proveedor"))

    def _free_form(self, document):
        content, _ = self.env["ir.actions.report"]._render_qweb_html(FREE_FORM_REF, document.ids)
        return lxml_html.fromstring(content)

    def _free_form_titles(self, tree):
        return [_nfc(span.text_content()) for span in tree.xpath("//div[hasclass('text-center')]/span")]

    def test_63_free_form_in_debit_journal(self):
        """The free form of an ordinary customer invoice in a sales journal
        marked «Es débito» renders as an invoice; a debit note issued from it
        in the same journal renders with its affected invoice."""
        self.sale_journal.is_debit = True
        invoice = self._document("out_invoice", "iva")
        self.assertFalse(invoice.debit_origin_id)
        tree = self._free_form(invoice)
        self.assertEqual(self._free_form_titles(tree), ["FACTURA"])
        self.assertIn(_nfc("Nro de factura:%s" % invoice.name), _nfc(tree.text_content()))
        debit = self._document("out_debit", "iva")
        self.assertTrue(debit.journal_id.is_debit)
        tree = self._free_form(debit)
        self.assertEqual(self._free_form_titles(tree), [_nfc("NOTA DE DÉBITO")])
        self.assertIn(_nfc("Factura afectada: %s" % debit.debit_origin_id.name), _nfc(tree.text_content()))

    def test_70_debit_note_date_is_its_own(self):
        """The voucher and the TXT print the date of the debit note, not the
        one of its origin; the rate stays the one of the origin."""
        debit = self._document("in_debit", "iva", debit_date=self.accounting_date)
        origin = debit.debit_origin_id
        self.assertNotEqual(debit.invoice_date_display, origin.invoice_date_display)
        retention = self._retention_from_form("iva", debit)
        tds = self._row_for(self._voucher_rows(retention), debit)
        self.assertEqual(debit.invoice_date, origin.invoice_date)
        self.assertEqual(tds[COL_DATE], self.accounting_date.strftime("%d/%m/%Y"))
        self.assertNotEqual(tds[COL_DATE], origin.invoice_date_display.strftime("%d/%m/%Y"))
        row = {r["Número de documento"]: r for r in self.IvaWizard._retention_iva(retention)}[debit.name]
        self.assertEqual(row["Fecha de factura"], self.accounting_date.strftime("%Y-%m-%d"))

    def _islr_rows(self, retention):
        content, _ = self.env["ir.actions.report"]._render_qweb_html(VOUCHER_REF, retention.ids)
        rows = []
        for tr in lxml_html.fromstring(content).xpath("//tbody/tr"):
            tds = [" ".join(td.text_content().split()) for td in tr.xpath("./td")]
            if len(tds) >= 8:
                rows.append(tds)
        return rows

    def test_80_islr_voucher_document_type(self):
        """The ISLR voucher labels FA / ND / NC by the document: the supplier
        debit note in the ordinary purchase journal is ND."""
        (self.concept_one.line_payment_concept_ids.filtered(
            lambda l: l.type_person_id == self.islr_concept_line.type_person_id
        ) - self.islr_concept_line).unlink()
        invoice = self._document("in_invoice", "islr")
        debit = self._document("in_debit", "islr")
        self.assertFalse(debit.journal_id.is_debit)
        for document, td in ((invoice, "FA"), (debit, "ND")):
            retention = self._retention_from_form("islr", document)
            row = next((r for r in self._islr_rows(retention) if r[COL_ISLR_NUMBER] == document.name), None)
            self.assertTrue(row, "The ISLR voucher has no row for %s" % document.name)
            self.assertEqual(row[COL_ISLR_TD], td, document.name)
