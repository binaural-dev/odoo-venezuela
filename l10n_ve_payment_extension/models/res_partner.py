from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from ..utils.utils_public_entity import (
    STAMP_BASE_SELECTION,
    check_advance_percentage,
    check_social_resp_rate,
    check_stamp_rate,
)


class ResPartner(models.Model):
    _inherit = "res.partner"

    withholding_type_id = fields.Many2one(
        "account.withholding.type",
        string="Withholding Type",
        domain=[("state", "=", True)],
        tracking=True,
    )

    iva_account = fields.Many2one(
        "account.account", string="IVA Account"
    )

    islr_account = fields.Many2one(
        "account.account", string="ISLR Account"
    )

    type_person_id = fields.Many2one(
        "type.person", "Type Person", store=True, tracking=True
    )

    economic_activity_id = fields.Many2one(
        "economic.activity", "Default Economic Activity", store=True, tracking=True
    )

    # Retentions that a public entity applies to the payments it makes to
    # its contractors (customer side: the entity is the withholding agent).
    is_public_entity = fields.Boolean(
        string="Public Contracting Entity",
        tracking=True,
        help="Public body that hires through public contracts and withholds the stamp tax"
        " (1x1000) and/or the social responsibility commitment from its payments.",
    )
    is_stamp_agent = fields.Boolean(
        string="Stamp Tax (1x1000) Withholding Agent",
        tracking=True,
    )
    stamp_state_id = fields.Many2one(
        "res.country.state",
        string="Stamp Tax Jurisdiction",
        tracking=True,
        help="State whose stamp tax law the entity applies.",
    )
    stamp_legal_basis = fields.Text(
        string="Stamp Tax Legal Basis",
        help="Legal basis printed on the stamp tax (1x1000) retention voucher: the"
        " stamp tax law of the jurisdiction of the entity. If empty, the voucher is"
        " printed without it.",
    )
    stamp_rate = fields.Float(
        string="Stamp Tax Rate (per thousand)",
        digits=(16, 2),
        compute="_compute_stamp_retention_defaults",
        store=True,
        readonly=False,
        tracking=True,
        help="Proposed from the company default; it can also be changed on each invoice.",
    )
    stamp_base = fields.Selection(
        STAMP_BASE_SELECTION,
        string="Stamp Tax Base",
        compute="_compute_stamp_retention_defaults",
        store=True,
        readonly=False,
        tracking=True,
        help="Amount of the invoice on which the stamp tax is calculated. Proposed from the"
        " company default; it can also be changed on each invoice.",
    )
    withholds_social_resp = fields.Boolean(
        string="Withholds Social Responsibility",
        tracking=True,
    )
    social_resp_rate = fields.Float(
        string="Social Responsibility Percentage",
        digits=(16, 2),
        compute="_compute_social_resp_retention_defaults",
        store=True,
        readonly=False,
        tracking=True,
        help="Percentage set by the contract (1% to 5%) applied on the taxable base. It can"
        " also be changed on each invoice.",
    )
    contract_advance_percentage = fields.Float(
        string="Contract Advance Percentage",
        digits=(16, 2),
        tracking=True,
        help="Advance agreed in the contract, as a percentage of the taxable base. Each"
        " invoice proposes this percentage of its taxable base as amortized advance.",
    )

    is_current_company_partner = fields.Boolean(
        compute='_compute_is_current_company_partner',
        string="Is Current Company Partner",
    )

    @api.depends("is_stamp_agent")
    def _compute_stamp_retention_defaults(self):
        """Propose the company defaults when the contact becomes a stamp tax
        agent; a value already set on the contact is kept."""
        company = self.env.company
        for partner in self:
            if partner.is_stamp_agent:
                partner.stamp_rate = partner.stamp_rate or company.stamp_default_rate
                partner.stamp_base = partner.stamp_base or company.stamp_default_base
            else:
                partner.stamp_rate = partner.stamp_rate
                partner.stamp_base = partner.stamp_base

    @api.depends("withholds_social_resp")
    def _compute_social_resp_retention_defaults(self):
        """Propose the company default percentage when the contact starts
        withholding social responsibility; a value already set is kept."""
        company = self.env.company
        for partner in self:
            if partner.withholds_social_resp:
                partner.social_resp_rate = (
                    partner.social_resp_rate or company.social_resp_default_rate
                )
            else:
                partner.social_resp_rate = partner.social_resp_rate

    @api.constrains(
        "is_public_entity",
        "is_stamp_agent",
        "stamp_rate",
        "withholds_social_resp",
        "social_resp_rate",
        "contract_advance_percentage",
    )
    def _check_public_entity_retention_rates(self):
        """Same limits as the company defaults, only for the retentions the
        contact actually applies: hidden values of a contact that is not a
        public entity are not used, so they are not checked."""
        for partner in self.filtered("is_public_entity"):
            where = _("Contact %s", partner.display_name)
            if partner.is_stamp_agent:
                check_stamp_rate(partner.stamp_rate, where)
            if partner.withholds_social_resp:
                check_social_resp_rate(partner.social_resp_rate, where)
            check_advance_percentage(partner.contract_advance_percentage, where)

    def _compute_is_current_company_partner(self):
        company_partner_ids = self.env['res.company'].search([]).mapped('partner_id.id')
        for partner in self:
            partner.is_current_company_partner = partner.id in company_partner_ids

    @api.model
    def _l10n_ve_branch_synced_fields(self):
        """Fiscal fields that branches inherit from their root company partner."""
        return ["type_person_id", "withholding_type_id", "taxpayer_type"]

    def _l10n_ve_root_fiscal_values(self):
        """Synced fiscal fields that this root company partner has set, in write format.

        A field empty on the root is left out: it must not replace the value of a branch.
        """
        self.ensure_one()
        return {
            fname: self._fields[fname].convert_to_write(self[fname], self)
            for fname in self._l10n_ve_branch_synced_fields()
            if self[fname]
        }

    def _l10n_ve_propagate_fiscal_fields_to_branches(self, values, branches=None):
        """Write on the branches the fiscal values written on a root company partner.

        Only the synced fields present in ``values`` are written, so a field that was not
        touched on the root is not touched on the branches either.

        :param values: fields to write, in write format (many2one as id)
        :param branches: ``res.company`` records to write on. By default, every branch
            (any level, archived too) of the root companies whose partner is in ``self``.
        """
        synced = self._l10n_ve_branch_synced_fields()
        values = {fname: value for fname, value in values.items() if fname in synced}
        if not values:
            return
        if branches is None:
            Company = self.env["res.company"].sudo().with_context(active_test=False)
            roots = Company.search([("partner_id", "in", self.ids), ("parent_id", "=", False)])
            branches = Company.search(
                [("id", "child_of", roots.ids), ("id", "not in", roots.ids)]
            )
        branches.sudo().partner_id.write(values)

    def _fields_sync(self, values):
        super()._fields_sync(values)
        self._l10n_ve_propagate_fiscal_fields_to_branches(values)

    @api.constrains(lambda self: self._l10n_ve_branch_synced_fields())
    def _l10n_ve_check_branch_fiscal_fields(self):
        """Branch partners must keep the fiscal values of their root company partner.

        A field empty on the root is not compared: the root has no value to impose there.
        """
        branches = self.env["res.company"].sudo().with_context(active_test=False).search(
            [("partner_id", "in", self.ids), ("parent_id", "!=", False)]
        )
        for branch in branches:
            root_partner = branch.root_id.partner_id
            for fname in self._l10n_ve_branch_synced_fields():
                if root_partner[fname] and branch.partner_id[fname] != root_partner[fname]:
                    raise ValidationError(
                        _(
                            "The field %(field)s of a branch cannot differ from its root "
                            "company. Edit it in the contact of the root company %(root)s.",
                            field=self._fields[fname]._description_string(self.env),
                            root=branch.root_id.name,
                        )
                    )

    is_resident_person = fields.Boolean(
        compute="_compute_is_resident_person",
        string="Is Resident Person",
    )

    def _get_type_persons_by_xmlid(self, xmlids):
        persons = self.env["type.person"]
        for xmlid in xmlids:
            persons |= (
                self.env.ref(f"l10n_ve_payment_extension.{xmlid}", raise_if_not_found=False)
                or persons
            )
        return persons

    def _get_resident_type_persons(self):
        """Venezuelan person types: PN Residente, PJ Domiciliada and PJ Empresa
        Emisora de Radio Domiciliada. Those are the ones whose taxpayer type
        decides whether the withholding type is required."""
        return self._get_type_persons_by_xmlid(
            (
                "type_person_l10n_ve_payment_extension",
                "type_person_three_l10n_ve_payment_extension",
                "type_person_seven_l10n_ve_payment_extension",
            )
        )

    def _get_non_resident_type_persons(self):
        """Foreign person types: PN No Residente, PJ No Domiciliada,
        Instituciones Financieras No Domiciliadas and Otras PJ No Domiciliada."""
        return self._get_type_persons_by_xmlid(
            (
                "type_person_two_l10n_ve_payment_extension",
                "type_person_four_l10n_ve_payment_extension",
                "type_person_five_l10n_ve_payment_extension",
                "type_person_six_l10n_ve_payment_extension",
            )
        )

    @api.depends("type_person_id")
    def _compute_is_resident_person(self):
        resident_persons = self._get_resident_type_persons()
        for partner in self:
            partner.is_resident_person = bool(
                partner.type_person_id and partner.type_person_id in resident_persons
            )

    def _is_foreign_partner(self):
        """When the person type is one of the Venezuelan ones the partner is not
        foreign, and when it is one of the non-resident ones it is, whatever its
        country. Any other case (no person type, or a custom one) is decided by
        the country, as in l10n_ve_tax_payer."""
        self.ensure_one()
        if self.type_person_id in self._get_resident_type_persons():
            return False
        if self.type_person_id in self._get_non_resident_type_persons():
            return not self._is_company_partner()
        return super()._is_foreign_partner()

    @api.depends("type_person_id")
    def _compute_is_foreign_partner(self):
        # Only adds type_person_id to the dependencies of l10n_ve_tax_payer.
        super()._compute_is_foreign_partner()

    allowed_type_person_ids = fields.Many2many(
        "type.person",
        compute="_compute_allowed_type_person_ids",
        string="Allowed Type Persons",
    )
    is_non_resident_person = fields.Boolean(
        compute="_compute_is_non_resident_person",
        string="Is Non Resident Person",
    )
    is_natural_resident_person = fields.Boolean(
        compute="_compute_is_natural_resident_person",
        string="Is Natural Resident Person",
    )

    allowed_taxpayer_types = fields.Json(
        compute="_compute_allowed_taxpayer_types",
        string="Allowed Taxpayer Types",
    )

    @api.depends("type_person_id")
    def _compute_allowed_taxpayer_types(self):
        """Ticket 86944: a PN Residente is never a special taxpayer."""
        for partner in self:
            partner.allowed_taxpayer_types = (
                ["ordinary", "formal"]
                if partner.is_natural_resident_person
                else ["ordinary", "formal", "special"]
            )

    def _get_allowed_type_persons(self):
        """Ticket 86944: a person can only be PN Residente or PN No Residente;
        every other type is a legal entity (PJ) and belongs to a company."""
        self.ensure_one()
        if self.is_company:
            return self._get_type_persons_by_xmlid(
                (
                    "type_person_three_l10n_ve_payment_extension",
                    "type_person_four_l10n_ve_payment_extension",
                    "type_person_five_l10n_ve_payment_extension",
                    "type_person_six_l10n_ve_payment_extension",
                    "type_person_seven_l10n_ve_payment_extension",
                )
            )
        return self._get_type_persons_by_xmlid(
            (
                "type_person_l10n_ve_payment_extension",
                "type_person_two_l10n_ve_payment_extension",
            )
        )

    @api.depends("is_company")
    def _compute_allowed_type_person_ids(self):
        for partner in self:
            partner.allowed_type_person_ids = partner._get_allowed_type_persons()

    @api.depends("type_person_id")
    def _compute_is_non_resident_person(self):
        non_resident_persons = self._get_non_resident_type_persons()
        for partner in self:
            partner.is_non_resident_person = bool(
                partner.type_person_id
                and partner.type_person_id in non_resident_persons
                and not partner._is_company_partner()
            )

    @api.depends("type_person_id")
    def _compute_is_natural_resident_person(self):
        natural_resident = self.env.ref(
            "l10n_ve_payment_extension.type_person_l10n_ve_payment_extension",
            raise_if_not_found=False,
        )
        for partner in self:
            partner.is_natural_resident_person = bool(
                natural_resident and partner.type_person_id == natural_resident
            )

    @api.onchange("is_company")
    def _onchange_is_company_type_person(self):
        for partner in self:
            if (
                partner.type_person_id
                and partner.type_person_id not in partner._get_allowed_type_persons()
            ):
                partner.type_person_id = False

    def _get_retention_partner(self):
        """Partner whose withholding type is used by the IVA retentions.

        The withholding type is a commercial datum: a contact that belongs to a
        company has none of its own, it reads the one of its commercial partner
        (the company it belongs to). A standalone partner is its own commercial
        partner."""
        self.ensure_one()
        return self.commercial_partner_id or self

    def _apply_default_withholding_type(self):
        """Ticket 86944 (IVA retention table): no IVA is withheld from a formal
        taxpayer; a non resident or a PN Residente is withheld 100% and any other
        resident 75%. A value already chosen (75% or 100%) is kept, except for a
        non resident one, which is always 100%. Nothing is set until the person
        type is chosen. The partner of a company is left as it is: its withholding
        type comes from the company configuration."""
        for partner in self:
            if partner._is_company_partner() or not partner.type_person_id:
                continue
            if (
                partner.withholding_type_id
                and partner.taxpayer_type != "formal"
                and not partner.is_non_resident_person
            ):
                continue
            if partner.taxpayer_type == "formal":
                xmlid = False
            elif partner.is_non_resident_person or partner.is_natural_resident_person:
                xmlid = "account_withholding_type_100"
            else:
                xmlid = "account_withholding_type_75"
            partner.withholding_type_id = xmlid and self.env.ref(
                "l10n_ve_payment_extension." + xmlid
            )

    @api.onchange("type_person_id")
    def _onchange_type_person_taxpayer_withholding(self):
        """A non resident partner has neither taxpayer type nor withholding type
        (ticket 86944)."""
        for partner in self:
            if partner._is_company_partner():
                continue
            if partner.is_non_resident_person or (
                partner.is_natural_resident_person
                and partner.taxpayer_type == "special"
            ):
                partner.taxpayer_type = "ordinary"
        self._apply_default_withholding_type()

    @api.onchange("taxpayer_type")
    def _onchange_taxpayer_type_withholding_type(self):
        self._apply_default_withholding_type()

    @api.constrains("type_person_id", "taxpayer_type")
    def _check_non_resident_taxpayer_type(self):
        # Only the special taxpayer type is rejected: existing flows (IVA
        # retentions) still read the withholding type of non resident partners.
        for partner in self:
            if partner.is_non_resident_person and partner.taxpayer_type == "special":
                raise ValidationError(
                    _("A non resident partner cannot be a special taxpayer.")
                )
