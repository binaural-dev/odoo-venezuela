from odoo import _, api, fields, models
from odoo.tools import float_is_zero, float_compare
from odoo.exceptions import UserError


class IGTFUtils(models.AbstractModel):
    _name = "l10n_ve_igtf.utils"
    _description = "IGTF Shared Utilities"

    @api.model
    def calculate_igtf_for_payment(
        self, invoice, amount_payment, payment_currency,
        payment_date, company=None, base=False, indexed_default=True
    ):
        company = company or self.env.company
        currency = invoice.currency_id
        precision = currency.rounding
        date_conver = payment_date if indexed_default else invoice.invoice_date

        due_amount = invoice.amount_residual  # ya está en currency
        if payment_currency == currency:
            payment_amount = amount_payment
        else:
            payment_amount = payment_currency._convert(
                amount_payment, currency, company, date_conver,
            )

        principal_amount = min(payment_amount, due_amount)
        igtf_unrounded = principal_amount * (company.igtf_percentage / 100)

        igtf_top = invoice.igtf_top_aply
        alter_bi_igtf = invoice.alter_bi_igtf
        igtf = igtf_unrounded
        invoice_residual = due_amount

        if not float_is_zero(igtf, precision_rounding=precision) and igtf_top == invoice_residual:
            return 0.0

        residual_igtf = igtf_top - alter_bi_igtf

        if float_compare(residual_igtf, 0.0, precision_rounding=precision) == 0.0:
            return 0.0

        # `igtf` is in the invoice currency, but `igtf_top_aply` and
        # `alter_bi_igtf` (and therefore `residual_igtf`) are in Bs. Clipping
        # `igtf` with that residual is only valid if the invoice is in Bs.; on a
        # foreign-currency invoice it compared USD/EUR against Bs. (never clipped, or with
        # a negative residual from rate differences it left a negative IGTF).
        # In foreign currency the cap is already given by `principal_amount = min(payment, balance)`: the
        # total IGTF does not exceed % x total because the principal does not exceed the balance.
        if (
            currency == invoice.company_id.currency_id
            and igtf > residual_igtf
            and not float_is_zero(residual_igtf, precision_rounding=precision)
        ):
            igtf = residual_igtf

        if float_compare(igtf_top, 0.0, precision_rounding=precision) >= 0.0 \
                and float_compare(igtf, igtf_top, precision_rounding=precision) > 0.0:
            return 0.0

        if not base:
            if payment_currency == currency:
                return igtf
            return currency._convert(igtf, payment_currency, company, date_conver)
        return igtf

    @api.model
    def check_advance_config(self, company, partner, is_customer, need_account=True):
        """Warns with a clear message if what is needed to leave a balance as an
        advance is missing: the company's advance journal and the partner's advance
        account. It is called BEFORE creating the payment or the cross, so as not to leave anything
        half-done or show a technical database error."""
        missing = []
        if not company.advance_payment_igtf_journal_id:
            missing.append(_(
                "the advance payment journal of the company %(company)s "
                "(Accounting settings > IGTF > Advance Payment)",
                company=company.display_name,
            ))
        if need_account:
            account = (
                partner.default_advance_customer_account_id if is_customer
                else partner.default_advance_supplier_account_id
            )
            if not account:
                missing.append(_(
                    "the %(kind)s advance account of %(partner)s (partner form)",
                    kind=_("customer") if is_customer else _("supplier"),
                    partner=partner.display_name or "",
                ))
        if missing:
            raise UserError(_(
                "The payment leaves a balance that must be kept as an advance, but "
                "%(missing)s is not configured. Configure it, or choose 'Mark as fully "
                "paid' to send the difference to an adjustment account.",
                missing=_(" and ").join(missing),
            ))

    @api.model
    def igtf_for_principal(self, invoice, principal, payment_currency, payment_date,
                           company=None, indexed_default=True, rounded=True):
        """IGTF (in the payment currency) of paying `principal` of the invoice.

        `principal` is the AMOUNT credited to the debt, without IGTF. The IGTF is
        `principal x %`, never a % of the amount with IGTF included. The payment that closes
        the invoice charges what is missing to reach the cap (% x total), so that
        the IGTF of all payments adds up exactly to the % of the invoice even if
        each payment is rounded separately.
        """
        company = company or invoice.company_id
        currency = invoice.currency_id
        if not principal or principal <= 0:
            return 0.0
        date_conver = payment_date if indexed_default else invoice.invoice_date
        convert = currency._convert
        if payment_currency == currency:
            principal_inv, tolerance = principal, currency.rounding
        else:
            principal_inv = payment_currency._convert(principal, currency, company, date_conver)
            tolerance = max(currency.rounding, payment_currency._convert(
                payment_currency.rounding, currency, company, date_conver))
        cap, charged = invoice._igtf_cap_state()
        remaining = max(cap - charged, 0.0)
        due = abs(invoice.amount_residual)
        if principal_inv >= due - tolerance:
            igtf_inv = remaining  # closes the invoice: what is missing from the cap
        else:
            igtf_inv = min(currency.round(principal_inv * (company.igtf_percentage or 0.0) / 100.0), remaining)
        if payment_currency != currency:
            igtf_inv = convert(igtf_inv, payment_currency, company, date_conver)
        return payment_currency.round(igtf_inv) if rounded else igtf_inv

    @api.model
    def _convert_to_company_currency(self, from_currency, amount, date, company, invoice_currency=None):
        company_currency = company.currency_id
        if from_currency == company_currency and invoice_currency == company_currency:
            return amount
        elif from_currency == company_currency and invoice_currency and invoice_currency != company_currency:
            return invoice_currency._convert(amount, company_currency, company, date or fields.Date.context_today(self))
        else:
            return from_currency._convert(amount, company_currency, company, date or fields.Date.context_today(self))

    @api.model
    def _convert_to_external_currency(self, from_currency, amount, date, company):
        company_currency = company.currency_id
        return company_currency._convert(amount, from_currency, company, date or fields.Date.context_today(self))

    @api.model
    def get_moves_from_context(self):

        ids=self.env.context.get("active_id") or self.env.context.get("active_ids")
        if isinstance(ids, int):
            return self.env["account.move"].browse([ids])
        else:
            move_lines = self.env["account.move.line"].browse(ids)
            return set(move_lines.mapped("move_id"))
