# -*- coding: utf-8 -*-
from odoo import api, models


class AccountTaxInherit(models.Model):
    _inherit = "account.tax"

    @api.model
    def _load_pos_data_fields(self, config):
        fields_list = list(super()._load_pos_data_fields(config))
        if "fiscal_code" not in fields_list:
            fields_list.append("fiscal_code")
        return fields_list
