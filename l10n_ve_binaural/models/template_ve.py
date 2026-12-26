# Part of Odoo. See LICENSE file for full copyright and licensing details.
from odoo import models, fields, api, _
from odoo.addons.account.models.chart_template import template


class AccountChartTemplate(models.AbstractModel):
    _inherit = "account.chart.template"

    # Odoo busca los CSV de la plantilla por su código:
    # data/template/<modelo>-ve_binaural.csv (account.chart.template._parse_csv).

    @template("ve_binaural")
    def _get_ve_binaural_template_data(self):
        return {
            "code_digits": "7",
            "property_account_receivable_id": "account_activa_account_1122001",
            "property_account_payable_id": "account_activa_account_2122001",
            "name": _("Venezuela - Binaural"),
        }

    @template("ve_binaural", "res.company")
    def _get_ve_binaural_res_company(self):
        return {
            self.env.company.id: {
                "account_fiscal_country_id": "base.ve",
                "bank_account_code_prefix": "1113",
                "cash_account_code_prefix": "1111",
                "transfer_account_code_prefix": "1129003",
                "account_default_pos_receivable_account_id": "account_activa_account_1122003",
                "income_currency_exchange_account_id": "account_activa_account_9212003",
                "expense_currency_exchange_account_id": "account_activa_account_9113006",
                "account_sale_tax_id": "tax1sale",
                "account_purchase_tax_id": "tax1purchase",
                # Odoo 19 ya no lee property_account_*_categ_id de los datos de la
                # plantilla: las cuentas por defecto de las categorías de producto
                # salen de estos campos de la compañía (chart_template._post_load_data).
                "expense_account_id": "account_activa_account_7151001",
                "income_account_id": "account_activa_account_5111001",
            },
        }

    @template("ve_binaural", "account.journal")
    def _get_ve_binaural_account_journal(self):
        # Odoo 19 ya no crea un diario de efectivo en la plantilla genérica
        # (solo banco). Las compañías venezolanas lo usan desde el primer día.
        return {
            "cash": {
                "name": "Cash",
                "name@es": "Efectivo",
                "type": "cash",
                "code": "CSH",
                "show_on_dashboard": True,
                "sequence": 8,
            },
        }
