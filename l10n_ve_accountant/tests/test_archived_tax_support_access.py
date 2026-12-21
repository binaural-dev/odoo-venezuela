from datetime import date

from odoo import Command, fields
from odoo.exceptions import AccessError
from odoo.tests import Form, TransactionCase, tagged

from .common_rates import set_rate

USD_RATE = 349.9272


@tagged("post_install", "-at_install", "l10n_ve_accountant_16945")
class TestArchivedTaxSupportAccess(TransactionCase):
    """Ticket 16945: the rule "Impuestos: No archivar para Soporte Fiscal"
    hid archived taxes from `group_fiscal_config_support`, so any document
    using one (the ISCMT of a past period, for instance) could no longer be
    opened by those users. Archived taxes stay readable; the rule still
    stops editing or unarchiving them."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.ref("base.main_company")
        cls.currency_vef = cls.env.ref("base.VEF")
        cls.currency_usd = cls.env.ref("base.USD")
        (cls.currency_vef | cls.currency_usd).active = True
        if (cls.company.currency_id, cls.company.foreign_currency_id) != (
            cls.currency_vef,
            cls.currency_usd,
        ):
            cls.company.write(
                {
                    "currency_id": cls.currency_vef.id,
                    "foreign_currency_id": cls.currency_usd.id,
                }
            )
        cls.day = date(2026, 1, 22)

        cls.branch = cls.env["res.company"].create(
            {
                "name": "Sucursal 16945",
                "parent_id": cls.company.id,
                "currency_id": cls.currency_vef.id,
                "foreign_currency_id": cls.currency_usd.id,
                "country_id": cls.company.country_id.id,
            }
        )
        cls.independent = cls.env["res.company"].create(
            {"name": "Independiente 16945", "currency_id": cls.currency_vef.id}
        )
        # The form opens with today's date before the invoice date is set.
        # The branch uses the rates of its parent.
        for day in (cls.day, fields.Date.context_today(cls.env.user)):
            set_rate(cls.env, cls.currency_usd, day, cls.company, USD_RATE)
        cls.env.user.write(
            {"company_ids": [Command.link(cls.branch.id), Command.link(cls.independent.id)]}
        )

        tax_group = cls.env["account.tax.group"].create(
            {"name": "ISCMT 16945", "company_id": cls.company.id}
        )
        cls.iscmt = cls.env["account.tax"].create(
            {
                "name": "ISCMT periodo anterior 16945",
                "amount": 10.0,
                "amount_type": "percent",
                "type_tax_use": "sale",
                "company_id": cls.company.id,
                "tax_group_id": tax_group.id,
            }
        )
        cls.partner = cls.env["res.partner"].create(
            {"name": "Cliente 16945", "company_id": False}
        )
        # Tests do not load a chart on the branch: it uses the parent accounts.
        cls.partner.with_company(cls.branch).property_account_receivable_id = (
            cls.partner.with_company(cls.company).property_account_receivable_id
        )
        cls.product = cls.env["product.product"].create(
            {
                "name": "Chimo 16945",
                "type": "consu",
                "company_id": False,
                "taxes_id": [Command.set(cls.iscmt.ids)],
            }
        )
        sale_journal = cls.env["account.journal"].search(
            [("type", "=", "sale"), ("company_id", "=", cls.company.id)], limit=1
        )
        if not cls.env["account.journal"].search(
            [("type", "=", "sale"), ("company_id", "=", cls.branch.id)], limit=1
        ):
            sale_journal.copy(
                {"name": "Ventas sucursal 16945", "code": "VS945", "company_id": cls.branch.id}
            )

    # -- helpers -----------------------------------------------------------

    def _support_user(self, login, company, companies=None):
        groups = [
            self.env.ref("base.group_user").id,
            self.env.ref("account.group_account_invoice").id,
            self.env.ref("l10n_ve_accountant.group_fiscal_config_support").id,
        ]
        companies = companies or company
        return self.env["res.users"].create(
            {
                "name": login,
                "login": login,
                "company_id": company.id,
                "company_ids": [Command.set(companies.ids)],
                "group_ids": [Command.set(groups)],
            }
        )

    def _posted_invoice(self, company):
        move_form = Form(
            self.env["account.move"]
            .with_company(company)
            .with_context(default_move_type="out_invoice")
        )
        move_form.partner_id = self.partner
        move_form.invoice_date = self.day
        with move_form.invoice_line_ids.new() as line:
            line.product_id = self.product
            line.price_unit = 100.0
        invoice = move_form.save()
        self.assertEqual(invoice.invoice_line_ids.tax_ids, self.iscmt)
        # Skip the confirmation wizard customer invoices open when posted.
        invoice.with_context(move_action_post_alert=True).action_post()
        self.assertEqual(invoice.state, "posted")
        return invoice

    def _assert_support_user_sees(self, invoice, user):
        invoice_user = invoice.with_user(user).with_context(
            allowed_company_ids=invoice.company_id.ids
        )
        move_form = Form(invoice_user)
        self.assertEqual(move_form.state, "posted")
        self.assertEqual(
            invoice_user.invoice_line_ids.tax_ids.mapped("name"), [self.iscmt.name]
        )
        self.assertEqual(invoice_user.amount_tax, 10.0)
        self.assertTrue(invoice_user.tax_totals)
        html = (
            self.env["ir.actions.report"]
            .with_user(user)
            .with_company(invoice.company_id)
            ._render_qweb_html("account.account_invoices", invoice.ids)[0]
        )
        self.assertIn(invoice.name, html.decode())

    # -- tests -------------------------------------------------------------

    def test_support_user_opens_and_prints_invoice_with_archived_tax(self):
        invoice = self._posted_invoice(self.company)
        self.iscmt.active = False
        user = self._support_user("soporte_fiscal_16945", self.company)
        self._assert_support_user_sees(invoice, user)

    def test_support_user_finds_archived_tax(self):
        self.iscmt.active = False
        Tax = self.env["account.tax"].with_user(
            self._support_user("soporte_fiscal_busca_16945", self.company)
        )
        found = Tax.with_context(active_test=False).search(
            [("id", "=", self.iscmt.id)]
        )
        self.assertEqual(found, self.iscmt)
        self.assertFalse(found.active)
        self.assertEqual(found.name, self.iscmt.name)

    def test_support_user_still_cannot_unarchive_or_edit_archived_tax(self):
        self.iscmt.active = False
        tax_user = self.iscmt.with_user(
            self._support_user("soporte_fiscal_desarchiva_16945", self.company)
        )
        with self.assertRaises(AccessError):
            tax_user.write({"active": True})
        with self.assertRaises(AccessError):
            tax_user.write({"amount": 12.0})
        self.assertFalse(self.iscmt.active)
        self.assertEqual(self.iscmt.amount, 10.0)

    def test_branch_user_opens_branch_invoice_with_archived_parent_tax(self):
        """A branch shares the taxes of its parent: a user limited to the
        branch opens the branch invoice that uses the archived parent tax."""
        invoice = self._posted_invoice(self.branch)
        self.assertEqual(invoice.company_id, self.branch)
        self.iscmt.active = False
        user = self._support_user("soporte_fiscal_sucursal_16945", self.branch)
        self._assert_support_user_sees(invoice, user)

    def test_independent_company_user_still_cannot_read_other_company_tax(self):
        """Reading archived taxes does not open other companies' taxes: the
        multi-company rule still applies."""
        self.iscmt.active = False
        tax_user = self.iscmt.with_user(
            self._support_user("soporte_fiscal_independiente_16945", self.independent)
        )
        with self.assertRaises(AccessError):
            tax_user.read(["name"])

    def test_support_group_is_not_assigned_by_default(self):
        """The group came from the homologation, when its users were meant to
        limit themselves; nobody gets it on install, not even the admin."""
        group = self.env.ref("l10n_ve_accountant.group_fiscal_config_support")
        self.assertNotIn(self.env.ref("base.user_admin"), group.user_ids)
        self.assertNotIn(self.env.ref("base.user_root"), group.user_ids)

    def test_support_group_implies_fiscal_config_user(self):
        user = self._support_user("soporte_fiscal_implica_16945", self.company)
        self.assertTrue(user.has_group("l10n_ve_accountant.group_fiscal_config_user"))
