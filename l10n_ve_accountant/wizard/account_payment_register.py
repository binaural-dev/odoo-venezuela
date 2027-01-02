from collections import defaultdict
from odoo import api, fields, models, _
from odoo.exceptions import UserError
from odoo.tools import float_compare
import logging
_logger = logging.getLogger(__name__)

class AccountPaymentRegister(models.TransientModel):
    _name = "account.payment.register"
    _inherit = ["account.payment.register", "l10n_ve.payment.date.check.mixin"]

    def default_alternate_currency(self):
        """
        This method is used to get the foreign currency of the company and set it as the default value of the foreign currency field

        Returns
        -------
        type = int
            The id of the foreign currency of the company

        """
        alternate_currency = self.env.company.foreign_currency_id.id
        if alternate_currency:
            return alternate_currency
        return False

    foreign_currency_id = fields.Many2one(
        "res.currency",
        default=default_alternate_currency,
    )

    foreign_rate = fields.Float(
        help="The rate of the payment",
        digits="Tasa",
        compute="_compute_rates",
        store=True, 
    )
    
    foreign_rate_display = fields.Float(
        help="The rate of the payment",
        digits="Tasa",
        compute="_compute_foreign_rate_display",
        string="Foreign Rate Display",
        store=False,
    )
    @api.depends('currency_id', 'payment_date')
    def _compute_foreign_rate_display(self):
        """
        Muestra solo el valor numérico de la tasa de la moneda seleccionada en el campo Importe.
        """
        Rate = self.env["res.currency.rate"]
        for payment in self:
            if payment.currency_id:
                currency_id = payment.currency_id.id
                if currency_id == payment.company_id.currency_id.id:
                    currency_id = payment.company_id.foreign_currency_id.id
                
                rate_values = Rate.compute_rate(
                    currency_id, payment.payment_date
                )
                payment.foreign_rate_display = rate_values.get("foreign_rate", 0.0)
            else:
                payment.foreign_rate_display = 0.0

    foreign_inverse_rate = fields.Float(
        help=(
            "Rate that will be used as factor to multiply of the foreign currency for the payment "
            "and the moves created by the wizard."
        ),
        digits=(16, 15),
        compute="_compute_rates",
        store=True,
    )
    base_currency_is_vef = fields.Boolean(
        default=lambda self: self.env.company.currency_id.is_venezuelan_bolivar()
    )

    indexaxion_payment_mode = fields.Selection(
        related='company_id.indexaxion_payment_mode'
    )

    indexed_default = fields.Boolean(default=lambda self: self.env.company.indexed_default, string="Payment indexed")
    l10n_ve_indexed_chosen = fields.Boolean(string="Indexation chosen by the user")
    l10n_ve_indexed_choice = fields.Boolean(string="Indexation chosen")

    @api.depends("currency_id", "indexed_default", "payment_date")
    def _compute_rates(self):
        """
        Compute the currency and compute the foreign rate
        """
        Rate = self.env["res.currency.rate"]
        for payment in self:
            if not bool(payment.currency_id):
                return
            currency_to_use = payment.currency_id.id if payment.currency_id != payment.company_id.currency_id else payment.company_id.foreign_currency_id.id
            rate_values = Rate.compute_rate(
                currency_to_use, payment._get_conversion_date()
            )
            payment.foreign_rate = rate_values.get("foreign_rate", 0.0)
            payment.foreign_inverse_rate = rate_values.get("foreign_inverse_rate", 0.0)
            

    @api.onchange("foreign_rate")
    def _onchange_foreign_rate(self):
        """
        Onchange the foreign rate and compute the foreign inverse rate
        """
        Rate = self.env["res.currency.rate"]
        for payment in self:
            if not bool(payment.foreign_rate):
                return

            payment.foreign_inverse_rate = Rate.compute_inverse_rate(
                payment.foreign_rate
            )

    @api.constrains("payment_date")
    def _check_payment_date_not_in_future(self):
        self._l10n_ve_check_payment_date_not_in_future("payment_date")

    @api.onchange("payment_date")
    def _onchange_invoice_date(self):
        """
        Onchange the invoice date and compute the foreign rate
        """
        Rate = self.env["res.currency.rate"]
        for payment in self:
            if not bool(payment.payment_date):
                return
            rate_values = Rate.compute_rate(
                payment.foreign_currency_id.id, payment._get_conversion_date()
            )
            payment.update(rate_values)

    def _get_conversion_date(self):
        """Date of the rate the wizard converts with: always the payment date, since a payment
        in a foreign currency is always indexed. Kept as a hook: other modules (e.g.
        binaural_payment_multi_subsidiary) call or override it."""
        return self.payment_date

    def _l10n_ve_indexed_choice_applies(self):
        """The "Payment indexed" box is a real choice only for a Bs. payment of foreign
        currency documents; any other payment is indexed."""
        self.ensure_one()
        comp_curr = self.company_currency_id
        return bool(
            self.currency_id == comp_curr
            and self.line_ids
            and all(line.currency_id != comp_curr for line in self.line_ids)
        )

    def _l10n_ve_fixed_invoice_rate(self):
        """Non-indexed payment: only a Bs. payment of foreign currency documents with the box
        unchecked; any other payment is indexed. It pays the Bs. of issue and settles the
        foreign currency at the documents' rate, with no exchange difference in Bs. The payment
        keeps the alternate rate of its date, so the alternate difference is recorded as usual."""
        self.ensure_one()
        return not self.indexed_default and self._l10n_ve_indexed_choice_applies()

    @api.onchange("currency_id", "line_ids")
    def _onchange_l10n_ve_fixed_invoice_rate(self):
        """Where the choice applies, the box shows what the user chose (kept in
        l10n_ve_indexed_choice), or the company's choice if the user has not chosen yet;
        elsewhere the payment is shown as indexed. So in "To be agreed", switching to a
        foreign currency journal and back to Bs. keeps the user's choice."""
        for wizard in self:
            if not wizard._l10n_ve_indexed_choice_applies():
                wizard.indexed_default = True
            elif wizard.l10n_ve_indexed_chosen:
                wizard.indexed_default = wizard.l10n_ve_indexed_choice
            else:
                wizard.indexed_default = wizard.company_id.indexed_default

    @api.onchange("indexed_default")
    def _onchange_l10n_ve_indexed_choice(self):
        """Keeps the box's value while it is a real choice, to restore it after a currency change."""
        for wizard in self:
            if wizard._l10n_ve_indexed_choice_applies():
                wizard.l10n_ve_indexed_chosen = True
                wizard.l10n_ve_indexed_choice = wizard.indexed_default

    @api.depends("indexed_default")
    def _compute_amount(self):
        return super()._compute_amount()

    @api.onchange("amount", "payment_date")
    def _onchange_amount(self):
        super(AccountPaymentRegister,self)._onchange_amount()


    def _convert_to_wizard_currency(self, installments):
        self.ensure_one()
        conversion_date = self._get_conversion_date()
        invoice_dates = set(
            self.line_ids.move_id.filtered(
                lambda m: m.is_invoice(include_receipts=True)
            ).mapped('invoice_date')
        )
        same_date_as_invoice = len(invoice_dates) == 1 and self.payment_date in invoice_dates

        total_per_currency = defaultdict(lambda: {
            'amount_residual': 0.0,
            'amount_residual_currency': 0.0,
        })
        for installment in installments:
            line = installment['line']
            total_per_currency[line.currency_id]['amount_residual'] += installment['amount_residual']
            total_per_currency[line.currency_id]['amount_residual_currency'] += installment['amount_residual_currency']

        total_amount = 0.0
        wizard_curr = self.currency_id
        comp_curr = self.company_currency_id
        for currency, amounts in total_per_currency.items():
            amount_residual = amounts['amount_residual']
            amount_residual_currency = amounts['amount_residual_currency']
            if currency == wizard_curr:
                total_amount += amount_residual_currency
            elif currency != comp_curr and wizard_curr == comp_curr:
                if self._l10n_ve_fixed_invoice_rate() or same_date_as_invoice:
                    total_amount += amount_residual
                else:
                    total_amount += currency._convert(
                        amount_residual_currency, comp_curr, self.company_id, conversion_date,
                    )
            elif currency == comp_curr and wizard_curr != comp_curr:
                total_amount += comp_curr._convert(
                    amount_residual, wizard_curr, self.company_id, conversion_date,
                )
            else:
                total_amount += comp_curr._convert(
                    amount_residual, wizard_curr, self.company_id, conversion_date,
                )
        return total_amount

    def _create_payment_vals_from_wizard(self, batch_result):
        """
        This method is used to add the foreign rate and the foreign inverse rate to the payment
        values that are used to create the payment from the wizard.
        """
        payment_vals = super()._create_payment_vals_from_wizard(batch_result)
        payment_vals.update(
            {
                "foreign_rate": self.foreign_rate,
                "foreign_inverse_rate": self.foreign_inverse_rate,
            }
        )

        return payment_vals

    def action_create_payments(self):
        for wizard in self:
            if float_compare(wizard.amount, 0.0, precision_rounding=wizard.currency_id.rounding) == 0:
                raise UserError(_("The amount to pay cannot be 0.0."))
        return super().action_create_payments()

    def _reconcile_payments(self, to_process, edit_mode=False):
        # Non-indexed Bs. payment: Odoo's forced rate (`forced_rate_from_register_payment`) is the
        # invoice's one, so the Bs. settle the foreign currency at the issue rate. The invoices of
        # a payment share the rate (account.move.action_force_register_payment), so any of them
        # gives it. Only foreign currency invoices: in the company currency the rate is always 1.
        # A rate Odoo already forced (payment difference written off to the exchange account,
        # "Mark as fully paid") is kept: it settles the whole document and sends the
        # difference to the exchange difference, as the user chose.
        if len(self) == 1 and self._l10n_ve_fixed_invoice_rate():
            for vals in to_process:
                invoice = vals['to_reconcile'].move_id.filtered(
                    lambda move: move.currency_id != self.company_currency_id
                )[:1]
                if 'rate' not in vals and invoice.invoice_currency_rate:
                    vals['rate'] = invoice.invoice_currency_rate
        return super()._reconcile_payments(to_process, edit_mode=edit_mode)
