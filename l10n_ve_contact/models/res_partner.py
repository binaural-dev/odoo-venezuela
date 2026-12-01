import logging
import re
from collections import Counter
from odoo import models, fields, api, _
from odoo.exceptions import MissingError, ValidationError
from odoo.tools import email_normalize
from odoo.tools.sql import escape_psql
from ...tools import binaural_cne_query

_logger = logging.getLogger(__name__)


class ResPartner(models.Model):
    _inherit = "res.partner"

    name = fields.Char(tracking=True)

    mobile = fields.Char(tracking=True)

    property_supplier_payment_term_id = fields.Many2one(tracking=True)

    property_payment_term_id = fields.Many2one(tracking=True)

    property_product_pricelist = fields.Many2one(tracking=True)

    property_account_position_id = fields.Many2one(tracking=True)

    street = fields.Char(tracking=True)

    street2 = fields.Char(tracking=True)

    country_id = fields.Many2one(tracking=True, default= lambda self: self.env.ref("base.ve"))

    state_id = fields.Many2one(tracking=True)

    city_id = fields.Many2one(tracking=True)

    municipality = fields.Many2one(tracking=True)

    parish_id = fields.Many2one(tracking=True)

    zip = fields.Char(tracking=True)

    def _default_company_id(self):
        company_id = self.env.company.id
        return company_id

    prefix_vat = fields.Selection(
        [
            ("V", "V"),
            ("E", "E"),
            ("J", "J"),
            ("G", "G"),
            ("P", "P"),
            ("C", "C"),
        ],
        string="Prefix VAT",
        default="V",
        help="Prefix of the VAT number",
        tracking=True,
    )

    @api.constrains("name")
    def _check_name_immutable(self):
        if not self.env.company.validate_partner_name_immutable:
            return

        if self.env.user.has_group(
            "l10n_ve_contact.group_edit_partner_name_immutable"
        ):
            return

        model_checks = {
            "sale.order": [("partner_id", "=", "id")],
            "purchase.order": [("partner_id", "=", "id")],
            "account.move": [
                ("partner_id", "=", "id"),
                ("move_type", "in", ["out_invoice", "in_invoice"]),
            ],
            "account.move.line": [("partner_id", "=", "id")],
        }

        for partner in self:
            for model, domain in model_checks.items():
                if model not in self.env.registry.models:
                    continue
                # Replace 'id' placeholder with actual partner.id
                resolved_domain = [
                    (field, op, partner.id if val == "id" else val)
                    for field, op, val in domain
                ]
                if self.env[model].search_count(resolved_domain) > 0:
                    raise ValidationError(
                        _(
                            "You cannot modify the name of a contact with associated "
                            "transactions."
                        )
                    )

    def check_duplicate_vat(self, prefix_vat, vat, company_id=None):
        error_message = ""
        # Passports (prefix P) are the only VAT with letters: AB123 and ab123 are the
        # same document. The other prefixes are digits, so they keep the exact match.
        vat_domain = (
            ("vat", "=ilike", escape_psql(vat))
            if prefix_vat == "P" and vat
            else ("vat", "=", vat)
        )
        domain = [
            ("prefix_vat", "=", prefix_vat),
            vat_domain,
            ("id", "!=", self.id if self else False),
            # Only the contacts that hold their own CI/RIF (see _vat_owners):
            # the contacts and addresses of a company carry a copy of its VAT,
            # with the default prefix, and that copy is not a second document.
            "|",
            ("parent_id", "=", False),
            ("is_company", "=", True),
        ]

        if prefix_vat and vat:
            if self.env.company.validate_user_creation_by_company:
                domain.extend(
                    [
                        ("company_id", "=", company_id or self.env.company.id),
                    ]
                )
                error_message = _(
                    "There is already a partner with the same VAT number for this company."
                )
            elif self.env.company.validate_user_creation_general:
                error_message = _(
                    "A partner with the same VAT number already exists for this company."
                )
            else:
                error_message = _(
                    "There is already a partner with the same VAT number for this company."
                )
            # Archived contacts count too: otherwise a VAT is free again as soon as its
            # owner is archived, and un-archiving would bring back a duplicate.
            existing_partner = (
                self.env["res.partner"]
                .with_context(active_test=False)
                .search(domain)
            )
            if existing_partner:
                raise ValidationError(error_message)

    def check_duplicate_email(self, email, company_id=None):
        if email:
            # Compared by the normalized address (lower case, without the name
            # of "Name <a@b.com>"), which is indexed. Archived partners don't
            # count here: Odoo creates partners on its own for an address
            # (incoming mail, new users, portal sign-up) looking only at the
            # active ones, and those flows would fail. Un-archiving a
            # duplicate is checked in write().
            normalized = email_normalize(email)
            email_domain = (
                ("email_normalized", "=", normalized)
                if normalized
                else ("email", "=ilike", escape_psql(email))
            )
            domain = [
                email_domain,
                ("id", "!=", self.id if self else False),
            ]

            if self.env.company.validate_user_creation_by_company:
                domain.extend(
                    [
                        ("company_id", "=", company_id or self.env.company.id),
                    ]
                )
                error_message = _(
                    "A partner with the same email address already exists for this company."
                )
            elif self.env.company.validate_user_creation_general:
                error_message = _(
                    "A partner with the same email already exists.")
            else:
                error_message = _(
                    "A partner with the same email address already exists for this company."
                )

            existing_partner = self.env["res.partner"].search(domain, limit=1)
            if existing_partner:
                raise ValidationError(error_message)

    company_id = fields.Many2one(
        default=_default_company_id,
    )

    @api.model_create_multi
    def create(self, vals_list):
        """This function assign the name of the person by the vat number and the prefix of the vat number
        calling the function get_default_name_by_vat from binaural_cne_query before create the partner

        Args:
            prefix_vat (string): prefix of the vat number (V)
            vat (string): vat number of the person, this number is unique in Venezuela

        Raises:
            UserError: Error to connect with CNE, please check your internet connection or try again later

        """
        new_company_prefix = self.env.context.get("l10n_ve_new_company_prefix_vat")
        for vals in vals_list:
            if new_company_prefix and vals.get("is_company"):
                # The company that create_company() makes for a contact: it
                # gets the CI/RIF once the contact is its child (see there).
                vals.pop("vat", None)
                vals.setdefault("prefix_vat", new_company_prefix)
            # Before the CNE lookup: its "continue" (CNE not reachable) used to
            # skip this check, and the contact came in with a repeated email.
            if "email" in vals and vals.get("type", "contact") == "contact":
                self.check_duplicate_email(
                    vals.get("email"), company_id=vals.get("company_id")
                )
            if vals.get("vat") and not vals.get("name", False):
                prefix_vat = vals.get("prefix_vat")
                name = vals.get("name")
                vat = vals.get("vat")
                if prefix_vat == "V" and not name and prefix_vat in ["V", "E"]:
                    name, flag = binaural_cne_query.get_default_name_by_vat(
                        self, prefix_vat, vat
                    )
                    if not flag:
                        continue
                    vals["name"] = name
        partners = super(ResPartner, self).create(vals_list)
        # The VAT is validated once created, whatever the entry path (form, RPC,
        # import, copy) and whether or not the payload carries prefix_vat: the
        # prefix then takes its default value. Created already, the contacts of
        # the same batch can see each other, so a repeated VAT in a file is caught.
        partners._check_vat_entry()
        # The check above only sees partners already in the database, so two
        # contacts of the same batch (an import) with the same email let each
        # other in. Once created they can see each other. Only contacts are
        # counted: an address of the batch sharing a contact's email doesn't
        # trigger the check.
        contacts = partners.filtered(
            lambda partner: partner.type == "contact" and partner.email
        )
        batch_emails = Counter(self._email_key(partner) for partner in contacts)
        for partner in contacts:
            if batch_emails[self._email_key(partner)] > 1:
                partner.check_duplicate_email(
                    partner.email, company_id=partner.company_id.id
                )
        return partners

    @api.model
    def _email_key(self, partner):
        """The address of the partner as check_duplicate_email compares it."""
        return partner.email_normalized or partner.email.strip().lower()

    def write(self, vals):
        # Only the contacts whose email really changes are checked: writing back
        # the email a contact already has (e.g. a form, an import or any process
        # that sends every field) must not fail because another partner shares it.
        email_changed = self.browse()
        if "email" in vals:
            email_changed = self.filtered(lambda partner: partner.email != vals["email"])
        # Same rule for the CI/RIF: only the contacts whose prefix or number
        # really changes, so writing back the CI/RIF a contact already has (an
        # old duplicate) doesn't fail. They are checked with their final
        # values, not the payload's: writing only vat or only prefix_vat counts.
        # A new country counts too, since the format depends on it.
        vat_changed = self.browse()
        if {"vat", "prefix_vat", "country_id"} & vals.keys():
            vat_changed = self.filtered(
                lambda partner: ("vat" in vals and partner.vat != vals["vat"])
                or ("prefix_vat" in vals and partner.prefix_vat != vals["prefix_vat"])
                or (
                    "country_id" in vals
                    and partner.country_id.id != (vals["country_id"] or False)
                )
            )
        # A contact also enters the checks without a new email or CI/RIF: when
        # it is un-archived (another contact may have taken its CI/RIF or its
        # email meanwhile), when its type becomes "contact" (the email is only
        # checked on contacts) and when its CI/RIF stops being a copy of its
        # parent's (detached, or turned into a company: see _vat_owners).
        reactivated = self.browse()
        if vals.get("active"):
            reactivated = self.filtered(lambda partner: not partner.active)
        email_entering = reactivated
        if vals.get("type") == "contact":
            email_entering |= self.filtered(lambda partner: partner.type != "contact")
        not_owners = self.browse()
        if "parent_id" in vals or "is_company" in vals:
            not_owners = self - self._vat_owners()
        res = super().write(vals)
        vat_changed._check_vat_entry()
        # Their CI/RIF is not new, so only its uniqueness is checked: an old
        # number with letters or dots doesn't block un-archiving a contact.
        vat_entering = (reactivated | not_owners._vat_owners()) - vat_changed
        vat_entering._check_vat_entry(check_format=False)
        for record in email_changed | email_entering:
            if record.type == "contact" and record.email:
                record.check_duplicate_email(
                    record.email, company_id=record.company_id.id
                )
        return res

    def create_company(self):
        """Move the CI/RIF of the contact, with its prefix, to the new company.

        Odoo creates the company with the VAT of the contact (whose
        company_name it is) and then makes the contact its child. While the
        company is created the contact still holds that CI/RIF, so the
        company would be its duplicate, with the default prefix. It is created
        with the prefix of the contact and no VAT instead: Odoo writes the VAT
        up to it once the contact is its child, and then it is checked.
        """
        self.ensure_one()
        if not (self.company_name and self.vat):
            return super().create_company()
        vat = self.vat
        res = super(
            ResPartner,
            self.with_context(l10n_ve_new_company_prefix_vat=self.prefix_vat or "V"),
        ).create_company()
        if self.parent_id.is_company and self.parent_id.vat != vat:
            self.parent_id.write({"vat": vat})
        return res

    @api.model
    def _get_view(self, view_id=None, view_type="form", **options):
        """Keep the digits-only widget on the CI/RIF of the partner forms.

        partner_autocomplete (auto_install) forces its IAP search widget on
        every ``vat`` of a partner form, which drops ``l10n_ve_vat`` set in
        views/res_partner.xml and lets letters in again, also in the PoS form
        (there it falls back to the plain char field). Searching IAP by the
        number without its prefix finds nothing, so the CI/RIF keeps ours.
        This override wins because l10n_ve_contact loads after
        partner_autocomplete (it is deeper in the dependency graph).
        """
        arch, view = super()._get_view(view_id, view_type, **options)
        if view_type == "form":
            for node in arch.xpath("//field[@name='vat'][@widget='field_partner_autocomplete']"):
                node.set("widget", "l10n_ve_vat")
        return arch, view

    def _vat_owners(self):
        """Return the partners of ``self`` whose CI/RIF is their own.

        Odoo copies the VAT of a commercial entity to its contacts and
        addresses (``_synced_commercial_fields``), and they keep the default
        prefix: there it is the parent's document, already checked on the
        parent. The partner of a company (res.company) is left out too: Odoo
        branches share the RIF of their main company (the sales and purchase
        books consolidate them by it), and the administrator sets it in the
        company form, not as a customer or supplier.
        """
        company_partner_ids = set(
            self.env["res.company"]
            .sudo()
            .with_context(active_test=False)
            .search([("partner_id", "in", self.ids)])
            .partner_id.ids
        )
        return self.filtered(
            lambda partner: partner.commercial_partner_id == partner
            and partner.id not in company_partner_ids
        )

    def _vat_format_error(self):
        """Return the message of the format error of the VAT, or False.

        The number is digits only, except for passports (prefix P), which may
        carry letters. No separators: 12.345.678 and 12345678 are the same
        person and must not be two different VAT for the duplicate check.
        It is the Venezuelan CI/RIF: the VAT of a foreign partner keeps the
        format of its country (ESA12345674, 12-3456789).
        """
        self.ensure_one()
        if not self.vat or (self.country_id and self.country_id.code != "VE"):
            return False
        if self.prefix_vat == "P":
            if not re.fullmatch(r"[A-Za-z0-9]+", self.vat):
                return _("The passport only accepts letters and numbers")
        elif not re.fullmatch(r"[0-9]+", self.vat):
            return _("The vat field only accepts numbers")
        return False

    def _check_vat_entry(self, check_format=True):
        """Format and uniqueness of the CI/RIF (prefix_vat + vat) of ``self``.

        Only the partners whose CI/RIF is their own are checked (see
        _vat_owners). Internal processes that write a CI/RIF shared or derived
        by design (the beneficiaries of binaural_clinics, e.g. 12345678H1)
        skip it with ``sudo()`` and the ``skip_vat_unique_check`` context key,
        the lock binaural_clinics already puts on check_duplicate_vat: the key
        alone, sent by RPC, is not enough.

        :param bool check_format: False to check only the uniqueness, for a
            CI/RIF that is not new (an un-archived contact keeps its old one).
        """
        if self.env.su and self.env.context.get("skip_vat_unique_check"):
            return
        for record in self._vat_owners():
            if not record.vat:
                continue
            error = check_format and record._vat_format_error()
            if error:
                raise ValidationError(error)
            record.check_duplicate_vat(
                record.prefix_vat, record.vat, company_id=record.company_id.id
            )

    def _check_vat(self):
        pattern = "^[0-9]*$"
        for record in self:
            if record.vat:
                if not re.match(pattern, record.vat):
                    raise MissingError(_("The vat field only accepts numbers"))

    @api.onchange("vat", "prefix_vat")
    def _onchange_(self):
        """This function assign the name of the person by the vat number and the prefix of the vat number
        calling the function get_default_name_by_vat from binaural_cne_query
    
        Args:
            prefix_vat (string): prefix of the vat number (V)
            vat (string): vat number of the person, this number is unique in Venezuela
        """
        if self.vat and not self.name and self.prefix_vat in ["V", "E"]:
            self._check_vat()
            name, flag = binaural_cne_query.get_default_name_by_vat(self, self.prefix_vat, self.vat)
            if not flag:
                return
            for record in self:
                record.name = name
    