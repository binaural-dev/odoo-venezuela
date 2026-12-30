"""TI-16672: the advance account of a payment belongs to the payment's company.

The partner's advance accounts are company dependent: each company keeps its own account
per partner, so a contact shared between companies of a group can have a custom account in
each one. A company without a value takes its parent's (a branch uses its parent's account),
and an account that is not valid for the payment's company is never used: the company's
advance account is.
"""
from psycopg2.extras import Json

from odoo.exceptions import UserError
from odoo.tests import Form, TransactionCase, new_test_user, tagged

from odoo.addons.l10n_ve_igtf.models.res_partner import convert_advance_accounts_to_company_dependent


@tagged("post_install", "-at_install", "l10n_ve_igtf_advance_account_per_company")
class TestAdvanceAccountPerCompany(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.parent = cls.env.company
        cls.other = cls.env["res.company"].create({"name": "TI-16672 Otra empresa"})
        cls.env["account.chart.template"].try_loading(
            "generic_coa", company=cls.other, install_demo=False,
        )
        cls.branch = cls.env["res.company"].create({
            "name": "TI-16672 Sucursal",
            "parent_id": cls.parent.id,
        })
        cls.env.user.company_ids |= cls.other | cls.branch

        cls.parent_supplier = cls._advance_account(cls.parent, "asset_current", "1162001")
        cls.parent_customer = cls._advance_account(cls.parent, "liability_current", "2162001")
        cls.other_supplier = cls._advance_account(cls.other, "asset_current", "1162002")
        cls.other_customer = cls._advance_account(cls.other, "liability_current", "2162002")
        cls.parent.write({
            "advance_supplier_account_id": cls.parent_supplier.id,
            "advance_customer_account_id": cls.parent_customer.id,
        })
        cls.other.write({
            "advance_supplier_account_id": cls.other_supplier.id,
            "advance_customer_account_id": cls.other_customer.id,
        })
        # Contact shared between companies, with the parent company's accounts stored for it.
        cls.partner = cls.env["res.partner"].create({
            "name": "TI-16672 Contacto del grupo",
            "company_id": False,
            "default_advance_supplier_account_id": cls.parent_supplier.id,
            "default_advance_customer_account_id": cls.parent_customer.id,
        })

    @classmethod
    def _advance_account(cls, company, account_type, code):
        return cls.env["account.account"].with_company(company).create({
            "name": f"Anticipo {code}",
            "code": code,
            "account_type": account_type,
            "reconcile": True,
            "is_advance_account": True,
            "company_ids": [(6, 0, company.ids)],
        })

    def _advance_payment_form(self, company, partner_type):
        Payment = self.env["account.payment"].with_company(company).with_context(
            allowed_company_ids=company.ids,
            default_payment_type="outbound" if partner_type == "supplier" else "inbound",
            default_partner_type=partner_type,
        )
        form = Form(Payment)
        form.journal_id = self.env["account.journal"].search([
            ("company_id", "=", company.id), ("type", "=", "bank"),
        ], limit=1)
        form.partner_id = self.partner
        form.is_advance_payment = True
        form.amount = 100.0
        return form

    def test_supplier_advance_from_other_company_takes_its_own_account(self):
        form = self._advance_payment_form(self.other, "supplier")
        self.assertEqual(form.destination_account_id, self.other_supplier)
        payment = form.save()
        self.assertEqual(payment.company_id, self.other)
        self.assertEqual(payment.destination_account_id, self.other_supplier)

    def test_customer_advance_from_other_company_takes_its_own_account(self):
        form = self._advance_payment_form(self.other, "customer")
        self.assertEqual(form.destination_account_id, self.other_customer)
        payment = form.save()
        self.assertEqual(payment.destination_account_id, self.other_customer)

    def test_advance_from_the_account_company_keeps_the_partner_account(self):
        form = self._advance_payment_form(self.parent, "supplier")
        self.assertEqual(form.destination_account_id, self.parent_supplier)

    def test_branch_uses_the_parent_account(self):
        self.assertEqual(
            self.partner._get_advance_account(False, self.branch), self.parent_supplier,
        )
        self.assertEqual(
            self.partner._get_advance_account(True, self.branch), self.parent_customer,
        )

    def test_partner_account_valid_for_the_company_is_kept(self):
        own = self._advance_account(self.other, "asset_current", "1162003")
        self.partner.with_company(self.other).default_advance_supplier_account_id = own
        self.assertEqual(self.partner._get_advance_account(False, self.other), own)

    def test_custom_partner_account_of_the_company_is_used_by_the_payment(self):
        """Each partner may keep its own advance accounts, other than the company's:
        the advance goes to the partner's account of the payment's company."""
        custom_supplier = self._advance_account(self.other, "asset_current", "1162004")
        custom_customer = self._advance_account(self.other, "liability_current", "2162004")
        self.partner.with_company(self.other).write({
            "default_advance_supplier_account_id": custom_supplier.id,
            "default_advance_customer_account_id": custom_customer.id,
        })
        supplier = self._advance_payment_form(self.other, "supplier").save()
        customer = self._advance_payment_form(self.other, "customer").save()
        self.assertEqual(supplier.destination_account_id, custom_supplier)
        self.assertEqual(customer.destination_account_id, custom_customer)
        self.assertNotEqual(custom_supplier, self.other.advance_supplier_account_id)
        self.assertNotEqual(custom_customer, self.other.advance_customer_account_id)

    def test_shared_partner_has_a_custom_account_in_each_company(self):
        """The same shared contact keeps a different custom account in each company:
        setting the one of a company does not change the one of the other."""
        custom_parent = self._advance_account(self.parent, "asset_current", "1162005")
        custom_other = self._advance_account(self.other, "asset_current", "1162006")
        self.partner.with_company(self.parent).default_advance_supplier_account_id = custom_parent
        self.partner.with_company(self.other).default_advance_supplier_account_id = custom_other

        self.assertEqual(
            self.partner.with_company(self.parent).default_advance_supplier_account_id, custom_parent,
        )
        self.assertEqual(
            self.partner.with_company(self.other).default_advance_supplier_account_id, custom_other,
        )
        self.assertEqual(
            self._advance_payment_form(self.parent, "supplier").save().destination_account_id,
            custom_parent,
        )
        self.assertEqual(
            self._advance_payment_form(self.other, "supplier").save().destination_account_id,
            custom_other,
        )
        # The branch takes its parent's custom account.
        self.assertEqual(self.partner._get_advance_account(False, self.branch), custom_parent)

    def test_partner_without_account_takes_the_company_account(self):
        self.partner.with_company(self.other).write({
            "default_advance_supplier_account_id": False,
            "default_advance_customer_account_id": False,
        })
        self.assertEqual(self.partner._get_advance_account(False, self.other), self.other_supplier)
        self.assertEqual(self.partner._get_advance_account(True, self.other), self.other_customer)
        # Without the partner's account, the IGTF does not apply (empty partner lookup).
        self.assertFalse(self.partner._get_partner_advance_account(False, self.other))

    def test_another_company_account_stored_is_ignored(self):
        """An account of another company stored for a company (e.g. typed by hand before the
        fields were company dependent) is not used: the company's account is."""
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE res_partner SET default_advance_supplier_account_id ="
            " default_advance_supplier_account_id || %s WHERE id = %s",
            [Json({str(self.other.id): self.parent_supplier.id}), self.partner.id],
        )
        self.env.invalidate_all()
        self.assertEqual(
            self.partner.with_company(self.other).default_advance_supplier_account_id,
            self.parent_supplier,
        )
        self.assertEqual(self.partner._get_advance_account(False, self.other), self.other_supplier)

    def test_account_of_another_company_cannot_be_set(self):
        """The field checks the company (check_company): in a company, only an account of that
        company or of one of its parents can be chosen."""
        with self.assertRaises(UserError):
            self.partner.with_company(self.other).default_advance_supplier_account_id = (
                self.parent_supplier
            )
        # The branch may choose its parent's account.
        self.partner.with_company(self.branch).default_advance_supplier_account_id = (
            self.parent_supplier
        )

    def test_branch_only_user_reads_the_parent_account(self):
        """A user with access to the branch only: the branch has no account of its own for the
        partner and uses its parent's, read without access to the parent."""
        user = new_test_user(
            self.env, login="ti16672_branch", groups="base.group_user,account.group_account_invoice",
            company_id=self.branch.id, company_ids=[(6, 0, self.branch.ids)],
        )
        partner = self.env["res.partner"].with_user(user).with_context(
            allowed_company_ids=self.branch.ids,
        ).browse(self._new_partner().id)
        self.assertFalse(partner.sudo().default_advance_supplier_account_id)
        self.assertEqual(partner._get_advance_account(False, self.branch), self.parent_supplier)
        self.assertEqual(partner._get_advance_account(True, self.branch), self.parent_customer)
        self.assertEqual(
            partner._get_advance_account(False, self.branch).env.user, user,
        )
        self.branch.taxpayer_type = "special"
        self.assertTrue(partner._check_igtf_apply_improved("out_invoice"))

    def test_partner_form_does_not_require_the_account(self):
        """The account may be empty in a company (a branch, or a company without advance
        accounts): the partner form must not require it, or no other change could be saved."""
        partner = self._new_partner()
        form = Form(partner.with_company(self.branch))
        self.assertFalse(form.default_advance_supplier_account_id)
        for fname in ("default_advance_supplier_account_id", "default_advance_customer_account_id"):
            self.assertEqual(form._view["modifiers"][fname]["required"], "False")

    def _back_to_integer_column(self, fname, account):
        """Leave `fname` as before TI-16672: an integer column with `account` for the partner."""
        self.env.flush_all()
        self.env.cr.execute(
            f"ALTER TABLE res_partner ALTER COLUMN {fname} TYPE int4 USING NULL"
        )
        self.env.cr.execute(
            f"UPDATE res_partner SET {fname} = %s WHERE id = %s", [account.id, self.partner.id],
        )

    def _column_type(self, fname):
        self.env.cr.execute(
            "SELECT udt_name FROM information_schema.columns"
            " WHERE table_name = 'res_partner' AND column_name = %s",
            [fname],
        )
        return self.env.cr.fetchone()[0]

    def _stored_value(self, fname):
        self.env.cr.execute(f"SELECT {fname} FROM res_partner WHERE id = %s", [self.partner.id])
        return self.env.cr.fetchone()[0]

    def test_auto_init_converts_an_integer_column(self):
        """Staging: a database with the integer column failed loading the registry (the ORM
        cannot cast integer to jsonb). _auto_init converts the column first."""
        fname = "default_advance_supplier_account_id"
        self._back_to_integer_column(fname, self.parent_supplier)

        # The path of a module update: the registry initializes res.partner (its _auto_init).
        self.registry.init_models(self.env.cr, ["res.partner"], {"module": "l10n_ve_igtf"})

        self.assertEqual(self._column_type(fname), "jsonb")
        value = self._stored_value(fname)
        # The partner's account where it is valid (the company and its branch); the company's
        # advance account where it is not.
        self.assertEqual(value[str(self.parent.id)], self.parent_supplier.id)
        self.assertEqual(value[str(self.branch.id)], self.parent_supplier.id)
        self.assertEqual(value[str(self.other.id)], self.other_supplier.id)
        self.env.invalidate_all()
        self.assertEqual(self.partner._get_advance_account(False, self.other), self.other_supplier)
        self.assertEqual(self.partner._get_advance_account(False, self.parent), self.parent_supplier)

    def test_conversion_leaves_a_jsonb_column_as_it_is(self):
        """_auto_init runs on every update: on a converted column it changes nothing."""
        fname = "default_advance_customer_account_id"
        self.env.flush_all()
        before = self._stored_value(fname)

        convert_advance_accounts_to_company_dependent(self.env.cr)

        self.assertEqual(self._column_type(fname), "jsonb")
        self.assertEqual(self._stored_value(fname), before)

    # -- new partners --------------------------------------------------------

    def _new_partner(self, **vals):
        return self.env["res.partner"].with_company(self.parent).create({
            "name": "TI-16672 Contacto nuevo",
            "company_id": False,
            **vals,
        })

    def _stored(self, partner, fname):
        self.env.flush_all()
        self.env.cr.execute(f"SELECT {fname} FROM res_partner WHERE id = %s", [partner.id])
        return self.env.cr.fetchone()[0] or {}

    def test_new_shared_partner_gets_the_account_of_each_company(self):
        """A contact created in one company and used from another has that company's account
        there, so the IGTF still applies, as when the account was the same for all."""
        self.other.taxpayer_type = "special"
        partner = self._new_partner(taxpayer_type="special")
        in_other = partner.with_company(self.other)
        self.assertEqual(
            partner.with_company(self.parent).default_advance_supplier_account_id,
            self.parent_supplier,
        )
        self.assertEqual(in_other.default_advance_supplier_account_id, self.other_supplier)
        self.assertEqual(in_other.default_advance_customer_account_id, self.other_customer)
        self.assertTrue(in_other._check_igtf_apply_improved("out_invoice"))
        self.assertTrue(in_other._check_igtf_apply_improved("in_invoice"))
        # The branch has no accounts of its own: it uses its parent's.
        self.assertEqual(
            partner._get_partner_advance_account(False, self.branch), self.parent_supplier,
        )

    def test_new_partner_account_given_is_kept_where_valid(self):
        partner = self._new_partner(default_advance_supplier_account_id=self.parent_supplier.id)
        self.assertEqual(
            partner.with_company(self.parent).default_advance_supplier_account_id,
            self.parent_supplier,
        )
        # Not valid for the other company: that company's account.
        self.assertEqual(
            partner.with_company(self.other).default_advance_supplier_account_id,
            self.other_supplier,
        )

    def test_new_partner_created_without_account_has_none_anywhere(self):
        """Created with the accounts empty, the contact stays out of the IGTF everywhere."""
        self.other.taxpayer_type = "special"
        partner = self._new_partner(
            taxpayer_type="special",
            default_advance_customer_account_id=False,
            default_advance_supplier_account_id=False,
        )
        in_other = partner.with_company(self.other)
        self.assertFalse(in_other.default_advance_supplier_account_id)
        self.assertFalse(in_other._check_igtf_apply_improved("in_invoice"))
        self.assertFalse(in_other._check_igtf_apply_improved("out_invoice"))

    def test_new_partner_of_a_company_is_not_filled_in_other_companies(self):
        partner = self._new_partner(company_id=self.parent.id)
        stored = self._stored(partner, "default_advance_supplier_account_id")
        self.assertEqual(stored.get(str(self.parent.id)), self.parent_supplier.id)
        self.assertNotIn(str(self.other.id), stored)
