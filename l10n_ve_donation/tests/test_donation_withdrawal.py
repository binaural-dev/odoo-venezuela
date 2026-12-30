from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from .common import TestDonationCommon


@tagged("post_install", "-at_install", "l10n_ve_donation")
class TestDonationWithdrawal(TestDonationCommon):
    """Inventory withdrawal by donation (task 88341): VAT document of a donation
    delivery, created with «Create Invoice»."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        company = cls.company
        company_ids = [Command.set([company.id])]
        cls.account_vat_output = cls.env["account.account"].create({
            "name": "Output VAT Test", "code": "DON210001",
            "account_type": "liability_current", "company_ids": company_ids,
        })
        cls.account_vat_expense = cls.env["account.account"].create({
            "name": "Withdrawal VAT Expense Test", "code": "DON610002",
            "account_type": "expense", "company_ids": company_ids,
        })
        cls.sale_tax.invoice_repartition_line_ids.filtered(
            lambda l: l.repartition_type == "tax"
        ).account_id = cls.account_vat_output
        cls.exempt_tax_group = cls.env["account.tax.group"].create({
            "name": "Test Exempt Group", "company_id": company.id, "country_id": cls.country_ve.id,
        })
        cls.exempt_tax = cls.env["account.tax"].create({
            "name": "Test Exempt", "amount": 0, "type_tax_use": "sale",
            "company_id": company.id, "tax_group_id": cls.exempt_tax_group.id,
            "country_id": cls.country_ve.id,
        })
        company.customer_journal_id = cls.journal_sale
        company.donation_withdrawal_vat_account_id = cls.account_vat_expense
        cls.product_storable.write({"standard_price": 5000.0, "list_price": 20000.0,
                                    "taxes_id": [Command.set(cls.sale_tax.ids)]})
        cls.product_exempt = cls.env["product.product"].create({
            "name": "Exempt Product", "type": "consu", "is_storable": True,
            "list_price": 300.0, "standard_price": 100.0,
            "categ_id": cls.product_categ.id, "taxes_id": [Command.set(cls.exempt_tax.ids)],
        })

    def _delivery(self, product=None, qty=2.0):
        return self._create_donation_picking(
            quantity=qty, partner=self.partner, reason="Test", product=product, validate=True)

    def _balance(self, account, moves):
        lines = moves.line_ids.filtered(lambda l: l.account_id == account and l.parent_state == "posted")
        return sum(lines.mapped("balance"))

    def test_taxed_withdrawal(self):
        picking = self._delivery()
        self.assertEqual(picking.move_ids.donation_market_value, 20000.0)
        invoice = picking.create_invoice()
        self.assertEqual(invoice.state, "posted")
        self.assertEqual(invoice.partner_id, self.company.partner_id)
        self.assertTrue(invoice.is_donation_withdrawal)
        self.assertEqual(invoice.amount_untaxed, 40000.0)
        self.assertEqual(invoice.amount_tax, 6400.0)
        self.assertEqual(picking.donation_withdrawal_move_id, invoice)
        entries = self.env["account.move"].search([("ref", "like", invoice.name), ("move_type", "=", "entry")])
        both = invoice | entries
        self.assertEqual(self._balance(self.account_vat_expense, both), 6400.0)
        self.assertEqual(self._balance(self.account_vat_output, both), -6400.0)
        self.assertEqual(self._balance(self.account_income, both), 0.0)
        self.assertEqual(self._balance(self.account_receivable, both), 0.0)
        self.assertFalse(invoice.line_ids.filtered(lambda l: l.display_type == "payment_term").amount_residual)
        # The valuation entry of the delivery stays at cost.
        self.assertEqual(abs(sum(picking.move_ids.mapped("value"))), 10000.0)

    def test_withdrawal_has_no_cost_of_goods_sold(self):
        """The goods left the inventory with the delivery: the withdrawal
        invoice must not credit the inventory again (no COGS lines)."""
        picking = self._delivery()
        all_moves = self.env["account.move"].search([("company_id", "=", self.company.id)])
        stock_before = self._balance(self.account_stock, all_moves)
        expense_before = self._balance(self.account_expense, all_moves)
        self.assertEqual(stock_before, -10000.0)
        invoice = picking.create_invoice()
        self.assertFalse(invoice.line_ids.filtered(lambda l: l.display_type == "cogs"))
        all_moves = self.env["account.move"].search([("company_id", "=", self.company.id)])
        self.assertEqual(self._balance(self.account_stock, all_moves), stock_before)
        self.assertEqual(self._balance(self.account_expense, all_moves), expense_before)

    def test_regular_invoice_keeps_its_cost_of_goods_sold(self):
        """Regression: only the withdrawal is excluded, a customer invoice of
        the same product keeps its COGS lines."""
        invoice = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.journal_sale.id,
            "currency_id": self.company.currency_id.id,
            "invoice_line_ids": [Command.create({
                "product_id": self.product_storable.id, "quantity": 1.0, "price_unit": 20000.0,
            })],
        })
        invoice.with_context(move_action_post_alert=True).action_post()
        self.assertEqual(invoice.state, "posted")
        self.assertTrue(invoice.line_ids.filtered(lambda l: l.display_type == "cogs"))

    def _sales_book_row(self, invoice):
        self.company.exent_aliquot_sale = self.exempt_tax
        self.company.general_aliquot_sale = self.sale_tax
        wizard = self.env["wizard.accounting.reports"].create({
            "report": "sale",
            "company_id": self.company.id,
            "date_from": fields.Date.subtract(invoice.date, days=1),
            "date_to": fields.Date.add(invoice.date, days=1),
        })
        rows = [row for row in wizard.parse_sale_book_data() if row["_id"] == invoice.id]
        self.assertEqual(len(rows), 1)
        return wizard, rows[0]

    def test_taxed_withdrawal_in_sales_book(self):
        invoice = self._delivery().create_invoice()
        _wizard, row = self._sales_book_row(invoice)
        self.assertEqual(row["correlative"], invoice.correlative)
        self.assertEqual(row["tax_base_general_aliquot"], 40000.0)
        self.assertEqual(row["amount_general_aliquot"], 6400.0)
        self.assertEqual(row["total_sales_not_iva"], 0.0)

    def test_exempt_withdrawal_in_sales_book(self):
        """An exempt withdrawal goes to the Sales Book with its base at the
        market value, as a non-taxed internal sale (not in zero)."""
        invoice = self._delivery(self.product_exempt, 3.0).create_invoice()
        wizard, row = self._sales_book_row(invoice)
        self.assertTrue(row["correlative"] and row["correlative"] != "--")
        self.assertEqual(row["total_sales"], 900.0)
        self.assertEqual(row["total_sales_not_iva"], 900.0)
        self.assertEqual(row["tax_base_general_aliquot"], 0.0)
        resume = wizard._resume_sale_book_fields(invoice)[0]
        self.assertEqual(resume["name"], "Ventas Internas no Gravadas")
        self.assertEqual(resume["values"][0], 900.0)

    def test_market_value_typed_by_the_user_is_kept(self):
        """The value is proposed, not computed: saving the delivery again does
        not take it back to the sales price (it blocked the delivery whose
        sales price is lower than the cost)."""
        picking = self._create_donation_picking(quantity=1.0, partner=self.partner, reason="x")
        move = picking.move_ids
        move.donation_market_value = 12345.0
        picking.write({"donation_reason": "other", "partner_id": self.partner.id})
        move.write({"product_uom_qty": 2.0})
        self.env.flush_all()
        move.invalidate_recordset()
        self.assertEqual(move.donation_market_value, 12345.0)

    def test_button_create_invoice_visible_until_the_document_exists(self):
        picking = self._delivery()
        self.assertTrue(picking.show_create_invoice)
        picking.action_create_invoice()
        picking.invalidate_recordset(["show_create_invoice", "invoice_count"])
        self.assertFalse(picking.show_create_invoice)

    def test_no_automatic_credit_note(self):
        invoice = self._delivery().create_invoice()
        self.assertFalse(self.env["account.move"].search([("reversed_entry_id", "=", invoice.id)]))

    def test_exempt_withdrawal_nets_to_zero(self):
        invoice = self._delivery(self.product_exempt, 3.0).create_invoice()
        self.assertEqual(invoice.amount_tax, 0.0)
        self.assertEqual(invoice.amount_untaxed, 900.0)
        entries = self.env["account.move"].search([("ref", "like", invoice.name), ("move_type", "=", "entry")])
        both = invoice | entries
        self.assertEqual(self._balance(self.account_vat_expense, both), 0.0)
        self.assertEqual(self._balance(self.account_income, both), 0.0)
        self.assertEqual(self._balance(self.account_receivable, both), 0.0)

    def test_without_button_nothing_changes(self):
        picking = self._delivery()
        self.assertFalse(picking.donation_withdrawal_move_id)
        self.assertFalse(self.env["account.move"].search([("is_donation_withdrawal", "=", True)]))

    def test_market_value_lower_than_cost_blocks_validation(self):
        picking = self._create_donation_picking(quantity=1.0, partner=self.partner, reason="x")
        picking.move_ids.donation_market_value = 1000.0
        self._create_stock(self.product_storable, 1.0, picking.location_id)
        picking.action_confirm()
        picking.action_assign()
        picking.move_ids.write({"quantity": 1.0, "picked": True})
        with self.assertRaisesRegex(UserError, "is lower than its unit cost") as error:
            picking.button_validate()
        self.assertNotEqual(picking.state, "done")
        message = error.exception.args[0]
        self.assertIn("even if «Create Invoice» is not used", message)
        self.assertIn("Unit Market Value column of its line", message)
        self.assertIn("sales price of the product", message)

    def test_market_value_message_in_spanish(self):
        """The message explains, in Spanish, that the delivery is not validated
        until the market value is corrected, even without «Crear factura»."""
        self.env["res.lang"]._activate_lang("es_VE")
        self.env["ir.module.module"].search([("name", "=", "l10n_ve_donation")])._update_translations(["es_VE"])
        self.product_storable.list_price = 1000.0
        picking = self._create_donation_picking(quantity=1.0, partner=self.partner, reason="x")
        picking.move_ids.donation_market_value = 1000.0
        self._create_stock(self.product_storable, 1.0, picking.location_id)
        picking.action_confirm()
        picking.action_assign()
        picking.move_ids.write({"quantity": 1.0, "picked": True})
        with self.assertRaises(UserError) as error:
            picking.with_context(lang="es_VE").button_validate()
        message = error.exception.args[0]
        self.assertIn("es menor que su costo unitario", message)
        self.assertIn("aunque no se use «Crear factura»", message)
        self.assertIn("la entrega no se valida hasta corregirlo", message)
        self.assertIn("columna «Valor de mercado unitario»", message)
        self.assertNotEqual(picking.state, "done")

    def test_missing_market_value_blocks_validation(self):
        picking = self._create_donation_picking(quantity=1.0, partner=self.partner, reason="x")
        picking.move_ids.donation_market_value = 0.0
        self._create_stock(self.product_storable, 1.0, picking.location_id)
        picking.action_confirm()
        picking.action_assign()
        picking.move_ids.write({"quantity": 1.0, "picked": True})
        with self.assertRaisesRegex(UserError, "is missing. It is required in every donation delivery"):
            picking.button_validate()
        self.assertNotEqual(picking.state, "done")

    def test_no_configured_account_blocks_taxed_withdrawal(self):
        picking = self._delivery()
        self.company.donation_withdrawal_vat_account_id = False
        with self.assertRaisesRegex(UserError, "Withdrawal VAT Expense Account"):
            picking.create_invoice()
        self.assertFalse(picking.donation_withdrawal_move_id)

    def test_account_cannot_be_the_output_vat_account(self):
        with self.assertRaisesRegex(ValidationError, "output VAT"):
            self.company.donation_withdrawal_vat_account_id = self.account_vat_output

    def test_second_withdrawal_is_rejected(self):
        picking = self._delivery()
        picking.create_invoice()
        with self.assertRaises(UserError):
            picking.create_invoice()

    def test_receipt_shows_the_reference(self):
        picking = self._delivery()
        invoice = picking.create_invoice()
        html = self.env["ir.actions.report"]._render_qweb_html(
            "l10n_ve_donation.donation_receipt_template_stock_picking", picking.ids)[0].decode()
        self.assertIn(invoice.name, html)

    def test_migration_translates_a_label_left_in_english(self):
        """A database whose Spanish value of the view holds the OLD term of the
        label (with a space inside the element, as the first versions of the
        template had it): the corrected .po does not match it and the
        migration must replace it with the translation of the current term."""
        import importlib.util
        from pathlib import Path
        self.env["res.lang"]._activate_lang("es_VE")
        self.env["ir.module.module"].search([("name", "=", "l10n_ve_donation")])._update_translations(["es_VE"])
        view = self.env.ref("l10n_ve_donation.donation_receipt_body")
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE ir_ui_view SET arch_db = jsonb_set(arch_db, '{es_VE}', "
            "to_jsonb(replace(arch_db->>'es_VE', "
            "'Documento de retiro de inventario:</span>', 'Inventory withdrawal document: </span>'))) "
            "WHERE id = %s", [view.id])
        view.invalidate_recordset()
        stale = view.with_context(lang="es_VE").arch_db
        self.assertIn("Inventory withdrawal document: </span>", stale)
        path = Path(__file__).parents[1] / "migrations" / "19.0.3.0.17" / "post-migration.py"
        spec = importlib.util.spec_from_file_location("l10n_ve_donation_migrate_label", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.migrate(self.env.cr, "19.0.3.0.15")
        view.invalidate_recordset()
        arch = view.with_context(lang="es_VE").arch_db
        self.assertIn("Documento de retiro de inventario:", arch)
        self.assertNotIn("Inventory withdrawal document", arch)

    def test_receipt_reference_label_is_translated(self):
        """The label of the reference is shown in Spanish in the receipt of a
        user with the Spanish language (it was left in English: the term of a
        QWeb view is the whole inline element, not only its text)."""
        self.env["res.lang"]._activate_lang("es_VE")
        self.env["ir.module.module"].search([("name", "=", "l10n_ve_donation")])._update_translations(["es_VE"])
        picking = self._delivery()
        picking.create_invoice()
        html = self.env["ir.actions.report"].with_context(lang="es_VE")._render_qweb_html(
            "l10n_ve_donation.donation_receipt_template_stock_picking", picking.ids)[0].decode()
        self.assertIn("Documento de retiro de inventario:", html)
        self.assertNotIn("Inventory withdrawal document", html)

    def test_invoicing_cron_does_not_issue_the_withdrawal(self):
        """The withdrawal document is issued only with the button, not by the
        cron that invoices the pending deliveries."""
        picking = self._delivery()
        self.assertEqual(picking.state_guide_dispatch, "to_invoice")
        picking.with_context(donation_withdrawal_manual_only=True).create_invoice()
        self.assertFalse(picking.donation_withdrawal_move_id)
        self.assertEqual(picking.state_guide_dispatch, "to_invoice")
        picking.create_invoice()
        self.assertTrue(picking.donation_withdrawal_move_id)

    def test_invoicing_cron_runs_in_manual_only_mode(self):
        seen = {}

        def fake(records):
            seen["manual_only"] = records.env.context.get("donation_withdrawal_manual_only")

        with patch(
            "odoo.addons.l10n_ve_stock_account.models.stock_picking.StockPicking._create_invoices_from_pickings",
            fake,
        ):
            self.env["stock.picking"]._create_invoices_from_pickings()
        self.assertTrue(seen.get("manual_only"))

    def test_button_hidden_when_a_done_line_has_no_market_value(self):
        """A delivery validated before the market value existed cannot create
        the document: the button is not offered."""
        picking = self._delivery()
        self.assertTrue(picking.show_create_invoice)
        picking.move_ids.donation_market_value = 0.0
        picking.invalidate_recordset(["show_create_invoice"])
        self.assertFalse(picking.show_create_invoice)

    def test_closing_entry_uses_the_configured_journal(self):
        journal = self.env["account.journal"].create({
            "name": "Withdrawals", "code": "DWD", "type": "general", "company_id": self.company.id,
        })
        self.company.donation_withdrawal_journal_id = journal
        invoice = self._delivery().create_invoice()
        closing = self.env["account.move"].search([
            ("ref", "=", "Closing of %s" % invoice.name), ("move_type", "=", "entry"),
        ])
        self.assertEqual(closing.journal_id, journal)

    def test_receipt_reference_is_readable_by_a_stock_user(self):
        picking = self._delivery()
        invoice = picking.create_invoice()
        stock_user = self.env["res.users"].create({
            "name": "Stock Only", "login": "stock_only_88341",
            "company_id": self.company.id, "company_ids": [Command.set(self.company.ids)],
            "group_ids": [Command.set([self.env.ref("stock.group_stock_user").id])],
        })
        reference = picking.with_user(stock_user).donation_withdrawal_reference
        self.assertIn(invoice.name, reference)

    def test_create_invoice_returns_every_withdrawal(self):
        pickings = self._delivery() | self._delivery()
        invoices = pickings.create_invoice()
        self.assertEqual(len(invoices), 2)
