from datetime import date, datetime, timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import tagged

from .common import TestDonationReceptionCommon

REPORT = "l10n_ve_donation.report"


@tagged("l10n_ve_donation", "donation_report", "-at_install", "post_install")
class TestDonationReport(TestDonationReceptionCommon):
    """Report of donations given and received: four sources (goods, money,
    bank statement, donation sale), each document once.

    Covers: REQ-DON-045, REQ-DON-046, REQ-DON-047, REQ-DON-048, REQ-DON-049,
    REQ-DON-050, REQ-DON-051, REQ-DON-052, REQ-DON-053.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        company_ids = [Command.set([cls.company.id])]
        # The rate of the entries is the one of the day they are made.
        cls.env["res.currency.rate"].search([
            ("currency_id", "=", cls.currency_usd.id),
            ("company_id", "=", cls.company.id),
            ("name", "=", fields.Date.today()),
        ]).rate = 1.0 / 928.5454
        cls.env["res.currency.rate"].create([{
            "currency_id": cls.currency_usd.id,
            "company_id": cls.company.id,
            "name": day,
            "rate": 1.0 / value,
        } for day, value in (
            (date(2026, 11, 15), 928.5454), (date(2026, 11, 30), 500.0),
            (date(2026, 12, 2), 928.5454), (date(2026, 12, 5), 928.5454),
        )])
        cls.account_bank = cls.env["account.account"].create({
            "name": "Bank Report Test", "code": "DON100901", "account_type": "asset_cash",
            "company_ids": company_ids,
        })
        cls.account_suspense = cls.env["account.account"].create({
            "name": "Suspense Report Test", "code": "DON119901", "account_type": "asset_current",
            "company_ids": company_ids,
        })
        cls.journal_bank = cls.env["account.journal"].create({
            "name": "Bank Report Test", "type": "bank", "code": "TRB",
            "company_id": cls.company.id,
            "default_account_id": cls.account_bank.id,
            "suspense_account_id": cls.account_suspense.id,
        })
        cls.foundation = cls.env["res.partner"].create({"name": "Foundation Beneficiary"})

    # ---- helpers

    def _rows(self, domain=()):
        self.env.flush_all()
        return self.env[REPORT].search([("company_id", "=", self.company.id), *domain])

    def _row(self, document, domain=()):
        rows = self._rows([("document", "=", document), *domain])
        self.assertEqual(len(rows), 1, f"{document} must be one row of the report.")
        return rows

    def _post(self, move):
        move.with_context(move_action_post_alert=True).action_post()
        return move

    def _money_given(self, amount=9285.45, account=None, entry_date="2026-11-15", beneficiary=True):
        return self._post(self.env["account.move"].create({
            "move_type": "entry",
            "is_donation": True,
            "date": entry_date,
            "journal_id": self.journal_general.id,
            "ref": "Gift given",
            "partner_id": self.foundation.id if beneficiary else False,
            "line_ids": [
                Command.create({
                    "account_id": (account or self.account_expense).id,
                    "debit": amount, "credit": 0, "name": "Gift",
                }),
                Command.create({"account_id": self.account_receivable.id, "debit": 0, "credit": amount}),
            ],
        }))

    def _money_received(self, amount=500.0, entry_date=None):
        donor = {"partner_id": self.donor.id}
        return self._post(self.env["account.move"].create({
            "move_type": "entry",
            "is_donation": True,
            **({"date": entry_date} if entry_date else {}),
            "journal_id": self.journal_general.id,
            "ref": "Gift received",
            "line_ids": [
                Command.create({"account_id": self.account_bank.id, "debit": amount, "credit": 0, **donor}),
                Command.create({"account_id": self.account_income.id, "debit": 0, "credit": amount, **donor}),
            ],
        }))

    def _statement_donation(self, amount=1000.0):
        statement_line = self.env["account.bank.statement.line"].create({
            "journal_id": self.journal_bank.id,
            "date": fields.Date.today(),
            "payment_ref": "Gift of the donor",
            "partner_id": self.donor.id,
            "amount": amount,
        })
        _liquidity, suspense, _other = statement_line._seek_for_lines()
        suspense.with_context(skip_readonly_check=True).write({"account_id": self.account_income.id})
        return statement_line.move_id

    def _delivery(self, quantity=2.0, reason="Delivery reason"):
        picking = self._create_donation_picking(
            quantity=quantity, partner=self.foundation, reason=reason, validate=True
        )
        self.assertEqual(picking.state, "done")
        return picking

    def _reception_done(self, **kwargs):
        picking = self._support(self._reception(**kwargs))
        self._validate(picking)
        self.assertEqual(picking.state, "done")
        return picking

    def _donation_invoice(self):
        invoice = self.env["account.move"].create({
            "move_type": "out_invoice",
            "is_donation": True,
            "partner_id": self.foundation.id,
            "journal_id": self.journal_sale.id,
            "invoice_date": fields.Date.today(),
            "invoice_date_display": fields.Date.today(),
            "ref": "Donation sale",
            "invoice_line_ids": [Command.create({
                "product_id": self.product_donation.id,
                "quantity": 1,
                "price_unit": 100.0,
                "tax_ids": [Command.set(self.sale_tax.ids)],
            })],
        })
        invoice.action_post()  # stops at the alert wizard
        invoice.with_context(move_action_post_alert=True).action_post()
        return invoice

    # ---- REQ-DON-046 / REQ-DON-047: what enters and the columns

    def test_01_a_delivery_is_one_goods_row_with_its_entry_and_no_money_row(self):
        picking = self._delivery(quantity=2.0)
        entry = picking.move_ids.account_move_id
        row = self._row(picking.name)
        self.assertEqual((row.type, row.form, row.state), ("outgoing", "goods", "valid"))
        self.assertEqual(row.partner_id, self.foundation)
        self.assertEqual(row.vat, self.foundation._get_donation_vat())
        self.assertEqual(row.product_id, self.product_storable)
        self.assertEqual((row.quantity, row.uom_id), (2.0, self.product_storable.uom_id))
        self.assertEqual(row.reason, "Delivery reason")
        self.assertEqual(row.account_id, self.account_expense)
        self.assertTrue(row.has_entry)
        self.assertAlmostEqual(row.amount_bs, 30.0, places=2)
        self.assertAlmostEqual(row.amount_bs, sum(entry.line_ids.mapped("debit")), places=2)
        self.assertFalse(self._rows([("document", "=", entry.name)]), "The valuation entry is not money.")

    def test_02_no_double_count_of_the_delivery_and_the_statement_line(self):
        picking = self._delivery()
        entry = picking.move_ids.account_move_id
        statement_entry = self._statement_donation()
        rows = self._rows([("document", "in", [picking.name, entry.name, statement_entry.name])])
        self.assertEqual(sorted(rows.mapped("document")), sorted([picking.name, statement_entry.name]))
        statement_row = rows.filtered(lambda r: r.document == statement_entry.name)
        self.assertEqual((statement_row.type, statement_row.form), ("incoming", "money"))
        self.assertEqual(statement_row.partner_id, self.donor)
        self.assertAlmostEqual(statement_row.amount_bs, 1000.0, places=2)
        self.assertEqual(statement_row.account_id, self.account_income)

    def test_03_a_reception_with_declared_value_has_the_amount_rate_and_usd_of_its_entry(self):
        picking = self._reception_done(quantity=10.0, price=5000.0)
        row = self._row(picking.name)
        self.assertEqual((row.type, row.form), ("incoming", "goods"))
        self.assertEqual(row.partner_id, self.donor)
        self.assertEqual(row.account_id, self.account_income)
        self.assertAlmostEqual(row.amount_bs, 50000.0, places=2)
        self.assertAlmostEqual(row.rate, 928.5454, places=4)
        self.assertAlmostEqual(row.amount_usd, 53.85, places=2)

    def test_04_a_reception_without_reliable_value_has_amount_zero_and_no_entry(self):
        picking = self._reception_done(quantity=3.0, no_reliable=True, reason="No document of the donor")
        self.assertFalse(picking.move_ids.account_move_id)
        row = self._row(picking.name)
        self.assertEqual(row.amount_bs, 0.0)
        self.assertEqual(row.amount_usd, 0.0)
        self.assertFalse(row.has_entry)
        self.assertEqual(row.quantity, 3.0)

    def test_05_a_reception_in_another_unit_is_converted_to_the_unit_of_the_product(self):
        dozen = self.env.ref("uom.product_uom_dozen")
        picking = self._reception_done(quantity=2.0, price=10.0, uom=dozen)
        row = self._row(picking.name)
        self.assertEqual(row.uom_id, self.product_average.uom_id)
        self.assertEqual(row.quantity, 24.0)

    def test_06_the_delivery_of_a_donation_sale_is_not_goods(self):
        picking = self._delivery()
        sale_order = self.env["sale.order"].create({
            "partner_id": self.foundation.id,
            "is_donation": True,
            "manually_set_rate": True,
            "foreign_rate": 1.0,
            "foreign_inverse_rate": 1.0,
        })
        self.env.flush_all()
        self.env.cr.execute("UPDATE stock_picking SET sale_id = %s WHERE id = %s", (sale_order.id, picking.id))
        self.env.invalidate_all()
        self.assertFalse(self._rows([("document", "=", picking.name)]))

    def test_07_the_goods_of_a_transfer_done_at_21_in_caracas_are_in_that_month(self):
        picking = self._delivery()
        # 2026-11-30 21:00 in Caracas (UTC-4) is already December 1st in UTC.
        picking.date_done = datetime(2026, 12, 1, 1, 0)
        self.assertEqual(self._row(picking.name).date, date(2026, 11, 30))
        november = self._rows([
            ("document", "=", picking.name), ("date", ">=", "2026-11-01"), ("date", "<=", "2026-11-30"),
        ])
        self.assertEqual(len(november), 1)

    def test_08_without_entry_the_rate_is_the_one_of_the_day_of_the_transfer(self):
        picking = self._reception_done(quantity=1.0, no_reliable=True, reason="No document")
        picking.date_done = datetime(2026, 12, 1, 1, 0)
        self.assertAlmostEqual(self._row(picking.name).rate, 500.0, places=4)

    # ---- REQ-DON-048 / REQ-DON-049: money

    def test_09_money_given_has_the_beneficiary_and_the_usd_of_the_entry(self):
        entry = self._money_given(amount=9285.45)
        row = self._row(entry.name)
        self.assertEqual((row.type, row.form, row.state), ("outgoing", "money", "valid"))
        self.assertEqual(row.partner_id, self.foundation)
        self.assertEqual(row.date, date(2026, 11, 15))
        self.assertEqual(row.reason, "Gift given")
        self.assertEqual(row.account_id, self.account_expense)
        self.assertAlmostEqual(row.amount_bs, 9285.45, places=2)
        self.assertAlmostEqual(row.amount_usd, 10.0, places=2)
        self.assertAlmostEqual(row.rate, 928.5454, places=4)
        self.assertTrue(row.has_entry)

    def test_10_money_given_without_beneficiary_has_no_contact(self):
        entry = self._money_given(beneficiary=False)
        self.assertFalse(self._row(entry.name).partner_id)

    def test_11_money_received_has_the_donor_and_a_positive_amount(self):
        entry = self._money_received(amount=500.0)
        row = self._row(entry.name)
        self.assertEqual((row.type, row.form), ("incoming", "money"))
        self.assertEqual(row.partner_id, self.donor)
        self.assertEqual(row.account_id, self.account_income)
        self.assertAlmostEqual(row.amount_bs, 500.0, places=2)
        self.assertAlmostEqual(row.amount_usd, 500.0 / 928.5454, places=2)

    def test_12_a_draft_or_a_non_donation_entry_is_not_in_the_report(self):
        draft = self.env["account.move"].create({
            "move_type": "entry", "is_donation": True, "journal_id": self.journal_general.id,
            "line_ids": [
                Command.create({"account_id": self.account_expense.id, "debit": 5, "credit": 0}),
                Command.create({"account_id": self.account_receivable.id, "debit": 0, "credit": 5}),
            ],
        })
        plain = self.env["account.move"].create({
            "move_type": "entry", "journal_id": self.journal_general.id,
            "line_ids": [
                Command.create({"account_id": self.account_expense.id, "debit": 5, "credit": 0}),
                Command.create({"account_id": self.account_receivable.id, "debit": 0, "credit": 5}),
            ],
        })
        self._post(plain)
        self.assertFalse(self._rows([("document", "in", [draft.name, plain.name])]))

    def test_13_in_a_company_with_usd_currency_the_columns_are_inverted(self):
        # The company is made USD in the database to see the inversion of the
        # columns of the entry that it already has (shortcut of the test).
        entry = self._money_given(amount=9285.45)
        line = entry.line_ids.filtered(lambda l: l.account_id == self.account_expense)
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE res_company SET currency_id = %s WHERE id = %s",
            (self.currency_usd.id, self.company.id),
        )
        self.env.invalidate_all()
        row = self._row(entry.name)
        self.assertAlmostEqual(row.amount_bs, line.foreign_balance, places=2)
        self.assertAlmostEqual(row.amount_usd, line.balance, places=2)
        self.assertAlmostEqual(row.rate, entry.foreign_inverse_rate, places=3)

    # ---- REQ-DON-050: donation sale and reversals

    def test_14_a_donation_sale_with_its_credit_note_is_one_row_not_reverted(self):
        invoice = self._donation_invoice()
        credit_note = self.env["account.move"].search([("reversed_entry_id", "=", invoice.id)])
        self.assertEqual(credit_note.state, "posted")
        document = f"{invoice.name}, {credit_note.name}"
        rows = self._rows([("form", "=", "sale"), ("document", "=", document)])
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows.type, rows.state), ("outgoing", "valid"))
        self.assertEqual(rows.partner_id, self.foundation)
        self.assertEqual(rows.document, document, "The invoice and its credit note.")
        # 100 USD at the rate of the day, the base without the tax.
        self.assertAlmostEqual(rows.amount_bs, 92854.54, places=2)
        self.assertEqual(rows.account_id, self.account_expense)

    def test_15_a_reversal_in_another_month_is_a_negative_row_and_both_are_reverted(self):
        original = self._money_given(amount=9285.45, entry_date="2026-11-15")
        reversal = original._reverse_moves([{"date": date(2026, 12, 5), "ref": "Reversal"}])
        reversal._post(soft=False)
        row = self._row(original.name)
        reverse_row = self._row(reversal.name)
        self.assertEqual((row.state, reverse_row.state), ("reverted", "reverted"))
        self.assertEqual(reverse_row.date, date(2026, 12, 5))
        self.assertAlmostEqual(reverse_row.amount_bs, -9285.45, places=2)
        self.assertAlmostEqual(reverse_row.amount_usd, -10.0, places=2)
        current = self._rows([("state", "=", "valid"), ("document", "in", [original.name, reversal.name])])
        self.assertFalse(current)

    def test_16_without_the_current_filter_the_total_by_account_is_the_ledger_movement(self):
        account = self.account_expense.copy({"code": "DON610777", "name": "Expense Ledger Test"})
        original = self._money_given(amount=300.0, account=account, entry_date="2026-11-15")
        self._money_given(amount=120.0, account=account, entry_date="2026-12-02")
        original._reverse_moves([{"date": date(2026, 12, 5)}])._post(soft=False)
        for first, last in (("2026-11-01", "2026-11-30"), ("2026-12-01", "2026-12-31")):
            lines = self.env["account.move.line"].search([
                ("account_id", "=", account.id), ("parent_state", "=", "posted"),
                ("date", ">=", first), ("date", "<=", last),
            ])
            rows = self._rows([("account_id", "=", account.id), ("date", ">=", first), ("date", "<=", last)])
            self.assertAlmostEqual(sum(rows.mapped("amount_bs")), sum(lines.mapped("balance")), places=2)
        self.assertAlmostEqual(
            sum(self._rows([("account_id", "=", account.id), ("state", "=", "valid")]).mapped("amount_bs")),
            120.0, places=2,
        )

    # ---- REQ-DON-045: access

    def test_17_only_accounting_and_the_donation_manager_read_the_report(self):
        def user(login, *groups):
            return self.env["res.users"].create({
                "name": login, "login": login, "company_id": self.company.id,
                "company_ids": [Command.set(self.company.ids)],
                "group_ids": [Command.set((self.env.ref("base.group_user").ids + [g.id for g in groups]))],
            })

        plain = user("report_plain")
        manager = user("report_manager", self.env.ref("l10n_ve_donation.group_donation_manager"))
        accountant = user("report_accountant", self.env.ref("account.group_account_readonly"))
        with self.assertRaises(AccessError):
            self.env[REPORT].with_user(plain).search([])
        self.env[REPORT].with_user(manager).search([])
        self.env[REPORT].with_user(accountant).search([])
        menu = self.env.ref("l10n_ve_donation.menu_donation_report")
        self.assertEqual(menu.parent_id, self.env.ref("account.menu_finance_reports"))
        self.assertFalse(menu.group_ids & plain.group_ids)
        self.assertTrue(menu.group_ids & manager.group_ids)
        self.assertTrue(menu.group_ids & accountant.group_ids)
        # What each one really reaches: `_visible_menu_ids` also lists a menu whose parent is
        # hidden, but the menu tree is built from the roots, so it is only reached when the
        # whole chain of parents is visible.
        stock_menu = self.env.ref("l10n_ve_donation.menu_donation_report_inventory")
        self.assertEqual(stock_menu.parent_id, self.env.ref("stock.menu_stock_transfers"))
        manager_stock = user(
            "report_manager_stock", self.env.ref("l10n_ve_donation.group_donation_manager"),
            self.env.ref("stock.group_stock_user"))

        def reaches(who, target):
            visible = self.env["ir.ui.menu"].with_user(who)._visible_menu_ids()
            while target:
                if target.id not in visible:
                    return False
                target = target.parent_id
            return True

        self.assertTrue(reaches(manager_stock, stock_menu))
        self.assertFalse(reaches(manager_stock, menu), "With no Accounting level, the Accounting menu is out of reach.")
        self.assertTrue(reaches(accountant, menu))
        self.assertFalse(reaches(accountant, stock_menu))
        self.assertFalse(reaches(plain, menu))
        self.assertFalse(reaches(plain, stock_menu))

    # ---- REQ-DON-053: extension by source

    def test_18_a_column_added_to_the_goods_source_is_in_its_rows(self):
        picking = self._delivery(reason="Extension")
        money = self._money_given()
        Report = type(self.env[REPORT])
        original = Report._select_goods

        def extended(report):
            return {**original(report), "custom_reason": "UPPER(p.donation_reason)"}

        with patch.object(Report, "_select_goods", extended):
            query = self.env[REPORT]._table_query
        self.env.flush_all()
        self.env.cr.execute(f"SELECT document, custom_reason FROM ({query}) q WHERE company_id = %s", (self.company.id,))
        custom = dict(self.env.cr.fetchall())
        self.assertEqual(custom[picking.name], "EXTENSION")
        self.assertIsNone(custom[money.name])

    # ---- REQ-DON-052: summary of the period (PDF)

    def _summary_html(self, wizard):
        # In English, so the amounts and dates are read the same whatever the language of the database.
        html, _type = self.env["ir.actions.report"].with_context(lang="en_US")._render_qweb_html(
            "l10n_ve_donation.action_report_donation_summary", wizard.ids)
        return html.decode()

    def _wizard(self, date_from="2026-11-01", date_to="2026-12-31"):
        return self.env["l10n_ve_donation.report.wizard"].create({
            "company_id": self.company.id, "date_from": date_from, "date_to": date_to,
        })

    def test_19_the_wizard_defaults_to_the_current_month_and_rejects_from_after_to(self):
        """Covers: REQ-DON-052"""
        today = fields.Date.context_today(self.env["l10n_ve_donation.report.wizard"])
        wizard = self.env["l10n_ve_donation.report.wizard"].create({})
        self.assertEqual(wizard.date_from, today.replace(day=1))
        self.assertEqual(wizard.date_to, fields.Date.end_of(today, "month"))
        with self.assertRaises(ValidationError):
            wizard.date_from = wizard.date_to + timedelta(days=1)
        # The admin would be sent to the layout configurator first (no report layout in the test company).
        action = wizard.with_context(discard_logo_check=True).action_print()
        self.assertEqual(action["report_name"], "l10n_ve_donation.donation_summary_template")

    def test_20_the_summary_has_the_company_period_totals_and_contact_detail_without_reverted(self):
        """Covers: REQ-DON-052"""
        self._money_given(amount=9285.45, entry_date="2026-12-02")
        self._money_given(amount=928.55, entry_date="2026-11-15")._reverse_moves(
            [{"date": date(2026, 12, 5)}])[0]._post(soft=False)
        self._money_received(amount=500.0, entry_date="2026-12-02")
        wizard = self._wizard()
        self.env.flush_all()
        summary = self.env["report.l10n_ve_donation.donation_summary_template"]._summary(wizard)
        # The reverted donation of 928.55 and its reversal are not counted.
        self.assertAlmostEqual(summary["totals"][("outgoing", "money")][0], 9285.45, places=2)
        self.assertAlmostEqual(summary["totals"][("outgoing", "money")][1], 10.0, places=2)
        self.assertAlmostEqual(summary["contacts"][self.foundation]["outgoing"][0], 9285.45, places=2)
        self.assertAlmostEqual(summary["contacts"][self.donor]["incoming"][0], 500.0, places=2)
        html = self._summary_html(wizard)
        for text in (
            self.company.name, self.company.partner_id._get_donation_vat(), "Donations Summary of the Period",
            "11/01/2026", "12/31/2026", "Money", "Foundation Beneficiary", "9,285.45", "500.00",
        ):
            self.assertIn(text, html)
        self.assertNotIn("928.55", html)

    def test_21_the_summary_without_rows_renders_with_zero_totals(self):
        """Covers: REQ-DON-052"""
        wizard = self._wizard("2020-01-01", "2020-01-31")
        self.env.flush_all()
        summary = self.env["report.l10n_ve_donation.donation_summary_template"]._summary(wizard)
        self.assertFalse(summary["totals"] or summary["contacts"])
        self.assertIn("0.00", self._summary_html(wizard))

    def test_22_the_reversal_of_a_delivery_entry_is_a_negative_goods_row_and_both_are_reverted(self):
        """Covers: REQ-DON-050"""
        picking = self._delivery(quantity=2.0)
        entry = picking.move_ids.account_move_id
        reversal = entry._reverse_moves([{"date": date(2026, 12, 5)}])
        reversal._post(soft=False)
        row = self._row(picking.name)
        reverse_row = self._row(reversal.name)
        self.assertEqual((row.state, reverse_row.state), ("reverted", "reverted"))
        self.assertEqual((reverse_row.form, reverse_row.type, reverse_row.product_id), ("goods", "outgoing", row.product_id))
        self.assertEqual(reverse_row.date, date(2026, 12, 5))
        self.assertAlmostEqual(reverse_row.amount_bs, -row.amount_bs, places=2)
        self.assertAlmostEqual(reverse_row.amount_usd, -row.amount_usd, places=2)
        self.assertAlmostEqual(reverse_row.quantity, -row.quantity, places=2)
        # Without the current filter the account adds up as the ledger: the entry and its reversal cancel.
        both = self._rows([("document", "in", [picking.name, reversal.name])])
        self.assertAlmostEqual(sum(both.mapped("amount_bs")), 0.0, places=2)
        self.assertFalse(self._rows([("state", "=", "valid"), ("document", "in", [picking.name, reversal.name])]))
