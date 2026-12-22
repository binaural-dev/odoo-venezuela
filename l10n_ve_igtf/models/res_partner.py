from psycopg2.extras import Json

from odoo import fields, models, _ , api
from odoo.tools import SQL, sql

ADVANCE_ACCOUNT_COLUMNS = (
    ("default_advance_customer_account_id", "advance_customer_account_id"),
    ("default_advance_supplier_account_id", "advance_supplier_account_id"),
)


def convert_advance_accounts_to_company_dependent(cr):
    """TI-16672: turn the partner advance account columns from integer (one account for every
    company) into jsonb with one account per company, {"<company_id>": <account_id>}, the
    storage of company dependent fields.

    Only partners that had an account are filled, for every company that sees the partner (all
    of them for a shared partner; its company and that company's branches otherwise): the
    partner's account if it belongs to that company or to one of its parents; otherwise, the
    company's advance account (res_company.advance_*_account_id).

    Called from res.partner._auto_init, before the ORM checks the columns: the ORM alone tries
    ALTER COLUMN ... TYPE jsonb USING <column>::jsonb and PostgreSQL cannot cast integer to
    jsonb, so the registry does not load. It is not a migration script because those run only
    when the installed version is lower than theirs: in staging the database already had the
    script's version and the update failed. Only an integer column is converted, so on a new
    database or an already converted one it does nothing.
    """
    for partner_col, company_col in ADVANCE_ACCOUNT_COLUMNS:
        cr.execute(
            "SELECT udt_name FROM information_schema.columns"
            " WHERE table_schema = current_schema() AND table_name = 'res_partner' AND column_name = %s",
            [partner_col],
        )
        row = cr.fetchone()
        if not row or row[0] != "int4":
            continue
        has_company_col = sql.column_exists(cr, "res_company", company_col)
        company_value = f"c.{company_col}" if has_company_col else "NULL"
        tmp_col = f"{partner_col}_16672"
        cr.execute(f"ALTER TABLE res_partner ADD COLUMN {tmp_col} jsonb")
        cr.execute(
            f"""
            WITH seen AS (
                -- companies that see each partner with an account
                SELECT p.id AS partner_id, p.{partner_col} AS account_id, c.id AS company_id,
                       c.parent_path, {company_value} AS company_account_id
                  FROM res_partner p
                  JOIN res_company c
                    ON p.company_id IS NULL
                    OR c.parent_path LIKE (SELECT pc.parent_path FROM res_company pc
                                            WHERE pc.id = p.company_id) || '%%'
                 WHERE p.{partner_col} IS NOT NULL
            ),
            per_company AS (
                SELECT s.partner_id, s.company_id,
                       CASE WHEN EXISTS (
                                SELECT 1
                                  FROM account_account_res_company_rel r
                                  JOIN res_company ac ON ac.id = r.res_company_id
                                 WHERE r.account_account_id = s.account_id
                                   AND s.parent_path LIKE ac.parent_path || '%%')
                            THEN s.account_id
                            ELSE s.company_account_id
                       END AS value
                  FROM seen s
            )
            UPDATE res_partner p
               SET {tmp_col} = agg.value
              FROM (SELECT partner_id, jsonb_object_agg(company_id::text, value) AS value
                      FROM per_company
                     WHERE value IS NOT NULL
                  GROUP BY partner_id) agg
             WHERE p.id = agg.partner_id
            """
        )
        cr.execute(f"ALTER TABLE res_partner DROP COLUMN {partner_col}")
        cr.execute(f"ALTER TABLE res_partner RENAME COLUMN {tmp_col} TO {partner_col}")



class ResPartner(models.Model):
    _inherit = "res.partner"

    default_advance_customer_account_id= fields.Many2one(
        "account.account", 
        domain=[("account_type", "=", "liability_current"), ("is_advance_account", "=", True),('reconcile','=',True)], 
        copy=False, 
        company_dependent=True,
        check_company=True,
        default=lambda self: self.env.company.advance_customer_account_id,
    )

    default_advance_supplier_account_id= fields.Many2one(
        "account.account", 
        domain=[("account_type", "=", "asset_current"),("is_advance_account", "=", True),('reconcile','=',True)], 
        copy=False, 
        company_dependent=True,
        check_company=True,
        default=lambda self: self.env.company.advance_supplier_account_id,
    )

    def _auto_init(self):
        # Before the ORM checks the columns: it cannot cast the integer columns to jsonb.
        convert_advance_accounts_to_company_dependent(self.env.cr)
        return super()._auto_init()

    @api.model_create_multi
    def create(self, vals_list):
        partners = super().create(vals_list)
        partners._set_advance_accounts_in_other_companies(vals_list)
        return partners

    def _set_advance_accounts_in_other_companies(self, vals_list):
        """TI-16672: give a new partner its advance accounts in every company that sees it.

        The ORM stores the value of a company dependent field only for the current company, so
        a contact shared by the group had no account in the other companies, and there
        `_check_igtf_apply_improved` (which only looks at the partner's account) stopped applying
        the IGTF. Before the fields were company dependent, every new partner had one account for
        all companies. Each other company that sees the partner (all of them for a shared
        partner; its company's branches otherwise) gets, with the rule of
        `convert_advance_accounts_to_company_dependent`:

        - the account given on create (in the values or as a context default), if it belongs to
          that company or to one of its parents; otherwise, the company's advance account;
        - nothing if the account was given empty: the partner does not apply the IGTF anywhere.

        A company whose parent has an account for the partner is left empty: like a branch, it
        uses its parent's (see `_get_partner_advance_account`).

        A value another module already stored for a company is kept. Written with SQL so the
        partner's write hooks (e.g. external syncs) do not run again.
        """
        current = self.env.company
        # parents first, so a branch knows whether its parent got an account
        companies = self.env["res.company"].sudo().search(
            [("id", "!=", current.id)], order="parent_path"
        )
        if not companies or not self:
            return
        Account = self.env["account.account"].sudo()
        fnames = [fname for fname, _company_fname in ADVANCE_ACCOUNT_COLUMNS]
        self.flush_recordset(fnames)
        for fname, company_fname in ADVANCE_ACCOUNT_COLUMNS:
            for partner, vals in zip(self, vals_list):
                if fname in vals:
                    given = vals[fname]
                elif f"default_{fname}" in self.env.context:
                    given = self.env.context[f"default_{fname}"]
                else:
                    given = None
                if given is not None and not given:
                    continue
                if isinstance(given, models.BaseModel):
                    given = given.id
                given_account = Account.browse(given) if given else Account
                values = {}
                # companies that have (or get) an account for the partner
                with_account = current if given_account or current[company_fname] else current.browse()
                for company in companies:
                    if partner.company_id and partner.company_id not in company.parent_ids:
                        continue
                    if with_account & company.parent_ids:
                        continue
                    if given_account and given_account.company_ids & company.parent_ids:
                        account = given_account
                    else:
                        account = company[company_fname]
                    if account:
                        values[str(company.id)] = account.id
                        with_account |= company
                if values:
                    self.env.cr.execute(SQL(
                        "UPDATE res_partner SET %(col)s = %(values)s || COALESCE(%(col)s, '{}'::jsonb)"
                        " WHERE id = %(id)s",
                        col=SQL.identifier(fname), values=Json(values), id=partner.id,
                    ))
        self.invalidate_recordset(fnames)

    def _get_partner_advance_account(self, is_customer, company):
        """Advance account stored on the partner that is valid for `company`, or an empty recordset.

        Each company keeps its own advance account per partner (company dependent fields).
        The value of `company` is used; if it has none, the value of its parents (a branch uses
        its parent's account). The account is valid only if it belongs to `company` or to one
        of its parents.
        """
        self.ensure_one()
        fname = (
            "default_advance_customer_account_id" if is_customer
            else "default_advance_supplier_account_id"
        )
        # sudo: a user of the branch only may not have access to its parent; with_company on
        # a company the user is not allowed raises. The check against company.parent_ids keeps
        # an account of another company out.
        partner = self.sudo()
        parent_companies = company.sudo().parent_ids
        for candidate in reversed(parent_companies):
            account = partner.with_company(candidate)[fname]
            if account and account.company_ids & parent_companies:
                return account.with_env(self.env)
        return self.env["account.account"]

    def _get_advance_account(self, is_customer, company):
        """Advance account for a document of `company` with this partner: the partner's
        (see `_get_partner_advance_account`) or, if it has none, the company's."""
        return self._get_partner_advance_account(is_customer, company) or (
            company.advance_customer_account_id if is_customer
            else company.advance_supplier_account_id
        )

    def _check_igtf_apply_improved(self, invoice_type):
        for rec in self:
            company = self.company_id or self.env.company
            company_taxpayer_type = company.taxpayer_type
            
            # 2. Manejo de Ventas (out_invoice)
            if invoice_type in ["out_invoice","out_refund"] and rec._get_partner_advance_account(True, company):
                return company_taxpayer_type in ['special','formal']
                
            # 3. Manejo de Compras (in_invoice)
            elif invoice_type in ["in_invoice","in_refund"] and rec._get_partner_advance_account(False, company):
                partner_taxpayer_type = rec.taxpayer_type
                
                return partner_taxpayer_type in ['special','formal']
                
            return False