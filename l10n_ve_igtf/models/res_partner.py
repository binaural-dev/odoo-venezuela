from odoo import fields, models, _ , api


class ResPartner(models.Model):
    _inherit = "res.partner"

    default_advance_customer_account_id= fields.Many2one(
        "account.account", 
        domain=[("account_type", "=", "liability_current"), ("is_advance_account", "=", True),('reconcile','=',True)], 
        copy=False, 
        company_dependent=True,
        default=lambda self: self.env.company.advance_customer_account_id,
    )

    default_advance_supplier_account_id= fields.Many2one(
        "account.account", 
        domain=[("account_type", "=", "asset_current"),("is_advance_account", "=", True),('reconcile','=',True)], 
        copy=False, 
        company_dependent=True,
        default=lambda self: self.env.company.advance_supplier_account_id,
    )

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
        for candidate in reversed(company.parent_ids):
            account = self.with_company(candidate)[fname]
            if account and account.company_ids & company.parent_ids:
                return account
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