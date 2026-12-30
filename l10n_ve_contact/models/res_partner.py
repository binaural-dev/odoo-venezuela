import logging
import re
from odoo import models, fields, api, _
from odoo.exceptions import MissingError, ValidationError
from ...tools import binaural_cne_query

_logger = logging.getLogger(__name__)


class ResPartner(models.Model):
    _inherit = "res.partner"

    def _default_company_id(self):
        company_id = self.env.company.id
        return company_id

    company_id = fields.Many2one(
        default=_default_company_id,
    )

    name = fields.Char(tracking=True)

    mobile = fields.Char(tracking=True)

    property_supplier_payment_term_id = fields.Many2one(tracking=True)

    property_payment_term_id = fields.Many2one(tracking=True)

    property_product_pricelist = fields.Many2one(tracking=True)

    property_account_position_id = fields.Many2one(tracking=True)

    street = fields.Char(tracking=True)

    street2 = fields.Char(tracking=True)

    country_id = fields.Many2one(
        tracking=True, default=lambda self: self.env.ref("base.ve")
    )

    state_id = fields.Many2one(tracking=True)

    city_id = fields.Many2one(tracking=True)

    municipality = fields.Many2one(tracking=True)

    parish_id = fields.Many2one(tracking=True)

    zip = fields.Char(tracking=True)

    identity_document = fields.Char("Identify Document")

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
        domain = [
            ("prefix_vat", "=", prefix_vat),
            ("vat", "=", vat),
            ("id", "!=", self.id if self else False),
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
                return

            # ``vat`` is a commercial field: the core copies it from the commercial
            # entity to its contacts, but ``prefix_vat`` is not synced. Those contacts
            # only mirror the VAT of their entity, so they are not duplicates of it.
            existing_partner = self.env["res.partner"].search(domain).filtered(
                lambda p: p.commercial_partner_id == p
            )
            if existing_partner:
                raise ValidationError(error_message)

    def check_duplicate_email(self, email, company_id=None, parent_id=False):
        if email:
            domain = [
                ("email", "=", email),
                ("id", "!=", self.id if self else False),
            ]

            if parent_id:
                domain.extend([
                    ("id", "!=", parent_id),
                    ("parent_id", "!=", parent_id)
                ])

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
                error_message = _("A partner with the same email already exists.")
            else:
                return

            existing_partner = self.env["res.partner"].search(domain, limit=1)
            if existing_partner:
                raise ValidationError(error_message)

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
        for vals in vals_list:
            if vals.get("vat") and not vals.get("name", False):
                prefix_vat = vals.get("prefix_vat")
                name = vals.get("name")
                vat = vals.get("vat")
                if prefix_vat == "V" and not name and prefix_vat in ["V", "E"]:
                    name, flag = binaural_cne_query.get_default_name_by_vat(
                        self, prefix_vat, vat
                    )
                    # If the CNE query fails the name is left as is: the email check
                    # below must run anyway.
                    if flag:
                        vals["name"] = name
            if "email" in vals:
                self.check_duplicate_email(vals.get("email"), parent_id=vals.get("parent_id"))
        partners = super(ResPartner, self).create(vals_list)
        # The VAT is validated once created, with the final values of the record: a
        # payload that only carries ``vat`` (or only ``prefix_vat``) is validated too.
        # Only commercial entities are validated: a contact inherits ``vat`` from its
        # entity (core sync) but keeps its own default ``prefix_vat``.
        for vals, partner in zip(vals_list, partners):
            if (
                ("vat" in vals or "prefix_vat" in vals)
                and partner.commercial_partner_id == partner
            ):
                partner.check_duplicate_vat(partner.prefix_vat, partner.vat)
        return partners

    def write(self, vals):
        res = super().write(vals)
        if {"vat", "prefix_vat", "parent_id", "is_company"} & set(vals):
            # Only the resulting commercial entities: the core syncs ``vat`` (not
            # ``prefix_vat``) from the entity to its contacts, which would look like
            # duplicates. A contact that is detached from its parent or becomes a
            # company turns into an entity keeping the inherited ``vat``, so it is
            # validated too; a contact that only changes parent is still a contact.
            for record in self.filtered(lambda p: p.commercial_partner_id == p):
                record.check_duplicate_vat(record.prefix_vat, record.vat)
        if "email" in vals:
            for record in self:
                actual_parent_id = vals.get("parent_id", record.parent_id.id)
                record.check_duplicate_email(vals.get("email"), parent_id=actual_parent_id)
        return res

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
            name, flag = binaural_cne_query.get_default_name_by_vat(
                self, self.prefix_vat, self.vat
            )
            if not flag:
                return
            for record in self:
                record.name = name

    @api.onchange("vat")
    def _onchange_vat_(self):
        """This function checks that if a VAT is being added and the identity_document field is empty,
        the identity_document field is assigned the same value as the VAT.
        """
        for record in self:
            if not record.identity_document:
                record.identity_document = record.vat
