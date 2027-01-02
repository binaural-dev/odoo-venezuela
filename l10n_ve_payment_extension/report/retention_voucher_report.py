from odoo import models, api
from odoo.tools.misc import formatLang

from ..utils.utils_public_entity import PUBLIC_ENTITY_RETENTION_TYPES


MONEY_COLUMNS = ("Base Imponible", "Impuesto Municipal Retenido", "Impuesto Retenido")
PERCENT_COLUMN = "Alícuota %"
RETAINED_COLUMN = "Impuesto Retenido"


class PaymentExtensionRetentionIvaVoucher(models.AbstractModel):
    _name = "report.l10n_ve_payment_extension.retention_voucher_template"

    @api.model
    def _get_report_values(self, docids, data=None):
        docs_retentions = self.env["account.retention"].browse(docids)
        municipal_data = {
            retention.id: self._get_municipal_retention_data(retention)
            for retention in docs_retentions
            if retention.type_retention == "municipal"
        }
        public_entity_data = {
            retention.id: self._get_public_entity_retention_data(retention)
            for retention in docs_retentions
            if retention.type_retention in PUBLIC_ENTITY_RETENTION_TYPES
        }
        return {
            "docids": docids,
            "doc_model": "account.retention",
            "foreign_currency_is_vef": self.get_foreign_currency_is_vef(),
            "get_digits": self.get_digits(),
            "docs": docs_retentions,
            "municipal_data": municipal_data,
            "public_entity_data": public_entity_data,
        }

    def get_digits(self):
        decimal_places = self.env.ref("base.VEF").decimal_places
        return decimal_places

    def get_foreign_currency_is_vef(self):
        return self.env.company.foreign_currency_id == self.env.ref("base.VEF")

    def _get_municipal_retention_data(self, retention):
        """Prepare header and table of a municipal retention voucher.

        Reuses the same sources as the XLSX report so both outputs keep the
        same logic: `_get_tax_authorities_record` (hook overridden by
        subsidiaries in integra-addons) and `get_xlsx_municipal_retention`
        (9 columns, currency selection, amounts without sign changes).
        """
        xlsx_model = self.env["municipal.retention.xlsx"]
        tax_auth = xlsx_model._get_tax_authorities_record(
            self.env.company, retention.id
        )
        table = xlsx_model.get_xlsx_municipal_retention(retention.id)
        columns = list(table.columns.values)
        rows = table.values.tolist()
        vef = self.env.ref("base.VEF")
        money_columns = {
            index for index, name in enumerate(columns) if name in MONEY_COLUMNS
        }
        percent_columns = {
            index for index, name in enumerate(columns) if name == PERCENT_COLUMN
        }
        display_rows = []
        for row in rows:
            display = []
            for index, value in enumerate(row):
                if index in money_columns:
                    value = formatLang(self.env, value, currency_obj=vef)
                elif index in percent_columns:
                    value = "%s %%" % formatLang(self.env, value * 100, digits=2)
                display.append(value)
            display_rows.append(display)
        retained_index = columns.index(RETAINED_COLUMN) if rows else None
        total = sum(row[retained_index] for row in rows)
        return {
            "tax_auth": tax_auth,
            "columns": columns,
            "rows": rows,
            "display_rows": display_rows,
            "total": total,
            "total_display": formatLang(self.env, total, currency_obj=vef),
        }

    def _get_public_entity_retention_data(self, retention):
        """Parties, rows and totals of a stamp tax (1x1000) or social
        responsibility voucher, always in bolivars: the public entity
        withholds and pays in bolivars whatever the company currency is.

        In a customer voucher the public entity is the withholding agent and
        the company the withheld subject; in a supplier one, the other way
        round."""
        company = retention.company_id
        partner = retention.partner_id.commercial_partner_id
        if retention.type in ("out_invoice", "out_refund", "out_debit"):
            agent, subject = partner, company.partner_id
        else:
            agent, subject = company.partner_id, partner
        bs_is_company_currency = retention.company_currency_id.is_venezuelan_bolivar()
        rows = []
        for line in retention.retention_line_ids:
            rows.append(self._get_public_entity_row(line, bs_is_company_currency))
        totals = {
            key: sum(row[key] for row in rows)
            for key in (
                "invoice_total", "exempt", "taxable_base", "advance", "base", "retained",
            )
        }
        return {
            "agent": agent,
            "subject": subject,
            "jurisdiction": partner.stamp_state_id.name or "",
            "legal_basis": partner.stamp_legal_basis or "",
            "rows": rows,
            "totals": totals,
            "amount_in_words": self._get_amount_in_words(totals["retained"]),
        }

    def _get_public_entity_row(self, line, bs_is_company_currency):
        """Amounts in bolivars of one invoice of the voucher. The base and the
        retained amount are the ones of the line (the user can edit them);
        the taxable base, the advance and the exempt amount come from the
        invoice, as when the line was filled."""
        move = line.move_id
        if bs_is_company_currency:
            taxable_base = line.taxable_base_amount
            advance = line.advance_amount
            exempt = self._get_exempt_amount(move, foreign=False)
            invoice_total = line.invoice_total
            base = line.invoice_amount
            retained = line.retention_amount
        else:
            taxable_base = move._get_public_entity_taxable_base()[1] if move else 0.0
            advance = (
                taxable_base * line.advance_amount / line.taxable_base_amount
                if line.taxable_base_amount
                else 0.0
            )
            exempt = self._get_exempt_amount(move, foreign=True)
            invoice_total = line.foreign_invoice_total
            base = line.foreign_invoice_amount
            retained = line.foreign_retention_amount
        return {
            "date": move.invoice_date_display or move.invoice_date,
            "number": move.name or "",
            "control_number": move.correlative or "",
            "invoice_total": invoice_total,
            "exempt": exempt,
            "taxable_base": taxable_base,
            "advance": advance,
            "base": base,
            "rate": line.aliquot,
            "retained": retained,
        }

    def _get_exempt_amount(self, move, foreign):
        """Subtotal of the invoice lines without a tax rate greater than zero:
        the part of the invoice left out of the taxable base."""
        if not move:
            return 0.0
        lines = move.invoice_line_ids.filtered(
            lambda l: l.display_type == "product"
            and not any(tax.amount > 0 for tax in l.tax_ids)
        )
        if foreign:
            return abs(sum(lines.mapped("foreign_subtotal")))
        return abs(sum(lines.mapped("balance")))

    def _get_amount_in_words(self, amount):
        """Amount in bolivars written in words, in Spanish when it is installed:
        the voucher is a Venezuelan document.

        The currency is copied without its code: with the VEF code Odoo writes
        the forms of num2words ("bolívares fuertes", no longer in use) instead
        of the labels of the currency."""
        langs = self.env["res.lang"].search(
            [("active", "=", True), ("code", "=like", "es%")]
        )
        lang = langs.filtered(lambda l: l.code == "es_VE") or langs[:1]
        vef = self.env.ref("base.VEF")
        if lang:
            vef = vef.with_context(lang=lang.code)
        labelled_currency = vef.new({
            "rounding": vef.rounding,
            "currency_unit_label": vef.currency_unit_label,
            "currency_subunit_label": vef.currency_subunit_label,
        })
        return labelled_currency.amount_to_text(amount)
