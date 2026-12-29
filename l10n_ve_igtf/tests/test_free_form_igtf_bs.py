from odoo import Command
from odoo.tests import Form, tagged

from odoo.addons.l10n_ve_accountant.tests.test_indexed_payments import TestIndexedPayments

RATE = 40.0


@tagged("post_install", "-at_install", "l10n_ve_igtf_free_form_bs")
class TestFreeFormIgtfBs(TestIndexedPayments):
    """Validate IGTF line visibility on Forma Libre for customer invoices and
    debit notes (ticket 17300).

    When a document is paid (fully or partially) in bolivares through a journal
    without IGTF, ``bi_igtf`` is 0 and ``tax_totals['igtf']['apply_igtf']`` is
    False. Forma Libre must NOT print any ``IGTF 3.0%`` amount row, while the
    fixed legal disclaimer in the footer must remain visible. When the document
    is paid in foreign currency through an IGTF journal, the applied ``IGTF
    3.0%`` line must still be printed.
    """

    def setUp(self):
        super().setUp()
        self.company.igtf_percentage = 3.0
        self.company.taxpayer_type = "special"
        self.invoice_date = self.payment_date
        self._set_rate(self.currency_usd, self.payment_date, RATE)

        account_model = self.env["account.account"]
        igtf_customer = account_model.create({
            "name": "IGTF Customer 17300",
            "code": "236173",
            "account_type": "liability_current",
            "company_ids": [Command.set([self.company.id])],
        })
        igtf_supplier = account_model.create({
            "name": "IGTF Supplier 17300",
            "code": "510173",
            "account_type": "expense",
            "company_ids": [Command.set([self.company.id])],
        })
        advance_customer = account_model.create({
            "name": "Advance Customer 17300",
            "code": "236174",
            "account_type": "liability_current",
            "is_advance_account": True,
            "company_ids": [Command.set([self.company.id])],
        })
        self.company.write({
            "customer_account_igtf_id": igtf_customer.id,
            "supplier_account_igtf_id": igtf_supplier.id,
            "advance_customer_account_id": advance_customer.id,
        })
        self.partner.write({
            "default_advance_customer_account_id": advance_customer.id,
            "taxpayer_type": "special",
        })

        manual_in = self.env.ref("account.account_payment_method_manual_in")
        manual_out = self.env.ref("account.account_payment_method_manual_out")
        self.journal_bs = self.env["account.journal"].sudo().create({
            "name": "Bank BS No IGTF 17300",
            "type": "bank",
            "code": "BBS17",
            "currency_id": self.currency_vef.id,
            "is_igtf": False,
            "company_id": self.company.id,
            "default_account_id": self.account_bank.id,
            "inbound_payment_method_line_ids": [Command.create({
                "name": "In",
                "payment_method_id": manual_in.id,
                "payment_account_id": self.account_bank.id,
            })],
            "outbound_payment_method_line_ids": [Command.create({
                "name": "Out",
                "payment_method_id": manual_out.id,
                "payment_account_id": self.account_bank.id,
            })],
        })
        self.journal_usd_igtf = self.env["account.journal"].sudo().create({
            "name": "Bank USD IGTF 17300",
            "type": "bank",
            "code": "BUS17",
            "currency_id": self.currency_usd.id,
            "is_igtf": True,
            "company_id": self.company.id,
            "default_account_id": self.account_bank.id,
            "inbound_payment_method_line_ids": [Command.create({
                "name": "In",
                "payment_method_id": manual_in.id,
                "payment_account_id": self.account_bank.id,
            })],
            "outbound_payment_method_line_ids": [Command.create({
                "name": "Out",
                "payment_method_id": manual_out.id,
                "payment_account_id": self.account_bank.id,
            })],
        })

    def _create_posted_invoice(self, amount, currency=None, debit_origin=None):
        currency = currency or self.currency_vef
        ctx = {"default_move_type": "out_invoice"}
        with Form(self.env["account.move"].with_context(**ctx)) as form:
            form.partner_id = self.partner
            form.journal_id = self.sale_journal
            form.invoice_date_display = self.invoice_date
            form.invoice_date = self.invoice_date
            form.currency_id = currency
        move = form.save()
        if debit_origin:
            move.debit_origin_id = debit_origin
        with Form(move) as line_form:
            with line_form.invoice_line_ids.new() as line:
                line.product_id = self.product
                line.quantity = 1
                line.price_unit = amount
        move = line_form.save()
        move.with_context(move_action_post_alert=True).action_post()
        return move

    def _pay_move(self, move, journal, currency, amount=None):
        with Form.from_action(self.env, move.action_register_payment()) as pay:
            pay.journal_id = journal
            pay.save()
            pay.currency_id = currency
            pay.save()
            pay.payment_date = self.payment_date
            pay.save()
            if amount is not None:
                pay.amount = amount
                pay.save()
        pay.record._create_payments()
        move.invalidate_recordset()

    def _render_free_form(self, move):
        move.invalidate_recordset()
        html, _kind = self.env["ir.actions.report"]._render_qweb_html(
            "l10n_ve_invoice.template_invoice_free_form_l10n_ve_invoice",
            move.ids,
        )
        return " ".join(html.decode().split())

    def test_invoice_paid_in_bs_hides_igtf_line_and_keeps_disclaimer(self):
        """A VEF customer invoice fully paid in Bs on a non-IGTF journal must
        not print any IGTF 3.0% amount row in Forma Libre, while keeping the
        fixed legal disclaimer."""
        invoice = self._create_posted_invoice(1000.0)
        self._pay_move(invoice, self.journal_bs, self.currency_vef)

        self.assertIn(invoice.payment_state, ("paid", "in_payment"))
        self.assertEqual(invoice.bi_igtf, 0.0)
        self.assertFalse(invoice.tax_totals["igtf"]["apply_igtf"])

        html = self._render_free_form(invoice)
        self.assertNotIn("IGTF 3.0%", html)
        self.assertIn("LIGTF GO 6687", html)

    def test_debit_note_paid_in_bs_hides_igtf_line_and_keeps_disclaimer(self):
        """A VEF customer debit note fully paid in Bs on a non-IGTF journal
        must not print any IGTF 3.0% amount row in Forma Libre, while keeping
        the fixed legal disclaimer."""
        origin = self._create_posted_invoice(1000.0)
        debit_note = self._create_posted_invoice(500.0, debit_origin=origin)
        self._pay_move(debit_note, self.journal_bs, self.currency_vef)

        self.assertTrue(debit_note.debit_origin_id)
        self.assertIn(debit_note.payment_state, ("paid", "in_payment"))
        self.assertEqual(debit_note.bi_igtf, 0.0)
        self.assertFalse(debit_note.tax_totals["igtf"]["apply_igtf"])

        html = self._render_free_form(debit_note)
        self.assertNotIn("IGTF 3.0%", html)
        self.assertIn("LIGTF GO 6687", html)

    def test_invoice_partially_paid_in_bs_hides_igtf_line(self):
        """A VEF customer invoice partially paid in Bs on a non-IGTF journal
        must not print any IGTF 3.0% amount row in Forma Libre."""
        invoice = self._create_posted_invoice(1000.0)
        self._pay_move(invoice, self.journal_bs, self.currency_vef, amount=400.0)

        self.assertEqual(invoice.payment_state, "partial")
        self.assertEqual(invoice.bi_igtf, 0.0)
        self.assertFalse(invoice.tax_totals["igtf"]["apply_igtf"])

        html = self._render_free_form(invoice)
        self.assertNotIn("IGTF 3.0%", html)
        self.assertIn("LIGTF GO 6687", html)

    def test_invoice_paid_in_usd_with_igtf_prints_igtf_line(self):
        """Control case: a customer invoice paid in USD through an IGTF journal
        must keep printing the applied IGTF 3.0% row in Forma Libre."""
        invoice = self._create_posted_invoice(100.0, currency=self.currency_usd)
        self._pay_move(invoice, self.journal_usd_igtf, self.currency_usd)

        self.assertIn(invoice.payment_state, ("paid", "in_payment"))
        self.assertGreater(invoice.bi_igtf, 0.0)
        self.assertTrue(invoice.tax_totals["igtf"]["apply_igtf"])

        html = self._render_free_form(invoice)
        self.assertIn("IGTF 3.0%", html)
        self.assertNotIn("IGTF 3.0%(sugerido)", html)
        self.assertIn("LIGTF GO 6687", html)

    def test_unpaid_invoice_respects_suggested_igtf_setting(self):
        """Control case: an unpaid VEF invoice only prints the suggested IGTF
        row when show_igtf_suggested_account_move is enabled."""
        invoice = self._create_posted_invoice(1000.0)
        self.assertEqual(invoice.payment_state, "not_paid")

        self.company.show_igtf_suggested_account_move = False
        html_hidden = self._render_free_form(invoice)
        self.assertNotIn("IGTF 3.0%", html_hidden)
        self.assertIn("LIGTF GO 6687", html_hidden)

        self.company.show_igtf_suggested_account_move = True
        html_shown = self._render_free_form(invoice)
        self.assertIn("IGTF 3.0%(sugerido)", html_shown)
        self.assertIn("LIGTF GO 6687", html_shown)
