"""Turn the partner advance accounts into company dependent fields.

What: res_partner.default_advance_customer_account_id and default_advance_supplier_account_id
    go from an integer column (one account for every company) to a jsonb column with one
    account per company, {"<company_id>": <account_id>}, the storage of company dependent fields.
    Only partners that had an account are filled, for every company that sees the partner
    (all of them for a shared partner; its company and that company's branches otherwise):

    1. The partner's account, if it belongs to that company or to one of its parents.
    2. Otherwise, the company's advance account (res_company.advance_*_account_id).

Why: TI-16672. A partner kept a single advance account for every company. A partner shared
    between companies (the companies of the group, the users) had another company's account
    stored, and an advance made from a company that cannot use it was blocked for crossing
    companies. Each company now keeps its own account per partner, so the same contact can have a
    custom account in each company.

If it does not run: the ORM finds an integer column where it expects jsonb, moves it aside as
    <column>_moved0 and creates the new one empty: every partner loses its custom advance
    accounts, and advances take the company's account.

How to revert: the values are kept in the same column; to go back to one account per partner,
    take the value of the partner's company (or of any company for a shared partner) into an
    integer column.

Ticket: https://binaural.odoo.com/odoo/helpdesk.ticket/16672
"""

from odoo.tools import sql

PAIRS = (
    ("default_advance_customer_account_id", "advance_customer_account_id"),
    ("default_advance_supplier_account_id", "advance_supplier_account_id"),
)


def migrate(cr, version):
    if not version:
        return
    for partner_col, company_col in PAIRS:
        cr.execute(
            "SELECT udt_name FROM information_schema.columns WHERE table_name = 'res_partner' AND column_name = %s",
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
