from datetime import timedelta

from odoo import Command, fields
from odoo.tests import Form, TransactionCase, tagged


@tagged("post_install", "-at_install", "l10n_ve_accountant_core")
class TestPurchaseDateFollowsRate(TransactionCase):
    """With "Purchase Invoice Date Follows the Rate Date" the Invoice Date of a
    vendor bill takes its Rate Date in the form and is read-only, except for
    the "Edit Purchase Invoice and Rate Dates" group. Sales, documents created
    by code and companies without the setting keep today's behavior."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.usd = cls.env.ref("base.USD")
        cls.vef = cls.env.ref("base.VEF")
        cls.vef.active = True
        cls.company.write({
            "currency_id": cls.vef.id,
            "foreign_currency_id": cls.usd.id,
            "l10n_ve_purchase_date_follows_rate": True,
        })
        cls.today = fields.Date.context_today(cls.env["account.move"])
        cls.rate_day = cls.today - timedelta(days=5)
        cls.doc_day = cls.today - timedelta(days=3)
        cls._set_rates(cls.company)
        cls.partner = cls.env["res.partner"].create({"name": "Date Follows Rate Vendor", "company_id": False})
        cls.user = cls._create_user("purchase_dates_user", cls.company)
        cls.editor = cls._create_user("purchase_dates_editor", cls.company)
        cls.editor.group_ids += cls.env.ref("l10n_ve_accountant.group_edit_purchase_dates")

    @classmethod
    def _set_rates(cls, company):
        for day, value in ((cls.today, 40.0), (cls.rate_day, 30.0), (cls.doc_day, 35.0)):
            cls.env["res.currency.rate"].create({
                "currency_id": cls.usd.id,
                "company_id": company.id,
                "name": day,
                "rate": 1 / value,
            })

    @classmethod
    def _create_user(cls, login, company):
        return cls.env["res.users"].create({
            "name": login,
            "login": login,
            "company_id": company.id,
            "company_ids": [Command.set(company.ids)],
            "group_ids": [Command.set([
                cls.env.ref("base.group_user").id,
                cls.env.ref("account.group_account_invoice").id,
            ])],
        })

    def _form(self, move_type, user=None, company=None):
        env = self.env(user=user or self.user)
        moves = env["account.move"].with_company(company or self.company)
        return Form(moves.with_context(default_move_type=move_type))

    def test_bill_invoice_date_follows_rate_date(self):
        with self._form("in_invoice") as form:
            form.partner_id = self.partner
            form.invoice_date = self.rate_day
            self.assertEqual(form.invoice_date_display, self.rate_day)
            form.invoice_date = self.doc_day
            self.assertEqual(form.invoice_date_display, self.doc_day)
            self.assertAlmostEqual(form.foreign_rate, 35.0, places=4)
        move = form.save()
        self.assertEqual(move.invoice_date_display, self.doc_day)
        self.assertEqual(move.invoice_date, self.doc_day)

    def test_refund_and_receipt_follow_rate_date(self):
        for move_type in ("in_refund", "in_receipt"):
            with self.subTest(move_type=move_type), self._form(move_type) as form:
                form.partner_id = self.partner
                form.invoice_date = self.rate_day
                self.assertEqual(form.invoice_date_display, self.rate_day)

    def test_invoice_date_read_only_without_group(self):
        form = self._form("in_invoice")
        form.partner_id = self.partner
        with self.assertRaisesRegex(AssertionError, "readonly"):
            form.invoice_date_display = self.doc_day

    def test_group_can_edit_both_dates(self):
        with self._form("in_invoice", user=self.editor) as form:
            form.partner_id = self.partner
            form.invoice_date = self.rate_day
            form.invoice_date_display = self.doc_day
        move = form.save()
        self.assertEqual(move.invoice_date, self.rate_day)
        self.assertEqual(move.invoice_date_display, self.doc_day)

    def test_setting_off_keeps_dates_apart(self):
        self.company.l10n_ve_purchase_date_follows_rate = False
        with self._form("in_invoice") as form:
            form.partner_id = self.partner
            form.invoice_date_display = self.doc_day
            form.invoice_date = self.rate_day
            self.assertEqual(form.invoice_date_display, self.doc_day)

    def test_sales_not_affected(self):
        with self._form("out_invoice") as form:
            form.partner_id = self.partner
            form.invoice_date_display = self.doc_day
            self.assertEqual(form.invoice_date, self.doc_day)
            form.invoice_date = self.rate_day
            self.assertEqual(form.invoice_date_display, self.doc_day)

    def test_bill_created_by_code_keeps_its_dates(self):
        move = self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": self.partner.id,
            "invoice_date": self.rate_day,
            "invoice_date_display": self.doc_day,
        })
        self.assertEqual(move.invoice_date, self.rate_day)
        self.assertEqual(move.invoice_date_display, self.doc_day)

    def test_branch_uses_its_own_setting(self):
        branch = self.env["res.company"].create({
            "name": "Date Follows Rate Branch",
            "parent_id": self.company.id,
        })
        branch.foreign_currency_id = self.usd
        self.user.write({"company_ids": [Command.link(branch.id)]})
        self.assertFalse(branch.l10n_ve_purchase_date_follows_rate)
        # The vendor is not needed for the dates (its accounts belong to the main company).
        form = self._form("in_invoice", company=branch)
        form.invoice_date_display = self.doc_day
        form.invoice_date = self.rate_day
        self.assertEqual(form.invoice_date_display, self.doc_day)
        branch.l10n_ve_purchase_date_follows_rate = True
        # The vendor is not needed for the dates (its accounts belong to the main company).
        form = self._form("in_invoice", company=branch)
        form.invoice_date = self.rate_day
        self.assertEqual(form.invoice_date_display, self.rate_day)

    def test_independent_company_uses_its_own_setting(self):
        other = self.env["res.company"].create({
            "name": "Date Follows Rate Independent",
            "currency_id": self.vef.id,
        })
        other.foreign_currency_id = self.usd
        self._set_rates(other)
        expense = self.env["account.account"].with_company(other).create({
            "name": "Expense independent", "code": "689204", "account_type": "expense",
        })
        self.env["account.journal"].with_company(other).create({
            "name": "Purchase independent", "type": "purchase", "code": "PIND",
            "default_account_id": expense.id,
        })
        self.user.write({"company_ids": [Command.link(other.id)]})
        form = self._form("in_invoice", company=other)
        form.invoice_date_display = self.doc_day
        form.invoice_date = self.rate_day
        self.assertEqual(form.invoice_date_display, self.doc_day)
        # The main company keeps its own setting.
        form = self._form("in_invoice")
        form.partner_id = self.partner
        form.invoice_date = self.rate_day
        self.assertEqual(form.invoice_date_display, self.rate_day)
