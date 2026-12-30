"""TI-17301: a payment typed in with an IGTF journal is an advance by itself.

It used to reject the journal until the user checked "Is advance payment" by hand. Now the check
is set and locked. The register payment wizard is not affected: its payments are
regular ones.
"""
from freezegun import freeze_time

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import Form, TransactionCase, tagged

from .test_igtf_common_partner_formal_VEF import IGTFTestCommon


@freeze_time("2026-03-10 12:00:00")
@tagged("post_install", "-at_install", "l10n_ve_igtf_advance_payment_igtf_journal")
class TestAdvancePaymentIgtfJournal(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.usd = cls.env.ref("base.USD")
        cls.usd.active = True
        cls.supplier_account = cls._advance_account(cls.company, "asset_current", "1173001")
        cls.customer_account = cls._advance_account(cls.company, "liability_current", "2173001")
        cls.company.write({
            "advance_supplier_account_id": cls.supplier_account.id,
            "advance_customer_account_id": cls.customer_account.id,
        })
        if cls.company.currency_id != cls.usd:
            cls.env["res.currency.rate"].search([
                ("currency_id", "=", cls.usd.id), ("company_id", "=", cls.company.id),
            ]).unlink()
            cls.env["res.currency.rate"].create({
                "name": "2026-03-10",
                "currency_id": cls.usd.id,
                "company_id": cls.company.id,
                "inverse_company_rate": 100.0,
            })
        cls.partner = cls.env["res.partner"].create({"name": "TI-17301 Contacto", "company_id": False})
        cls.igtf_journal = cls._bank_journal(cls.company, "TI301", is_igtf=True)
        cls.regular_journal = cls._bank_journal(cls.company, "TI302", is_igtf=False)

    @classmethod
    def _advance_account(cls, company, account_type, code):
        return cls.env["account.account"].with_company(company).create({
            "name": f"Anticipo {code}",
            "code": code,
            "account_type": account_type,
            "reconcile": True,
            "is_advance_account": True,
            "company_ids": [Command.set(company.ids)],
        })

    @classmethod
    def _bank_journal(cls, company, code, is_igtf):
        account = cls.env["account.account"].with_company(company).create({
            "name": f"Banco {code}",
            "code": f"1009{code[-3:]}",
            "account_type": "asset_cash",
            "company_ids": [Command.set(company.ids)],
        })
        journal = cls.env["account.journal"].with_company(company).create({
            "name": f"Banco {code}",
            "code": code,
            "type": "bank",
            "company_id": company.id,
            "currency_id": cls.usd.id if is_igtf else False,
            "default_account_id": account.id,
            "is_igtf": is_igtf,
        })
        lines = journal.inbound_payment_method_line_ids | journal.outbound_payment_method_line_ids
        lines.payment_account_id = account
        return journal

    def _form(self, partner_type, company=None):
        """Payment form as opened from the menu once the user unchecks "Is advance payment"."""
        company = company or self.company
        return Form(self.env["account.payment"].with_company(company).with_context(
            allowed_company_ids=company.ids,
            lang="en_US",
            default_payment_type="outbound" if partner_type == "supplier" else "inbound",
            default_partner_type=partner_type,
            default_journal_id=self.regular_journal.id if company == self.company else False,
            default_is_advance_payment=False,
        ))

    def _expected_account(self, partner_type):
        return self.supplier_account if partner_type == "supplier" else self.customer_account

    def test_igtf_journal_marks_and_locks_the_advance(self):
        for partner_type in ("supplier", "customer"):
            with self.subTest(partner_type=partner_type):
                form = self._form(partner_type)
                form.partner_id = self.partner
                self.assertFalse(form.is_advance_payment)
                form.journal_id = self.igtf_journal
                self.assertTrue(form.is_advance_payment)
                self.assertTrue(form._get_modifier("is_advance_payment", "readonly"))
                self.assertEqual(form.destination_account_id, self._expected_account(partner_type))
                form.amount = 100.0
                payment = form.save()
                self.assertTrue(payment.is_advance_payment)
                payment.action_post()
                lines = payment.move_id.line_ids
                advance = lines.filtered(lambda line: line.account_id == self._expected_account(partner_type))
                self.assertEqual(len(advance), 1)
                self.assertEqual(len(lines), 2, "An advance carries no IGTF lines")
                self.assertAlmostEqual(abs(advance.amount_currency), 100.0)
                self.assertAlmostEqual(sum(lines.mapped("balance")), 0.0)

    def test_journal_chosen_before_the_contact(self):
        """It used to skip the validation and let a regular IGTF payment be saved."""
        for partner_type in ("supplier", "customer"):
            with self.subTest(partner_type=partner_type):
                form = self._form(partner_type)
                form.journal_id = self.igtf_journal
                self.assertTrue(form.is_advance_payment)
                form.partner_id = self.partner
                form.amount = 100.0
                payment = form.save()
                self.assertTrue(payment.is_advance_payment)
                self.assertEqual(payment.destination_account_id, self._expected_account(partner_type))

    def test_other_journal_unlocks_the_check(self):
        form = self._form("supplier")
        form.partner_id = self.partner
        form.journal_id = self.igtf_journal
        form.journal_id = self.regular_journal
        self.assertFalse(form._get_modifier("is_advance_payment", "readonly"))
        form.is_advance_payment = False
        form.amount = 100.0
        payment = form.save()
        self.assertFalse(payment.is_advance_payment)
        self.assertEqual(payment.destination_account_id.account_type, "liability_payable")

    def test_without_advance_account_says_what_to_configure(self):
        self.company.write({
            "advance_supplier_account_id": False,
            "advance_customer_account_id": False,
        })
        partner = self.env["res.partner"].create({
            "name": "TI-17301 Sin cuenta",
            "default_advance_supplier_account_id": False,
            "default_advance_customer_account_id": False,
        })
        for partner_type in ("supplier", "customer"):
            with self.subTest(partner_type=partner_type):
                form = self._form(partner_type)
                form.partner_id = partner
                with self.assertRaisesRegex(UserError, "Set an advance account"):
                    form.journal_id = self.igtf_journal

    def _regular_payment(self, partner_type, journal, partner=None, company=None):
        """A regular payment, as the register payment wizard creates it."""
        company = company or self.company
        return self.env["account.payment"].with_company(company).create({
            "payment_type": "outbound" if partner_type == "supplier" else "inbound",
            "partner_type": partner_type,
            "partner_id": (partner or self.partner).id,
            "journal_id": journal.id,
            "amount": 100.0,
            "is_advance_payment": False,
        })

    def test_duplicate_on_igtf_journal_is_an_advance(self):
        for partner_type in ("supplier", "customer"):
            with self.subTest(partner_type=partner_type):
                payment = self._regular_payment(partner_type, self.igtf_journal)
                form = Form(payment.copy())
                self.assertTrue(form.is_advance_payment)
                self.assertTrue(form._get_modifier("is_advance_payment", "readonly"))
                duplicate = form.save()
                self.assertEqual(duplicate.destination_account_id, self._expected_account(partner_type))
                duplicate.action_post()
                self.assertEqual(len(duplicate.move_id.line_ids), 2, "An advance carries no IGTF lines")
                self.assertFalse(payment.is_advance_payment, "The original does not change")

    def test_duplicate_that_stays_regular(self):
        partner = self.env["res.partner"].create({
            "name": "TI-17301 Sin cuenta",
            "default_advance_supplier_account_id": False,
            "default_advance_customer_account_id": False,
        })
        other_journal = self._regular_payment("supplier", self.regular_journal)
        duplicate = other_journal.copy()
        self.assertFalse(duplicate.is_advance_payment)
        self.assertEqual(duplicate.destination_account_id, other_journal.destination_account_id)

        self.company.write({
            "advance_supplier_account_id": False,
            "advance_customer_account_id": False,
        })
        for partner_type in ("supplier", "customer"):
            with self.subTest(partner_type=partner_type):
                payment = self._regular_payment(partner_type, self.igtf_journal, partner=partner)
                duplicate = payment.copy()
                self.assertFalse(duplicate.is_advance_payment)
                self.assertEqual(duplicate.destination_account_id, payment.destination_account_id)

    def test_branch_and_independent_company(self):
        branch = self.env["res.company"].create({"name": "TI-17301 Sucursal", "parent_id": self.company.id})
        other = self.env["res.company"].create({"name": "TI-17301 Otra empresa"})
        self.env["account.chart.template"].try_loading("generic_coa", company=other, install_demo=False)
        self.env.user.company_ids |= branch | other
        other_account = self._advance_account(other, "asset_current", "1173002")
        other.advance_supplier_account_id = other_account
        journals = {
            branch: self.igtf_journal,
            other: self._bank_journal(other, "TI303", is_igtf=True),
        }
        expected = {branch: self.supplier_account, other: other_account}
        for company, journal in journals.items():
            with self.subTest(company=company.name):
                form = self._form("supplier", company)
                form.journal_id = journal
                form.partner_id = self.partner
                self.assertTrue(form.is_advance_payment)
                form.amount = 100.0
                payment = form.save()
                self.assertEqual(payment.destination_account_id, expected[company])

                regular = self._regular_payment("supplier", journal, company=company)
                duplicate = regular.copy()
                self.assertTrue(duplicate.is_advance_payment)
                self.assertEqual(duplicate.destination_account_id, expected[company])


@tagged("post_install", "-at_install", "l10n_ve_igtf_advance_payment_igtf_journal")
class TestRegularIgtfPaymentFromInvoice(IGTFTestCommon):
    """The register payment wizard keeps creating regular payments with an IGTF journal."""

    def test_wizard_payment_stays_regular(self):
        invoice = self._create_invoice_usd(1000.0, date=fields.Date.context_today(self.env.user))
        invoice.with_context(move_action_post_alert=True).action_post()
        action = invoice.action_register_payment()
        with Form(self.env["account.payment.register"].with_context(action["context"])) as form:
            form.journal_id = self.bank_journal_usd
        form.record.action_create_payments()
        payment = self.env["account.payment"].search([("invoices_origin_ids", "in", invoice.ids)])
        self.assertEqual(len(payment), 1)
        self.assertFalse(payment.is_advance_payment)
        self.assertNotEqual(payment.destination_account_id, self.advance_cust_acc)
        # Duplicating it from Payments gives an advance, like any new payment with that journal
        payment_form = Form(payment.copy())
        self.assertTrue(payment_form.is_advance_payment)
        duplicate = payment_form.save()
        self.assertEqual(duplicate.destination_account_id, self.advance_cust_acc)
