import logging

from odoo import fields, models

from .ir_sequence import SERIES_INVOICE_CORRELATIVE_CODE

_logger = logging.getLogger(__name__)


class ResCompany(models.Model):
    _inherit = "res.company"

    max_product_invoice = fields.Integer(default=23)
    group_sales_invoicing_series = fields.Boolean()
    show_total_on_usd_invoice = fields.Boolean(default=True)
    show_tag_on_usd_invoice = fields.Boolean(default=True)
    show_column_default_code_free_form = fields.Boolean(default=True)
    auto_select_debit_note_journal = fields.Boolean(default=True)
    block_invoice_display_date_upper_than_date = fields.Boolean(default=True)
    discount_type = fields.Selection(
        [("percent", "Percentage"), ("amount", "Fixed Amount")],
        string="Invoice Line Discount Type",
        default="percent",
        required=True,
        help="Discount field shown on invoice lines, applied to all "
        "invoices and lines of this company: native percentage, or a fixed "
        "amount discount_fixed converted to its % equivalent.",
    )

    def write(self, vals):
        changed = self.browse()
        if "group_sales_invoicing_series" in vals:
            changed = self.filtered(
                lambda company: company.group_sales_invoicing_series
                != bool(vals["group_sales_invoicing_series"])
            )
        res = super().write(vals)
        changed._sync_series_invoice_sequences()
        return res

    def _sync_series_invoice_sequences(self):
        """Activate or archive the invoice series sequences of each company.

        It runs only when ``group_sales_invoicing_series`` really changes: the
        settings related field writes the company on every save, and syncing
        then would bring back a series the user archived on purpose. It only
        touches ``series.invoice.correlative`` sequences, so archived sequences
        of other codes (e.g. ``invoice.correlative``) stay as they are.

        Sequences without company are shared by every company (the
        ``invoice_correlative_rule`` record rule lets every company read them), so
        they follow the last company that changes the option: if one company
        disables series they are archived even if another one still uses
        them. Archiving does not stop the numbering, because ``next_by_id``
        does not filter by ``active``; the sequence just stops showing in the
        journal series selector.
        """
        for company in self:
            seqs = (
                self.env["ir.sequence"]
                .sudo()
                .with_context(active_test=False)
                .search(
                    [
                        ("code", "=", SERIES_INVOICE_CORRELATIVE_CODE),
                        ("company_id", "in", [company.id, False]),
                        ("active", "!=", company.group_sales_invoicing_series),
                    ]
                )
            )
            seqs.write({"active": company.group_sales_invoicing_series})
