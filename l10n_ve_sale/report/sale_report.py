from lxml import etree
from odoo import fields, models, _, api
from odoo.tools import SQL


class SaleReport(models.Model):
    _inherit = 'sale.report'

    foreign_currency_id = fields.Many2one(comodel_name='res.currency', readonly=True)
    foreign_untaxed_total = fields.Monetary(string="Foreign Untaxed Total", readonly=True, currency_field='foreign_currency_id')
    foreign_total_billed = fields.Monetary(string="Foreign Total Billed", readonly=True, currency_field='foreign_currency_id')

    def _select_dict(self, table):
        """Alternate currency measures, on the query of the sales analysis of Odoo 20."""
        subtotal = table.foreign_subtotal
        return super()._select_dict(table) | {
            "foreign_untaxed_total": SQL("SUM(%s)", subtotal),
            "foreign_total_billed": SQL(
                "SUM(%s + (%s / COALESCE(NULLIF(%s, 0.0), 1.0) * (%s - %s)))",
                subtotal, subtotal, table.price_subtotal, table.price_total, table.price_subtotal,
            ),
            "foreign_currency_id": SQL(
                "COALESCE(%s, %s)",
                table.order_id.foreign_currency_id,
                table.order_id.company_id.foreign_currency_id,
            ),
        }

    def _groupby_list(self, table):
        """The company's alternate currency is the fallback of the order's one."""
        return super()._groupby_list(table) + [table.order_id.company_id.foreign_currency_id]

    @api.model
    def get_view(self, view_id=None, view_type="form", **options):
        foreign_currency_id = self.env.company.foreign_currency_id
        res = super().get_view(view_id, view_type, **options)

        if foreign_currency_id and view_type == "pivot":
            foreign_currency_name = foreign_currency_id.name
            doc = etree.XML(res["arch"])
            foreign_total_billed = doc.xpath("//field[@name='foreign_total_billed']")
            if foreign_total_billed:
                foreign_total_billed[0].set("string", _("Total") + " " + foreign_currency_name)
            
            foreign_untaxed_total = doc.xpath("//field[@name='foreign_untaxed_total']")
            if foreign_untaxed_total:
                foreign_untaxed_total[0].set("string", _("Subtotal") + " " + foreign_currency_name)

            res["arch"] = etree.tostring(doc, encoding="unicode")
                
        return res
