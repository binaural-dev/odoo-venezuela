from odoo import models, api, _
from odoo.tools.misc import formatLang
from odoo.tools.float_utils import float_round, float_is_zero
from odoo.exceptions import UserError


import logging

_logger = logging.getLogger(__name__)


class AccountTax(models.Model):
    _inherit = "account.tax"

    def _get_tax_totals_summary(
        self, base_lines, currency, company, cash_rounding=None
    ):
        """
        Extends the tax totals summary to include IGTF (Large Financial Transactions Tax) calculations.

        This method overrides the standard Odoo tax summary logic to calculate and append 
        IGTF-related data. It dynamically detects whether the source is an Invoice 
        (account.move) or a Sales Order (sale.order) and computes the tax amounts in 
        both local and foreign currencies based on the company's configuration and 
        the inverse exchange rate.

        :param list base_lines: List of dictionaries containing base lines for tax calculation.
        :param recordset currency: The document's primary currency (res.currency).
        :param recordset company: The company recordset used to retrieve IGTF settings.
        :param float cash_rounding: Optional parameter for cash rounding logic.

        :return: dict: Updated tax totals dictionary including an 'igtf' key with:
                    - apply_igtf (bool): Whether the tax is applicable.
                    - igtf_amount (float): Calculated tax amount in local currency.
                    - foreign_igtf_amount (float): Calculated tax amount in foreign currency.
                    - is_igtf_suggested (bool): Whether the amount is an informative suggestion.
        """
        
        res = super()._get_tax_totals_summary(base_lines, currency, company, cash_rounding)

        invoice = self.env["account.move"]
        order = False

        for base_line in base_lines:
            type_model = base_line["record"]._name
            if base_line["record"]._name == "account.move.line":
                invoice = base_line["record"].move_id
            if base_line["record"]._name == "sale.order.line":
                order = base_line["record"].order_id

        if not invoice:
            return self._igtf_add_order_summary(res, order, currency, company)

        apply_igtf = False
        igtf_show = False
        base_igtf = 0
        foreign_base_igtf = 0

        foreign_currency = invoice.company_id.currency_id
        
        float_igtf_percentage = self.env.company.igtf_percentage
        show_igtf_suggested_account_move =  self.env.company.show_igtf_suggested_account_move

        igtf_percentage = (float_igtf_percentage or 0) / 100
        
        # A draft has no payments: its IGTF base is 0 and it is not paid.
        # Do not read bi_igtf, payment_state, amount_total or
        # amount_total_signed: they are stored computed fields recomputed from
        # `_compute_amount`, and reading them from here (this function runs
        # inside `tax_totals`, which `_compute_amount` reads on drafts)
        # re-enters the computation with `tax_totals` protected and leaves the
        # residual at 0 (draft shown as "Paid").
        if invoice and invoice.state == "draft":
            _lines = invoice.line_ids.filtered(
                lambda line: line.display_type
                in (
                    "product",
                    "tax",
                    "rounding",
                    "non_deductible_tax",
                    "non_deductible_product",
                    "non_deductible_product_total",
                )
            )
            inv_total_signed = abs(sum(_lines.mapped("balance")))
            inv_total = abs(sum(_lines.mapped("amount_currency")))
            inv_bi_igtf = 0.0
            inv_foreign_bi_igtf = 0.0
            inv_payment_state = "not_paid"
        else:
            inv_total_signed = invoice.amount_total_signed
            inv_total = invoice.amount_total
            inv_bi_igtf = invoice.bi_igtf
            inv_foreign_bi_igtf = invoice.foreign_bi_igtf
            inv_payment_state = invoice.payment_state

        if inv_bi_igtf > 0.0:
            apply_igtf = True
            if invoice.currency_id.id != invoice.company_id.currency_id.id:
                base_igtf = abs(inv_foreign_bi_igtf)
                foreign_base_igtf = abs(inv_bi_igtf)
            else:
                base_igtf = abs(inv_bi_igtf)
                foreign_base_igtf = abs(inv_foreign_bi_igtf)
        else:
            if invoice.move_type == "out_invoice" and inv_payment_state == "not_paid":
                igtf_show = True

            if invoice.currency_id.id != invoice.company_id.currency_id.id:
                base_igtf = inv_total
                foreign_base_igtf = abs(inv_total_signed)
            else:
                base_igtf = abs(inv_total_signed)
                foreign_base_igtf = inv_total
                igtf_show = True

        base_igtf_free = 0.0
        foreign_base_igtf_free = 0.0
        if invoice.move_type == "out_invoice":
            if invoice.currency_id.id != invoice.company_id.currency_id.id:
                base_igtf_free = inv_total
                foreign_base_igtf_free = abs(inv_total_signed)
            else:
                base_igtf_free = abs(inv_total_signed)
                foreign_base_igtf_free = inv_total


        igtf_base_amount = base_igtf 
        igtf_foreign_base_amount = foreign_base_igtf 

        igtf_amount = igtf_base_amount * igtf_percentage 
        foreign_igtf_base_amount = igtf_foreign_base_amount * igtf_percentage 


        igtf_base_amount_free = base_igtf_free 
        igtf_foreign_base_amount_free = foreign_base_igtf_free 

        igtf_amount_free = igtf_base_amount_free * igtf_percentage 
        foreign_igtf_base_amount_free = igtf_foreign_base_amount_free * igtf_percentage 
        

        res["igtf"] = {}
        res["igtf"]["apply_igtf"] = apply_igtf
        res["igtf"]["igtf_show"] = igtf_show
        res["igtf"]["name"] = f"{float_igtf_percentage} %"

        res["igtf"]["igtf_base_amount"] = igtf_base_amount 
        res["igtf"]["formatted_igtf_base_amount"] = formatLang( 
            self.env, igtf_base_amount, currency_obj=currency
        )
        res["igtf"]["foreign_igtf_base_amount"] = igtf_foreign_base_amount 
        res["igtf"]["formatted_foreign_igtf_base_amount"] = formatLang( 
            self.env, igtf_foreign_base_amount, currency_obj=foreign_currency
        )

        res["igtf"]["igtf_amount"] = igtf_amount 
        res["igtf"]["formatted_igtf_amount"] = formatLang( 
             self.env, igtf_amount, currency_obj=currency
         )

        res["igtf"]["foreign_igtf_amount"] = foreign_igtf_base_amount 
        res["igtf"]["formatted_foreign_igtf_amount"] = formatLang( 
            self.env, foreign_igtf_base_amount, currency_obj=foreign_currency
        )

        res["amount_total_igtf"] = inv_total + igtf_amount
        res["formatted_amount_total_igtf"] = formatLang(
            self.env, res["amount_total_igtf"], currency_obj=currency
        )

        res["foreign_amount_total_igtf"] = abs(inv_total_signed) + foreign_igtf_base_amount
        res["formatted_foreign_amount_total_igtf"] = formatLang(
            self.env, res["foreign_amount_total_igtf"], currency_obj=foreign_currency
        )

        # Free-Form Values
        if invoice.move_type == "out_invoice": 
            res["igtf_free_form"] = {}
            res["igtf_free_form"]["show_igtf_suggested_account_move"] = show_igtf_suggested_account_move
            res["igtf_free_form"]["name"] = f"{float_igtf_percentage} %"

            res["igtf_free_form"]["igtf_base_amount_free"] = igtf_base_amount_free 
            res["igtf_free_form"]["formatted_igtf_base_amount_free"] = formatLang( 
                self.env, igtf_base_amount_free, currency_obj=currency
            )
            res["igtf_free_form"]["foreign_igtf_base_amount_free"] = igtf_foreign_base_amount_free 
            res["igtf_free_form"]["formatted_foreign_igtf_base_amount_free"] = formatLang( 
                self.env, igtf_foreign_base_amount_free, currency_obj=foreign_currency
            )

            res["igtf_free_form"]["igtf_amount_free"] = igtf_amount_free 
            res["igtf_free_form"]["formatted_igtf_amount_free"] = formatLang( 
                self.env, igtf_amount_free, currency_obj=currency
            )

            res["igtf_free_form"]["foreign_igtf_amount_free"] = foreign_igtf_base_amount_free 
            res["igtf_free_form"]["formatted_foreign_igtf_amount_free"] = formatLang( 
                self.env, foreign_igtf_base_amount_free, currency_obj=foreign_currency
            )

            res["igtf_free_form"]["amount_total_igtf_free"] = inv_total + igtf_amount_free
            res["igtf_free_form"]["formatted_amount_total_igtf_free"] = formatLang(
                self.env, res["igtf_free_form"]["amount_total_igtf_free"], currency_obj=currency
            )

            res["igtf_free_form"]["foreign_amount_total_igtf_free"] = inv_total_signed + foreign_igtf_base_amount_free
            res["igtf_free_form"]["formatted_foreign_amount_total_igtf_free"] = formatLang(
                self.env, res["igtf_free_form"]["foreign_amount_total_igtf_free"], currency_obj=foreign_currency
            )



        return res

    @api.model
    def _igtf_add_order_summary(self, res, order, currency, company):
        """Add the 'igtf' values of a document that is not an invoice.

        Only sale orders get a suggested IGTF, when the company enables
        "Show in Sale Order" (show_igtf_suggested_sale_order): the percentage
        applied to the order total, in the order currency (total_amount_currency)
        and in the company currency (total_amount). Any other document (purchase
        orders, an order of a company without the setting) keeps the keys the
        widgets read, with the IGTF rows hidden.

        :param dict res: tax totals summary computed by super().
        :param recordset order: sale.order of the base lines, or False.
        :param recordset currency: document currency (res.currency).
        :param recordset company: company of the document (res.company).
        :return: dict: `res` with the 'igtf' key and the totals with IGTF.
        """
        company = order.company_id if order else company
        company_currency = company.currency_id
        percentage = company.igtf_percentage or 0.0
        show = bool(order) and company.show_igtf_suggested_sale_order

        base_amount = res.get("total_amount_currency", 0.0) if show else 0.0
        foreign_base_amount = res.get("total_amount", 0.0) if show else 0.0
        igtf_amount = currency.round(base_amount * percentage / 100)
        foreign_igtf_amount = company_currency.round(foreign_base_amount * percentage / 100)

        res["igtf"] = {
            "apply_igtf": False,
            "igtf_show": show,
            "name": f"{percentage} %",
            "igtf_base_amount": base_amount,
            "formatted_igtf_base_amount": formatLang(
                self.env, base_amount, currency_obj=currency
            ),
            "foreign_igtf_base_amount": foreign_base_amount,
            "formatted_foreign_igtf_base_amount": formatLang(
                self.env, foreign_base_amount, currency_obj=company_currency
            ),
            "igtf_amount": igtf_amount,
            "formatted_igtf_amount": formatLang(
                self.env, igtf_amount, currency_obj=currency
            ),
            "foreign_igtf_amount": foreign_igtf_amount,
            "formatted_foreign_igtf_amount": formatLang(
                self.env, foreign_igtf_amount, currency_obj=company_currency
            ),
        }
        res["amount_total_igtf"] = base_amount + igtf_amount
        res["formatted_amount_total_igtf"] = formatLang(
            self.env, res["amount_total_igtf"], currency_obj=currency
        )
        res["foreign_amount_total_igtf"] = foreign_base_amount + foreign_igtf_amount
        res["formatted_foreign_amount_total_igtf"] = formatLang(
            self.env, res["foreign_amount_total_igtf"], currency_obj=company_currency
        )
        return res
