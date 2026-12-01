from unittest.mock import patch

from odoo.tests import TransactionCase, tagged
from odoo.exceptions import MissingError, ValidationError

from odoo.addons.l10n_ve_contact.models.res_partner import binaural_cne_query


@tagged("res_partner", "bin", "-at_install", "post_install")
class TestResPartner(TransactionCase):
    def setUp(self):
        super().setUp()
        self.company = self.env.ref("base.main_company")
        self.company.write({
            "validate_user_creation_by_company": True,
        })
        self.partner = self.env["res.partner"].create({
            "name": "Test Partner",
            "prefix_vat": "V",
            "vat": "27436422",
            "email": "test@example.com",
            "country_id": self.env.ref("base.ve").id,
        })

    def test_duplicate_vat(self):
        with self.assertRaises(ValidationError):
            self.env["res.partner"].create({
                "name": "Another",
                "prefix_vat": "V",
                "vat": "27436422",
                "email": "other@example.com",
                "country_id": self.env.ref("base.ve").id,
            })

    def test_duplicate_email(self):
        with self.assertRaises(ValidationError):
            self.env["res.partner"].create({
                "name": "Other",
                "prefix_vat": "V",
                "vat": "12345678",
                "email": "test@example.com",
                "country_id": self.env.ref("base.ve").id,
            })

    def test_duplicate_email_in_same_batch(self):
        with self.assertRaises(ValidationError):
            self.env["res.partner"].create([
                {
                    "name": "Batch A",
                    "prefix_vat": "J",
                    "vat": "900000001",
                    "email": "batch@example.com",
                    "country_id": self.env.ref("base.ve").id,
                },
                {
                    "name": "Batch B",
                    "prefix_vat": "J",
                    "vat": "900000002",
                    "email": "batch@example.com",
                    "country_id": self.env.ref("base.ve").id,
                },
            ])

    def test_write_same_email_on_already_duplicated_partners(self):
        other = self.env["res.partner"].create({
            "name": "Shares email",
            "prefix_vat": "J",
            "vat": "900000003",
            "email": "shared@example.com",
            "country_id": self.env.ref("base.ve").id,
        })
        # Data that already came duplicated (e.g. an old import).
        self.env.cr.execute(
            "UPDATE res_partner SET email = %s WHERE id = %s",
            ("shared@example.com", self.partner.id),
        )
        self.partner.invalidate_recordset(["email"])
        self.partner.write({"email": "shared@example.com", "phone": "02125550000"})
        self.assertEqual(self.partner.email, other.email)

    def test_write_new_duplicated_email(self):
        self.env["res.partner"].create({
            "name": "Owner",
            "prefix_vat": "J",
            "vat": "900000004",
            "email": "owner@example.com",
            "country_id": self.env.ref("base.ve").id,
        })
        with self.assertRaises(ValidationError):
            self.partner.write({"email": "owner@example.com"})

    def test_check_vat_invalid_characters(self):
        # The onchange helper, on a record still in the form (not written).
        partner = self.env["res.partner"].new({"prefix_vat": "V", "vat": "12A34"})
        with self.assertRaises(MissingError):
            partner._check_vat()

    def test_write_vat_invalid_characters(self):
        # The format is validated on write too, not only by the onchange helper.
        with self.assertRaises(ValidationError):
            self.partner.vat = "12A34"

    def test_check_vat_valid(self):
        self.partner.vat = "123456"
        # Should not raise
        self.partner._check_vat()

    def _create_partner_transaction(self, partner):
        """Create at least one related transaction for the partner when possible.

        The name immutability constraint checks different models depending on what is
        installed in the database. This helper tries the safest options and returns
        True when a record was created.
        """
        if "sale.order" in self.env.registry.models:
            self.env["sale.order"].create({"partner_id": partner.id})
            return True

        if "purchase.order" in self.env.registry.models:
            self.env["purchase.order"].create({"partner_id": partner.id})
            return True

        return False

    def _create_user(self, login, with_group):
        groups = [
            self.env.ref("base.group_user").id,
            self.env.ref("base.group_partner_manager").id,
        ]
        if with_group:
            groups.append(
                self.env.ref("l10n_ve_contact.group_edit_partner_name_immutable").id
            )
        return self.env["res.users"].create({
            "name": login,
            "login": login,
            "group_ids": [(6, 0, groups)],
        })

    def test_name_change_allowed_without_transactions(self):
        self.company.write({"validate_partner_name_immutable": True})

        self.partner.write({"name": "Renamed Partner"})
        self.assertEqual(self.partner.name, "Renamed Partner")

    def test_name_change_blocked_with_transactions_when_enabled(self):
        self.company.write({"validate_partner_name_immutable": True})

        created = self._create_partner_transaction(self.partner)
        if not created:
            self.skipTest(
                "No transaction model available in this test environment "
                "(sale.order/purchase.order)."
            )

        user = self._create_user("name_blocked", with_group=False)
        with self.assertRaises(ValidationError):
            self.partner.with_user(user).write({"name": "Should Fail"})

    def test_name_change_allowed_with_transactions_when_disabled(self):
        created = self._create_partner_transaction(self.partner)
        if not created:
            self.skipTest(
                "No transaction model available in this test environment "
                "(sale.order/purchase.order)."
            )

        self.company.write({"validate_partner_name_immutable": False})
        self.partner.write({"name": "Allowed Rename"})

        self.assertEqual(self.partner.name, "Allowed Rename")

    def test_name_change_allowed_with_group_when_enabled(self):
        self.company.write({"validate_partner_name_immutable": True})

        created = self._create_partner_transaction(self.partner)
        if not created:
            self.skipTest(
                "No transaction model available in this test environment "
                "(sale.order/purchase.order)."
            )

        user = self._create_user("name_editor", with_group=True)
        self.partner.with_user(user).write({"name": "Renamed By Group"})
        self.assertEqual(self.partner.name, "Renamed By Group")

    # --- VAT: format and duplicates, whatever the entry path -------------------

    def _vals(self, **kw):
        vals = {"name": "VAT Guard", "country_id": self.env.ref("base.ve").id}
        vals.update(kw)
        return vals

    def test_create_duplicate_vat_without_prefix(self):
        """prefix_vat missing in the payload (RPC, import) takes its default."""
        with self.assertRaises(ValidationError):
            self.env["res.partner"].create(self._vals(vat="27436422"))

    def test_write_only_vat_duplicate(self):
        other = self.env["res.partner"].create(
            self._vals(prefix_vat="V", vat="55555555")
        )
        with self.assertRaises(ValidationError):
            other.write({"vat": "27436422"})

    def test_write_only_prefix_duplicate(self):
        other = self.env["res.partner"].create(
            self._vals(prefix_vat="J", vat="27436422")
        )
        with self.assertRaises(ValidationError):
            other.write({"prefix_vat": "V"})

    def test_same_number_other_prefix_allowed(self):
        other = self.env["res.partner"].create(
            self._vals(prefix_vat="J", vat="27436422")
        )
        self.assertTrue(other.id)

    def test_duplicate_vat_in_same_batch(self):
        with self.assertRaises(ValidationError):
            self.env["res.partner"].create([
                self._vals(name="Row 1", prefix_vat="V", vat="66666666"),
                self._vals(name="Row 2", prefix_vat="V", vat="66666666"),
            ])

    def test_write_same_vat_on_already_duplicated_partners(self):
        """Old duplicated data must not block a write that doesn't change the VAT."""
        other = self.env["res.partner"].create(
            self._vals(prefix_vat="V", vat="77777777")
        )
        self.env.cr.execute(
            "UPDATE res_partner SET vat = %s WHERE id = %s",
            ("27436422", other.id),
        )
        other.invalidate_recordset(["vat"])
        other.write({"vat": "27436422", "prefix_vat": "V", "phone": "02125550000"})
        self.assertEqual(other.vat, self.partner.vat)

    def test_create_invalid_vat_characters(self):
        for vat in ("12AB", "12.345.678", "12-345", "12 345"):
            with self.subTest(vat=vat):
                with self.assertRaises(ValidationError):
                    self.env["res.partner"].create(
                        self._vals(prefix_vat="V", vat=vat)
                    )

    def test_passport_accepts_letters(self):
        partner = self.env["res.partner"].create(
            self._vals(prefix_vat="P", vat="AB1234567")
        )
        self.assertEqual(partner.vat, "AB1234567")
        with self.assertRaises(ValidationError):
            partner.write({"vat": "AB-1234567"})

    # --- Archived contacts and email: same rules as the VAT ---------------------

    def test_vat_archived_partner_still_blocks(self):
        archived = self.env["res.partner"].create(
            self._vals(prefix_vat="V", vat="88888881")
        )
        archived.write({"active": False})
        with self.assertRaises(ValidationError):
            self.env["res.partner"].create(self._vals(prefix_vat="V", vat="88888881"))

    def test_vat_unarchive_duplicate_blocked(self):
        archived = self.env["res.partner"].create(
            self._vals(prefix_vat="V", vat="88888882")
        )
        archived.write({"active": False})
        # A duplicate that came in some other way (old data).
        other = self.env["res.partner"].create(
            self._vals(prefix_vat="V", vat="88888883")
        )
        self.env.cr.execute(
            "UPDATE res_partner SET vat = %s WHERE id = %s", ("88888882", other.id)
        )
        other.invalidate_recordset(["vat"])
        with self.assertRaises(ValidationError):
            archived.write({"active": True})

    def test_email_of_archived_partner_allowed(self):
        """Odoo creates partners for an address looking only at the active ones
        (incoming mail, new users, portal sign-up): an archived one doesn't
        block them. Un-archiving it is what is blocked then."""
        archived = self.env["res.partner"].create(
            self._vals(name="Archived", email="archived@example.com")
        )
        archived.write({"active": False})
        again = self.env["res.partner"].create(
            self._vals(name="Again", email="archived@example.com")
        )
        self.assertTrue(again.id)
        with self.assertRaisesRegex(ValidationError, "same email"):
            archived.write({"active": True})

    def test_incoming_mail_from_archived_partner(self):
        archived = self.env["res.partner"].create(
            self._vals(name="Archived", email="sender@example.com")
        )
        archived.write({"active": False})
        partners = self.env["res.partner"]._find_or_create_from_emails(
            ["Sender <SENDER@example.com>"]
        )
        self.assertTrue(partners[0])
        self.assertNotEqual(partners[0], archived)

    def test_email_case_insensitive(self):
        with self.assertRaises(ValidationError):
            self.env["res.partner"].create(
                self._vals(name="Upper", email="TEST@Example.COM")
            )

    def test_email_underscore_is_not_a_wildcard(self):
        self.env["res.partner"].create(self._vals(name="A", email="a_b@example.com"))
        other = self.env["res.partner"].create(
            self._vals(name="B", email="axb@example.com")
        )
        self.assertTrue(other.id)

    def test_email_type_change_to_contact_blocked(self):
        address = self.env["res.partner"].create(
            self._vals(name="Address", type="invoice", email="test@example.com")
        )
        with self.assertRaises(ValidationError):
            address.write({"type": "contact"})

    def test_email_unarchive_duplicate_blocked(self):
        archived = self.env["res.partner"].create(
            self._vals(name="Archived", email="old@example.com")
        )
        archived.write({"active": False})
        other = self.env["res.partner"].create(
            self._vals(name="Other", email="other@example.com")
        )
        # Data that came duplicated (the ORM keeps email_normalized in sync).
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE res_partner SET email = %s, email_normalized = %s WHERE id = %s",
            ("old@example.com", "old@example.com", other.id),
        )
        other.invalidate_recordset(["email", "email_normalized"])
        with self.assertRaisesRegex(ValidationError, "same email"):
            archived.write({"active": True})

    # --- Passports: letters are not case sensitive ------------------------------

    def test_passport_case_insensitive_create(self):
        self.env["res.partner"].create(self._vals(prefix_vat="P", vat="AB1234567"))
        for vat in ("ab1234567", "aB1234567"):
            with self.subTest(vat=vat):
                with self.assertRaises(ValidationError):
                    self.env["res.partner"].create(
                        self._vals(prefix_vat="P", vat=vat)
                    )

    def test_passport_case_insensitive_write(self):
        self.env["res.partner"].create(self._vals(prefix_vat="P", vat="CD7654321"))
        other = self.env["res.partner"].create(
            self._vals(prefix_vat="P", vat="EF1111111")
        )
        with self.assertRaises(ValidationError):
            other.write({"vat": "cd7654321"})

    def test_passport_case_insensitive_batch(self):
        with self.assertRaises(ValidationError):
            self.env["res.partner"].create([
                self._vals(name="Row 1", prefix_vat="P", vat="GH9999999"),
                self._vals(name="Row 2", prefix_vat="P", vat="gh9999999"),
            ])

    def test_passport_other_letters_allowed(self):
        """Same digits with other letters is another passport."""
        self.env["res.partner"].create(self._vals(prefix_vat="P", vat="IJ5555555"))
        other = self.env["res.partner"].create(
            self._vals(prefix_vat="P", vat="KL5555555")
        )
        self.assertTrue(other.id)

    # --- Contacts and addresses carry the CI/RIF of their parent ----------------

    def test_child_contacts_share_parent_vat(self):
        """Odoo copies the VAT of the parent to its contacts: not a duplicate."""
        person = self.env["res.partner"].create(
            self._vals(name="Person", prefix_vat="V", vat="30111222")
        )
        address = self.env["res.partner"].create(
            {"name": "Invoice address", "type": "invoice", "parent_id": person.id}
        )
        company = self.env["res.partner"].create(
            self._vals(name="Company", is_company=True, prefix_vat="J", vat="30111333")
        )
        contacts = self.env["res.partner"].create([
            {"name": "Contact 1", "parent_id": company.id},
            {"name": "Contact 2", "parent_id": company.id},
        ])
        self.assertEqual(address.vat, person.vat)
        self.assertEqual(set(contacts.mapped("vat")), {company.vat})

    def test_change_vat_of_company_with_contacts(self):
        company = self.env["res.partner"].create(
            self._vals(name="Company", is_company=True, prefix_vat="J", vat="30111444")
        )
        contacts = self.env["res.partner"].create([
            {"name": "Contact 1", "parent_id": company.id},
            {"name": "Contact 2", "parent_id": company.id},
        ])
        company.write({"vat": "30111445"})
        self.assertEqual(set(contacts.mapped("vat")), {"30111445"})

    def test_same_number_as_company_contacts_other_prefix_allowed(self):
        """The contacts of a J company keep the default prefix V: no V owner."""
        company = self.env["res.partner"].create(
            self._vals(name="Company", is_company=True, prefix_vat="J", vat="30111555")
        )
        self.env["res.partner"].create({"name": "Contact", "parent_id": company.id})
        person = self.env["res.partner"].create(
            self._vals(name="Person", prefix_vat="V", vat="30111555")
        )
        self.assertTrue(person.id)

    def test_detached_contact_checked_as_owner(self):
        """Detached from its parent, the copied CI/RIF becomes its own."""
        person = self.env["res.partner"].create(
            self._vals(name="Person", prefix_vat="V", vat="30111666")
        )
        address = self.env["res.partner"].create(
            {"name": "Address", "type": "invoice", "parent_id": person.id}
        )
        with self.assertRaises(ValidationError):
            address.write({"parent_id": False})

    def test_branch_company_shares_main_rif(self):
        """Odoo branches share the RIF of the main company (books by RIF)."""
        # Global check: the company partners have no company_id, so the check
        # by company would not see the main one anyway.
        self.company.write({
            "validate_user_creation_by_company": False,
            "vat": "085025545",
        })
        branch = self.env["res.company"].create({
            "name": "Branch",
            "parent_id": self.company.id,
            "vat": "085025545",
        })
        self.assertEqual(branch.vat, self.company.vat)

    # --- Format: only the Venezuelan CI/RIF, only a new one --------------------

    def test_foreign_partner_vat_keeps_its_format(self):
        partner = self.env["res.partner"].create({
            "name": "Foreign supplier",
            "vat": "ESA12345674",
            "country_id": self.env.ref("base.es").id,
        })
        self.assertEqual(partner.vat, "ESA12345674")

    def test_unarchive_old_vat_format_allowed(self):
        """An old CI/RIF with separators doesn't block un-archiving."""
        partner = self.env["res.partner"].create(
            self._vals(prefix_vat="J", vat="30111777")
        )
        self.env.cr.execute(
            "UPDATE res_partner SET vat = %s, active = false WHERE id = %s",
            ("J-30111777-1", partner.id),
        )
        partner.invalidate_recordset(["vat", "active"])
        partner.write({"active": True})
        self.assertTrue(partner.active)

    def test_internal_process_skips_entry_check(self):
        """sudo() + skip_vat_unique_check: CI derived or shared by design."""
        self.partner.sudo().with_context(skip_vat_unique_check=True).write(
            {"vat": "27436422H1"}
        )
        self.assertEqual(self.partner.vat, "27436422H1")
        beneficiary = self.env["res.partner"].create(
            self._vals(name="Beneficiary", prefix_vat="V", vat="30111901")
        )
        beneficiary.sudo().with_context(skip_vat_unique_check=True).write(
            {"vat": "27436422H1"}
        )
        self.assertEqual(beneficiary.vat, self.partner.vat)

    def test_context_key_alone_does_not_skip(self):
        user = self._create_user("vat_guard_user", with_group=False)
        other = self.env["res.partner"].create(
            self._vals(name="Other", prefix_vat="V", vat="30111902")
        )
        as_user = other.with_user(user).with_context(skip_vat_unique_check=True)
        with self.assertRaisesRegex(ValidationError, "only accepts numbers"):
            as_user.write({"vat": "27436422H1"})
        with self.assertRaisesRegex(ValidationError, "same VAT"):
            as_user.write({"vat": "27436422"})

    # --- Import and CNE lookup ---------------------------------------------------

    def test_import_repeated_vat_creates_nothing(self):
        result = self.env["res.partner"].load(
            ["name", "vat"], [["Row 1", "30111888"], ["Row 2", "30111888"]]
        )
        self.assertFalse(result["ids"])
        self.assertIn("same VAT", result["messages"][0]["message"])
        self.assertFalse(
            self.env["res.partner"].search_count([("vat", "=", "30111888")])
        )

    def test_email_checked_when_cne_lookup_fails(self):
        """The CNE lookup without answer used to skip the email check."""
        with patch.object(
            binaural_cne_query, "get_default_name_by_vat", return_value=(False, False)
        ), self.assertRaisesRegex(ValidationError, "same email"):
            self.env["res.partner"].create({
                "prefix_vat": "V",
                "vat": "30111999",
                "email": "test@example.com",
            })


    # --- Other entry paths -------------------------------------------------------

    def test_copy_partner_with_vat(self):
        """The "Duplicate" button copies the CI/RIF."""
        partner = self.env["res.partner"].create(
            self._vals(prefix_vat="V", vat="30111903")
        )
        with self.assertRaisesRegex(ValidationError, "same VAT"):
            partner.copy()

    def test_email_case_in_same_batch(self):
        with self.assertRaisesRegex(ValidationError, "same email"):
            self.env["res.partner"].create([
                self._vals(name="Row 1", email="DUP@EXAMPLE.COM"),
                self._vals(name="Row 2", email="dup@example.com"),
            ])

    def test_create_company_moves_vat_with_prefix(self):
        """The "Create company" button moves the CI/RIF of the contact."""
        self.env["res.partner"].create(
            self._vals(name="Person", prefix_vat="V", vat="311222333")
        )
        contact = self.env["res.partner"].create(
            self._vals(
                name="Buyer", prefix_vat="J", vat="311222333", company_name="ACME VE"
            )
        )
        contact.create_company()
        company = contact.parent_id
        self.assertTrue(company.is_company)
        self.assertEqual(
            (company.prefix_vat, company.vat), ("J", "311222333")
        )
        self.assertEqual(contact.vat, "311222333")

    def test_country_change_checks_format(self):
        partner = self.env["res.partner"].create({
            "name": "Was foreign",
            "vat": "12.345.678",
            "country_id": self.env.ref("base.es").id,
        })
        with self.assertRaisesRegex(ValidationError, "only accepts numbers"):
            partner.write({"country_id": self.env.ref("base.ve").id})

    def test_branch_from_branches_action_has_no_parent_partner(self):
        """The default_parent_id of the "Branches" action is a company."""
        branch = self.env["res.company"].with_context(
            default_parent_id=self.company.id
        ).create({"name": "Branch from action"})
        self.assertEqual(branch.parent_id, self.company)
        self.assertFalse(branch.partner_id.parent_id)
