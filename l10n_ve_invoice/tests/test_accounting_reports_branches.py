from datetime import date

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import Form, TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install", "l10n_ve_invoice")
class TestAccountingReportsBranches(TransactionCase):
    """Alcance del libro de ventas/compras con sucursales nativas de Odoo."""

    def setUp(self):
        super().setUp()
        Company = self.env["res.company"]
        self.main = self.env.ref("base.main_company")
        self.main.vat = "J085025545"
        self.branch_a = Company.create(
            {"name": "Sucursal A", "parent_id": self.main.id, "vat": "J-085025545"}
        )
        self.branch_b = Company.create(
            {"name": "Sucursal B", "parent_id": self.main.id, "vat": "J085025545"}
        )
        self.other_vat = Company.create(
            {"name": "Otro RIF", "parent_id": self.main.id, "vat": "J999999999"}
        )
        self.user = self.env.user
        self.user.company_ids |= self.branch_a | self.branch_b | self.other_vat

    def _wizard(self, report="sale", company=None, **kwargs):
        company = company or self.main
        vals = {
            "report": report,
            "company_id": company.id,
            "date_from": date(2026, 10, 1),
            "date_to": date(2026, 10, 31),
        }
        vals.update(kwargs)
        return self.env["wizard.accounting.reports"].create(vals)

    def test_has_branches_only_same_vat(self):
        self.assertTrue(self._wizard().has_branches)
        self.assertFalse(self._wizard(company=self.branch_a).has_branches)

    def test_has_branches_false_without_same_vat_children(self):
        self.branch_a.vat = "J111111111"
        self.branch_b.vat = "J222222222"
        self.assertFalse(self._wizard().has_branches)

    def test_scope_all_includes_same_vat_branches_only(self):
        wizard = self._wizard(branch_scope="all")
        self.assertEqual(
            wizard.report_company_ids, self.main | self.branch_a | self.branch_b
        )
        self.assertNotIn(self.other_vat, wizard.report_company_ids)

    def test_scope_main_excludes_branches(self):
        wizard = self._wizard(branch_scope="main")
        self.assertEqual(wizard.report_company_ids, self.main)

    def test_scope_branch_only_selected_branch(self):
        wizard = self._wizard(branch_scope="branch", branch_company_id=self.branch_a.id)
        self.assertEqual(wizard.report_company_ids, self.branch_a)
        self.assertEqual(wizard._get_header_company(), self.branch_a)

    def test_scope_branch_requires_branch(self):
        with self.assertRaises(UserError):
            self._wizard(branch_scope="branch")

    def test_scope_branch_rejects_other_vat(self):
        with self.assertRaises(UserError):
            self._wizard(branch_scope="branch", branch_company_id=self.other_vat.id)

    def test_active_branch_without_children_is_main(self):
        wizard = self._wizard(company=self.branch_a, branch_scope="all")
        self.assertEqual(wizard.report_company_ids, self.branch_a)

    def test_header_is_main_company_when_consolidated(self):
        self.assertEqual(self._wizard(branch_scope="all")._get_header_company(), self.main)

    def test_default_scope_is_all_with_branches(self):
        wizard = self.env["wizard.accounting.reports"].with_company(self.main).create(
            {"report": "sale", "date_from": date(2026, 10, 1), "date_to": date(2026, 10, 31)}
        )
        self.assertEqual(wizard.branch_scope, "all")

    def test_domain_uses_report_companies(self):
        wizard = self._wizard(branch_scope="all")
        self.assertIn(
            ("company_id", "in", wizard.report_company_ids.ids), wizard._get_domain()
        )

    def test_purchase_domain_with_branches_does_not_require_control(self):
        """The consolidated purchase book includes the fiscal machine vendor
        bills of every branch, which have no control number; the sales book
        keeps requiring it."""
        purchase = self._wizard("purchase", branch_scope="all")
        domain = purchase._get_domain()
        self.assertIn(("company_id", "in", purchase.report_company_ids.ids), domain)
        self.assertIn(self.branch_a, purchase.report_company_ids)
        self.assertNotIn(("correlative", "not in", ["/", False]), domain)
        sale = self._wizard("sale", branch_scope="all")
        self.assertIn(("correlative", "not in", ["/", False]), sale._get_domain())

    def test_report_companies_limited_to_user_access(self):
        self.user.company_ids -= self.branch_b
        wizard = self._wizard(branch_scope="all")
        self.assertNotIn(self.branch_b, wizard.report_company_ids)


@tagged("post_install", "-at_install", "l10n_ve_invoice")
class TestAccountingReportsUnselectedBranches(TransactionCase):
    """The user can access the branches but did not tick them in the company
    switcher: the consolidated book must still include them."""

    def setUp(self):
        super().setUp()
        Company = self.env["res.company"]
        self.main = self.env.ref("base.main_company")
        self.main.vat = "J085025545"
        self.branch = Company.create(
            {"name": "Sucursal Norte", "parent_id": self.main.id, "vat": "J085025545"}
        )
        self.independent = Company.create({"name": "Independiente", "vat": "J085025545"})
        self.user = new_test_user(
            self.env,
            login="zz_book_accountant",
            groups="base.group_user,account.group_account_user",
            company_id=self.main.id,
            company_ids=[Command.set((self.main | self.branch | self.independent).ids)],
        )
        self.partner = self.env["res.partner"].create({"name": "Contacto libro"})
        self.today = fields.Date.today()

    def _cancelled_move(self, company, move_type):
        """A cancelled document is listed in the book and needs no accounting setup."""
        journal_type = "sale" if move_type.startswith("out") else "purchase"
        # Do not rely on the database having a chart of accounts installed.
        journal = self.env["account.journal"].create(
            {
                "name": "Libro %s %s" % (journal_type, company.id),
                "code": "Z%s%s" % (journal_type[0].upper(), company.id),
                "type": journal_type,
                "company_id": company.id,
            }
        )
        move = self.env["account.move"].with_company(company).create(
            {
                "move_type": move_type,
                "partner_id": self.partner.id,
                "journal_id": journal.id,
                "invoice_date": self.today,
            }
        )
        move.button_cancel()
        move.correlative = "00-%s" % move.id
        return move

    def _wizard(self, report, **values):
        """The wizard as the web client opens it, with only the main company ticked."""
        env = self.env(user=self.user, context={"allowed_company_ids": [self.main.id]})
        form = Form(env["wizard.accounting.reports"].with_context(default_report=report))
        form.date_from = self.today
        form.date_to = self.today
        for name, value in values.items():
            setattr(form, name, value)
        return form.save()

    def _assert_book_generated(self, wizard, url):
        self.env.invalidate_all()
        action = wizard.generate_report()
        self.assertEqual(action["url"], "%s?wizard_id=%s" % (url, wizard.id))

    def test_consolidated_purchase_book_reads_unticked_branches(self):
        self._cancelled_move(self.branch, "in_invoice")
        wizard = self._wizard("purchase")
        self.assertEqual(wizard.branch_scope, "all")
        self.assertEqual(wizard.report_company_ids.ids, (self.main | self.branch).ids)
        self._assert_book_generated(wizard, "/web/download_purchase_book")

    def test_consolidated_sale_book_reads_unticked_branches(self):
        self._cancelled_move(self.branch, "out_invoice")
        self._assert_book_generated(self._wizard("sale"), "/web/download_sales_book")

    def test_main_scope_does_not_read_unticked_branches(self):
        self._cancelled_move(self.branch, "in_invoice")
        wizard = self._wizard("purchase", branch_scope="main")
        with self.assertRaisesRegex(UserError, "purchase records"):
            wizard.generate_report()

    def test_consolidated_excludes_independent_company_with_same_vat(self):
        wizard = self._wizard("purchase")
        self.assertEqual(wizard.report_company_ids.ids, (self.main | self.branch).ids)

    def test_consolidated_is_blocked_when_a_branch_is_not_allowed(self):
        self._cancelled_move(self.main, "in_invoice")
        self.user.company_ids = [Command.unlink(self.branch.id)]
        wizard = self._wizard("purchase")
        with self.assertRaisesRegex(UserError, "Sucursal Norte"):
            wizard.generate_report()

    def test_main_scope_ignores_branches_not_allowed(self):
        self._cancelled_move(self.main, "in_invoice")
        self.user.company_ids = [Command.unlink(self.branch.id)]
        self._assert_book_generated(
            self._wizard("purchase", branch_scope="main"), "/web/download_purchase_book"
        )
