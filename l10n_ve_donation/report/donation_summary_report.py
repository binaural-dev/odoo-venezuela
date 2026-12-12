from odoo import api, models


class ReportDonationSummary(models.AbstractModel):
    _name = "report.l10n_ve_donation.donation_summary_template"
    _description = "Donations Summary Report"

    @api.model
    def _get_report_values(self, docids, data=None):
        wizards = self.env["l10n_ve_donation.report.wizard"].browse(docids)
        return {"doc_ids": docids, "doc_model": wizards._name, "docs": wizards,
                "summary": {wizard.id: self._summary(wizard) for wizard in wizards},
                "forms": {"goods": self.env._("Goods"), "money": self.env._("Money"),
                          "sale": self.env._("Donation Sale")}.items(),
                "currency_bs": self.env.ref("base.VES"), "currency_usd": self.env.ref("base.USD")}

    def _summary(self, wizard):
        """Totals by type and form, and by contact, of the current donations
        of the period (the reverted ones are not counted)."""
        domain = [
            ("company_id", "=", wizard.company_id.id), ("state", "=", "valid"),
            ("date", ">=", wizard.date_from), ("date", "<=", wizard.date_to),
        ]
        Report = self.env["l10n_ve_donation.report"]
        totals = {
            (type_, form): (bs, usd)
            for type_, form, bs, usd in Report._read_group(
                domain, ["type", "form"], ["amount_bs:sum", "amount_usd:sum"])
        }
        contacts = {}
        for partner, type_, bs, usd in Report._read_group(
                domain, ["partner_id", "type"], ["amount_bs:sum", "amount_usd:sum"]):
            contacts.setdefault(partner, {})[type_] = (bs, usd)
        return {"totals": totals, "contacts": contacts}
