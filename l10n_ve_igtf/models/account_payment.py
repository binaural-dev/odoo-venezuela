from odoo import api, models, fields, _, Command
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_is_zero , float_compare, SQL , float_round

import logging

_logger = logging.getLogger(__name__)


class AccountPaymentAndIgtf(models.Model):
    _inherit = "account.payment"

    is_advance_payment = fields.Boolean(
        help="Check this box if this payment is an advance payment",
    )

    advanced_move_ids = fields.One2many(
        "account.move",
        "origin_payment_advanced_payment_id",
        string="Asientos de Anticipo",
        domain=[('move_type', '=', 'entry'), ('state', 'not in', ('draft', 'cancel'))],
        help="Anticipos (account.move) aplicados a este pago.",
        copy=False,
    )

    is_igtf_on_foreign_exchange = fields.Boolean(
        string="IGTF on Foreign Exchange?",
        help="IGTF on Foreign Exchange",
        compute="_compute_is_igtf",
        store=True,
    )

    igtf_percentage = fields.Float(
        string="IGTF Percentage",
        compute="_compute_igtf_percentage",
        help="IGTF Percentage",
        store=True,
    )

    igtf_amount = fields.Float(
        string="IGTF Amount",
        help="IGTF Amount",
    )

    payment_from_wizard = fields.Boolean()

    journal_is_igtf = fields.Boolean(related="journal_id.is_igtf")

    destination_account_id_domain = fields.Char(
        compute="_compute_destination_account_id_domain"
    )

    invoices_origin_ids = fields.Many2many('account.move', string='Invoices Origin')

    def _get_default_keep_alter(self):
        # Solo los anticipos usan el check: Activo y Mixto nacen marcado (histórico), Desactivado desmarcado.
        # Los pagos que no son anticipo siempre nacen desmarcados (las retenciones lo fijan por su cuenta).
        return (bool(self.env.context.get("default_is_advance_payment"))
                and self.env.company.revalorize_alter_mode != "inactive")

    revalorize_alter_mode = fields.Selection(related="company_id.revalorize_alter_mode")

    # El nombre se conserva (migraciones, otros módulos y clientes); solo cambia la etiqueta.
    # Marcado = conserva el monto alterno histórico; desmarcado = tasa de la fecha mayor.
    keep_alter_value_vef = fields.Boolean(
        'Keep historic alternate amount', default=_get_default_keep_alter)

    @api.model_create_multi
    def create(self, vals_list):
        # Un pago creado por código (app móvil, importaciones) no trae el contexto del formulario:
        # se decide aquí, con los valores del propio pago. Si el campo viene en los valores
        # (retenciones, formularios) se respeta tal cual.
        for vals in vals_list:
            if "keep_alter_value_vef" in vals:
                continue
            company = self.env["res.company"].browse(vals.get("company_id")) if vals.get("company_id") else self.env.company
            is_advance = vals.get("is_advance_payment", self.env.context.get("default_is_advance_payment"))
            vef = not vals.get("currency_id") or vals["currency_id"] == company.currency_id.id
            vals["keep_alter_value_vef"] = bool(is_advance) and vef and company.revalorize_alter_mode != "inactive"
        return super().create(vals_list)

    def copy_data(self, default=None):
        """A duplicate on an IGTF journal is a new payment, so it must be an advance.

        Without an advance account for the contact the duplicate is left as the original,
        so duplicating never fails because of it.
        """
        default = dict(default or {})
        vals_list = super().copy_data(default=default)
        if "is_advance_payment" in default:
            return vals_list
        for payment, vals in zip(self, vals_list):
            journal = self.env["account.journal"].browse(vals.get("journal_id"))
            if payment.is_advance_payment or not journal.is_igtf:
                continue
            is_customer = payment.partner_type == "customer"
            if not payment.partner_id._get_advance_account(is_customer, payment.company_id):
                continue
            vals["is_advance_payment"] = True
            # Let the compute pick the advance account instead of copying the current one
            vals.pop("destination_account_id", None)
        return vals_list

    @api.onchange('currency_id','date')
    def _onchange_keep_alter_value_vef(self):
        for rec in self:
            if rec.currency_id != rec.company_id.currency_id:
                rec.keep_alter_value_vef = False

    @api.onchange('is_advance_payment')
    def _onchange_is_advance_keep_alter(self):
        for rec in self:
            rec.keep_alter_value_vef = (
                rec.is_advance_payment and rec.currency_id == rec.company_id.currency_id
                and rec.company_id.revalorize_alter_mode != "inactive")

    @api.onchange('journal_id','is_advance_payment')
    def _onchange_journal_id(self):
        """A payment typed in with an IGTF journal can only be an advance, so mark it instead of
        rejecting it. This is an onchange on purpose: the register payment wizard creates regular
        (non advance) payments with IGTF journals and must keep doing so.
        """
        for rec in self:
            if not rec.journal_id.is_igtf:
                continue
            rec.is_advance_payment = True
            if rec.partner_id and rec.destination_account_id and not rec.destination_account_id.is_advance_account:
                raise UserError(_(
                    "The selected journal is configured for IGTF, so the payment must be an advance. "
                    "Set an advance account on the contact or in the accounting settings."
                ))


    @api.depends(
        "partner_id", "partner_type",  "is_advance_payment", "company_id"
    )
    def _compute_destination_account_id(self):

        for payment in self:
            if payment.partner_id:
                customer_account = payment.partner_id._get_advance_account(True, payment.company_id).id
                supplier_account = payment.partner_id._get_advance_account(False, payment.company_id).id

                if payment.is_advance_payment:
                    if payment.partner_type == "customer" and customer_account:
                        payment.destination_account_id = customer_account 
                        return
                    elif payment.partner_type == "supplier" and supplier_account:
                        payment.destination_account_id = supplier_account
                        return
                
                return super(AccountPaymentAndIgtf, self)._compute_destination_account_id()

    def _seek_for_lines(self):
        """Helper used to dispatch the journal items between:
        - The lines using the temporary liquidity account.
        - The lines using the counterpart account.
        - The lines being the write-off lines.
        :return: (liquidity_lines, counterpart_lines, writeoff_lines)

        this method is overriden to allow the use of advance payment accounts in counterpart lines
        the counterpart lines are the lines that are not liquidity lines and not writeoff lines

        """
        self.ensure_one()

        liquidity_lines = self.env["account.move.line"]
        counterpart_lines = self.env["account.move.line"]
        writeoff_lines = self.env["account.move.line"]

        for line in self.move_id.line_ids:
            if line.account_id in self._get_valid_liquidity_accounts():
                liquidity_lines += line

            elif (
                line.account_id.account_type in ("asset_receivable", "liability_payable", "liability_current", "asset_current")
                or line.partner_id == line.company_id.partner_id
            ):
                counterpart_lines = line

            else:
                writeoff_lines += line

        return liquidity_lines, counterpart_lines, writeoff_lines

    @api.depends("partner_id")
    def _compute_igtf_percentage(self):
        for payment in self:
            payment.igtf_percentage = payment.env.company.igtf_percentage

    @api.depends("journal_id")
    def _compute_is_igtf(self):
        for payment in self:
            payment.is_igtf_on_foreign_exchange = False
            if payment.journal_id.is_igtf and payment.journal_id.currency_id and payment.journal_id.currency_id != self.env.ref("base.VEF"):
                payment.is_igtf_on_foreign_exchange = True
                   
    def _prepare_move_line_default_vals(self, write_off_line_vals=None, force_balance=None):
        """Prepare default move line values for a payment.

        Override: IGTF lines are NOT generated if the reconciled invoice's
        journal has is_purchase_international = True.
        """
        for rec in self:
            # El balance forzado se descarta solo en los pagos del wizard: ahí
            # el core lo saca del residual de la factura y un pago indexado va
            # a la tasa de su fecha. Un pago creado fuera del wizard con su
            # propio balance (el cierre del PdV de una caja en otra moneda, con
            # lo cobrado a la tasa de la caja) lo conserva.
            vals = super(AccountPaymentAndIgtf, self)._prepare_move_line_default_vals(
                write_off_line_vals,
                force_balance=None if rec.payment_from_wizard else force_balance,
            )

            
            if rec.payment_from_wizard:
                move_ids = rec.invoices_origin_ids
                if rec.igtf_percentage and rec.igtf_amount > 0.0 :
                    # Check if any of the related invoices belongs to an
                    # international purchase journal — in that case, skip IGTF.
                    
                    is_international = any(
                        m.journal_id.is_purchase_international for m in move_ids
                    )
                    if not is_international:
                        rec._create_igtf_moves_in_payments(vals, write_off_line_vals)
                if rec.igtf_amount <= 0.0: #Nativo
                    total_base_residual = abs(sum(rec.invoices_origin_ids.mapped('amount_residual_signed')))
                    if write_off_line_vals:
                        
                        rec._fix_writeoff_balance(vals, write_off_line_vals)
                    else:
                        fechas_lista = set(rec.invoices_origin_ids.mapped('invoice_date'))
                        conversion_date = rec.env.context.get('l10n_ve_conversion_date') or rec.date
                        if (
                            len(fechas_lista) == 1
                            and conversion_date in fechas_lista
                            and rec._same_date_payment_covers_residual(
                                abs(vals[0]['balance']), total_base_residual, conversion_date,
                            )
                        ):

                            # FIX balances when diference is decimal
                           
                            # The sign follows the money direction (payment_type), not the
                            # partner type: a refund (NC) paid to a customer is outbound and
                            # one received from a supplier is inbound.
                            sign = 1 if rec.payment_type == "inbound" else -1
                            vals[0].update({"balance": sign * total_base_residual})
                            vals[1].update({"balance": -sign * total_base_residual})

            return vals
    
    def _igtf_is_skipped(self):
        """Whether the payment was flagged not to apply IGTF. Extension point: other
        modules (e.g. binaural_operative_igtf) override it. The advance cross asks it
        before computing any IGTF."""
        self.ensure_one()
        return False

    def calculate_igtf_for_payment(self, invoice, amount_payment, payment_currency, payment_date, base=False):
        conversion_date = self.env.context.get('l10n_ve_conversion_date') or payment_date
        return self.env["l10n_ve_igtf.utils"].calculate_igtf_for_payment(
            invoice, amount_payment, payment_currency, conversion_date,
            company=self.company_id, base=base,
        )

    def convert_to_company_currency(self, from_currency, amount, date=False, invoice_currency=False):
        self.ensure_one()
        return self.env["l10n_ve_igtf.utils"]._convert_to_company_currency(
            from_currency, amount, date, self.company_id, invoice_currency=invoice_currency,
        )

    def convert_to_external_currency(self, from_currency, amount, date=False):
        self.ensure_one()
        return self.env["l10n_ve_igtf.utils"]._convert_to_external_currency(
            from_currency, amount, date, self.company_id,
        )

        
    def _create_igtf_moves_in_payments(self, vals, write_off_line_vals = False):
        
        igtf_account = self.partner_id._get_advance_account(
            self.partner_type == "customer", self.company_id
        ).id
        if self.env.context.get("from_pos", False):
            return

        for payment in self:
            if payment.igtf_amount > 0.0:
                if payment.payment_type == "inbound":
                    vals_igtf = [x for x in vals if x["account_id"] == igtf_account]
                    if not vals_igtf:
                        payment._prepare_inbound_move_line_igtf_vals(vals, write_off_line_vals)

                if payment.payment_type == "outbound":
                    vals_igtf = [x for x in vals if x["account_id"] == igtf_account]
                    if not vals_igtf:
                        payment._prepare_outbound_move_line_igtf_vals(vals,write_off_line_vals)

    def _fix_writeoff_balance(self, vals, write_off_line_vals):
        """Force counterpart line to match the invoices' actual residual
        in company currency, and adjust the write-off to keep the entry
        balanced. Mirrors the residual-based adjustment in
        _prepare_inbound_move_line_igtf_vals for the non-IGTF case,
        preventing descuadres between individual conversion in the
        wizard and aggregate _convert in the payment lines.
        """
         
        for rec in self:
            if not write_off_line_vals or len(vals) < 3:
                continue
            comp_curr = rec.company_id.currency_id
            currency = rec.currency_id

            # Current counterpart balance and its direction
            cpart = vals[1]
            current = cpart.get('balance', 0) or (cpart.get('debit', 0) - cpart.get('credit', 0))

            # Actual residual in company currency from the invoices
            invoice_residual = sum(rec.invoices_origin_ids.mapped('amount_residual_signed'))
            residual_abs = abs(invoice_residual) if invoice_residual else 0.0

            # Preserve the sign of the current counterpart line
            expected = -invoice_residual if invoice_residual else 0.0

            diff = expected - current
            if comp_curr.is_zero(diff):
                continue
            # Only absorb rounding-level gaps here (the wizard's per-installment
            # conversion vs. the payment's own aggregate _convert landing a cent
            # apart) -- a real partial payment settled via write-off produces a
            # much larger, intentional diff that must NOT be forced to the full
            # invoice residual; leave the wizard/core's own already-correct
            # values alone in that case.
            conversion_date = rec.env.context.get('l10n_ve_conversion_date') or rec.date
            # The criterion in the payment currency only applies on the same day as the
            # invoice; with different dates the strict tolerance in Bs. remains.
            invoice_dates = set(rec.invoices_origin_ids.mapped('invoice_date'))
            same_date = len(invoice_dates) == 1 and conversion_date in invoice_dates
            if same_date:
                covers = rec._same_date_payment_covers_residual(
                    abs(current), residual_abs, conversion_date,
                    payment_amount=abs(cpart.get('amount_currency', 0.0)),
                    bs_tolerance=comp_curr.rounding,
                )
            else:
                covers = rec._is_same_within_rounding(current, expected, comp_curr)
            if not covers:
                continue

            # Force counterpart to match the invoice residual (solo balance)
            cpart['balance'] = expected
            # Recalculate amount_currency from the forced balance
            amt = comp_curr._convert(
                abs(expected), currency, rec.company_id, conversion_date,
            )
            cpart['amount_currency'] = amt if expected > 0 else -amt

            # Absorb the difference in the write-off line to keep total = 0
            w_off = vals[2]
            w_off['balance'] = w_off.get('balance', 0) - diff
            # Recalculate write-off amount_currency with correct sign
            w_amt = comp_curr._convert(
                abs(w_off['balance']), currency, rec.company_id, conversion_date,
            )
            w_off['amount_currency'] = w_amt if w_off['balance'] > 0 else -w_amt

    def _create_inbound_move_line_igtf_vals(self, vals, igtf_base):
        """
        Appends the IGTF (Financial Transaction Tax) move line values to the 
        existing list of line values for inbound payments.

        This method identifies the appropriate IGTF account from the partner's 
        configuration, calculates the tax amount in both transaction and 
        company currency, and appends a new dictionary to 'vals'.

        :param vals: List of dictionaries representing the move lines to be created.
        
        :raises UserError: If the IGTF account is not configured on the Partner's 
                        advance account fields.

        :return: The updated 'vals' list including the new IGTF line dictionary.
        """
        for rec in self:
            currency = rec.currency_id
            
            igtf_account = (
                rec.company_id.customer_account_igtf_id.id
                if rec.partner_type == "customer"
                else rec.company_id.supplier_account_igtf_id.id
            )

            if not igtf_account:
                raise UserError(_('Igtf Account in must be assigned in companies settings'))
            
            igtf_amount_curr = rec.igtf_amount
            
            if float_compare(igtf_amount_curr, 0.0, precision_digits=currency.decimal_places) > 0.0:
               
                if len(vals) == 2: 
                    # Fix when igtf has no writte_off / not cumulated residual account
                    igtf_amount_currency = abs(rec.igtf_amount)
                    conversion_date = rec.env.context.get('l10n_ve_conversion_date') or rec.date
                    credit, rounding_vals = rec._igtf_balance_and_rounding_line(vals, conversion_date, -1)
                    vals.append({
                        "name": "IGTF",
                        "currency_id": currency.id,
                        "amount_currency": -igtf_amount_currency,
                        "account_id": igtf_account,
                        "partner_id": rec.partner_id.id,
                        "credit": credit,
                        "balance": -credit,
                    })
                    if rounding_vals:
                        vals.append(rounding_vals)
                
                else: 
                    # Fix when igtf has writte_off / cumulated residual account
                    credit = abs(igtf_base) 
                    vals.append({
                        "name": "IGTF",
                        "currency_id": currency.id,
                        "amount_currency": -igtf_amount_curr,
                        "account_id": igtf_account,
                        "partner_id": rec.partner_id.id,
                        "credit": credit,
                        "balance": -credit,
                    })

        return vals

    def _create_outbound_move_line_igtf_vals(self, vals, igtf_base):
      
        """
        Appends the IGTF (Financial Transaction Tax) move line values to the 
        existing list of line values for inbound payments.

        This method identifies the appropriate IGTF account from the partner's 
        configuration, calculates the tax amount in both transaction and 
        company currency, and appends a new dictionary to 'vals'.

        :param vals: List of dictionaries representing the move lines to be created.
        
        :raises UserError: If the IGTF account is not configured on the Partner's 
                        advance account fields.

        :return: The updated 'vals' list including the new IGTF line dictionary.
        """
        for rec in self:
            currency = rec.currency_id
            
            igtf_account = (
                rec.company_id.customer_account_igtf_id.id
                if rec.partner_type == "customer"
                else rec.company_id.supplier_account_igtf_id.id
            )

            if not igtf_account:
                raise UserError(_('Igtf Account in must be assigned in companies settings'))
            

            igtf_amount_curr = rec.igtf_amount
            
            if float_compare(igtf_amount_curr, 0.0, precision_digits=currency.decimal_places) > 0.0:
               
                if len(vals) == 2: 
                    # Fix when igtf has no writte_off / not cumulated residual account
                    igtf_amount_currency = abs(rec.igtf_amount)
                    conversion_date = rec.env.context.get('l10n_ve_conversion_date') or rec.date
                    credit, rounding_vals = rec._igtf_balance_and_rounding_line(vals, conversion_date, 1)
                    vals.append({
                        "name": "IGTF",
                        "currency_id": currency.id,
                        "amount_currency": igtf_amount_currency,
                        "account_id": igtf_account,
                        "partner_id": rec.partner_id.id,
                        "balance": credit,
                    })
                    if rounding_vals:
                        vals.append(rounding_vals)
                
                else: 
                    # Fix when igtf has writte_off / cumulated residual account
                    credit = abs(igtf_base) 
                    vals.append({
                        "name": "IGTF",
                        "currency_id": currency.id,
                        "amount_currency": igtf_amount_curr,
                        "account_id": igtf_account,
                        "partner_id": rec.partner_id.id,
                        "balance": credit,
                    })
        return vals
  
    def _same_date_payment_covers_residual(
        self, balance, residual, conversion_date, payment_amount=None, bs_tolerance=None,
    ):
        """True if a wizard payment made on the same day as the invoice covers
        the debt: its Bs. (``balance``) equal the invoice residual
        (``residual``, in Bs.) within rounding, measured in Bs. or in the payment
        currency.

        In Bs. the balance must match exactly (no tolerance). With a payment in a different
        currency the tolerance is a rounding of that currency (one USD cent is several Bs., and it is the
        finest the user can type): so the payment of USD 1.000,00 of
        an invoice of USD 1.000,00 whose rounded lines add up to Bs. 1,03 more
        than USD x rate closes the invoice with no note or exchange entry.
        With the same currency as the invoice the residual is exact: there is no rounding
        tolerance (USD 999,99 of USD 1.000,00 is an underpayment, not rounding).
        A payment that does not cover the debt (partial) or that exceeds it is not forced.
        """
        self.ensure_one()
        comp_curr = self.company_id.currency_id
        if bs_tolerance is None:
            bs_tolerance = 0.0  # exact: no tolerance (compared at the currency rounding)
        if float_compare(abs(abs(residual) - abs(balance)), bs_tolerance,
                         precision_rounding=comp_curr.rounding) <= 0:
            return True
        currency = self.currency_id
        if currency == comp_curr:
            return False
        invoices = self.invoices_origin_ids
        tolerance_units = 0
        if invoices and invoices.mapped('currency_id') == currency:
            # Same currency as the invoice: the residual is exact, so a cent short is a real
            # underpayment (the invoice keeps it open), not rounding.
            residual_in_payment_curr = abs(sum(invoices.mapped('amount_residual')))
            tolerance_units = 0
        else:
            residual_in_payment_curr = comp_curr._convert(
                abs(residual), currency, self.company_id, conversion_date,
            )
        amount = self.amount if payment_amount is None else payment_amount
        return self._is_same_within_rounding(
            abs(amount), residual_in_payment_curr, currency, tolerance_units=tolerance_units)

    def _igtf_exact_company_amount(self, conversion_date):
        """The IGTF of the payment in company currency: the dollars (or euros) of the IGTF at the
        rate of the day. It is the value its line must have, never "what is left over" of the entry."""
        self.ensure_one()
        currency = self.currency_id
        company_currency = self.company_id.currency_id
        return company_currency.round(currency._convert(
            currency.round(self.igtf_amount), company_currency, self.company_id, conversion_date))

    def _igtf_rounding_tolerance(self, conversion_date):
        """The most that can be cents rounding when converting the base and the IGTF of the
        payment to Bs.: one rounding unit of the payment currency (±0,005 of each amount) at the
        rate of the day, plus one cent of Bs. as margin. A larger difference is a real exchange difference."""
        self.ensure_one()
        currency = self.currency_id
        company_currency = self.company_id.currency_id
        return company_currency.round(currency._convert(
            currency.rounding, company_currency, self.company_id, conversion_date)) + company_currency.rounding

    def _igtf_rounding_is_absorbable(self, conversion_date):
        """Is the cents difference between the payment and the invoice only rounding?

        * Bolivar invoice: yes. It does not change with the rate; the extra or missing Bs. come from
            rounding the dollar base to cents (C01 and C02), even if the dates differ.
        * Foreign-currency invoice of the same day as the payment, or with the same rate on different days: yes.
        * Foreign-currency invoice with another date and another rate: no. Each day has its rate and that
            difference is a legitimate exchange difference that must stay as such."""
        self.ensure_one()
        return self.invoices_origin_ids._igtf_rounding_absorbable(self.currency_id, conversion_date)

    def _igtf_balance_and_rounding_line(self, vals, conversion_date, igtf_sign):
        """Bs. of the IGTF line and, if applicable, the rounding difference line.

        With the bank-only payment and counterpart, the IGTF was the difference between the two. If the
        company enabled the rounding accounts and the payment on the invoice was forced to its exact Bs.
        (`igtf_principal_forced`), the IGTF is dollars times the rate of the day and the cents
        difference goes to a dedicated line, in bolivars only (amount in currency 0,00), within the
        same payment. That line is computed with what is missing to balance, so the entry
        always balances. A difference larger than rounding, or the option off, leave the
        usual behavior.

        `igtf_sign` is the sign of the IGTF balance: -1 on a receipt (credit), 1 on a payment.
        Returns (Bs. of the IGTF in absolute value, values of the rounding line or None)."""
        self.ensure_one()
        company = self.company_id
        company_currency = company.currency_id
        net = company_currency.round(sum(
            line.get('balance') or (line.get('debit', 0.0) - line.get('credit', 0.0)) for line in vals))
        plug = abs(net)
        if not (company.igtf_rounding_diff_enabled and self.env.context.get('igtf_principal_forced')):
            return plug, None
        exact = self._igtf_exact_company_amount(conversion_date)
        diff = plug - exact
        if company_currency.is_zero(diff) or abs(diff) > self._igtf_rounding_tolerance(conversion_date):
            return plug, None
        account = (
            company.igtf_rounding_diff_customer_account_id
            if self.partner_type == "customer"
            else company.igtf_rounding_diff_supplier_account_id
        )
        if not account:
            return plug, None
        rounding_balance = company_currency.round(-(net + igtf_sign * exact))
        return exact, {
            "name": _("IGTF rounding difference"),
            "currency_id": self.currency_id.id,
            "amount_currency": 0.0,
            "account_id": account.id,
            "partner_id": self.partner_id.id,
            "balance": rounding_balance,
        }

    def _is_same_within_rounding(self, amount1, amount2, currency, tolerance_units=1):
        """Return True if amount1 and amount2 differ by at most
        `tolerance_units` rounding units of `currency` (inclusive).

        Used to treat two amounts computed via different paths (e.g. a
        currency-converted value vs. a directly-stored residual) as "the
        same debt" when they only differ by a small, expected rounding
        artifact -- not a real accounting discrepancy.
        """
        tolerance = currency.rounding * tolerance_units
        return float_compare(abs(amount1 - amount2), tolerance, precision_rounding=currency.rounding) <= 0

    

    def _prepare_inbound_move_line_igtf_vals(self, vals, write_off_line_vals = False):
        """ Adjusts the journal items values (`vals`) to inject the IGTF tax calculation,
        ensuring proper multi-currency balance alignment and checking for total invoice closures.

        This method recalculates the customer receivable line (`vals[1]`) by isolating the
        proportional VEF/USD amount corresponding to the transaction's core payment vs its 
        associated IGTF tax. It also provides a safeguard to force the receivable balance 
        to match the total outstanding invoice residual value when the payment completely 
        extinguishes the debt.

        :param list vals: A list of dictionaries representing the `account.move.line` 
                        values prepared by Odoo's payment creation wizard.
                        - vals[0]: Liquidity/Bank line.
                        - vals[1]: Counterpart/Receivable line.
                        - vals[2]: (Optional) Write-off/Difference line.
        :param list/bool write_off_line_vals: Optional list containing standard write-off 
                                            line structures to absorb differences.

        :return: None. Modifies the mutable `vals` list in-place and triggers the 
                internal tax row generation via `_create_inbound_move_line_igtf_vals`.
        """
        
        for rec in self:
            lines = [line for line in vals]
            if rec.payment_type == "inbound":
                invoice_currencies = rec.invoices_origin_ids.mapped('currency_id')
                comp_curr = rec.company_id.currency_id

                if invoice_currencies and invoice_currencies[0] == comp_curr:
                    total_base_residual = abs(sum(rec.invoices_origin_ids.mapped('amount_residual_signed')))
                    residual_currency = comp_curr
                else:
                    total_base_residual = abs(sum(rec.invoices_origin_ids.mapped('amount_residual')))
                    residual_currency = invoice_currencies[0]

                currency = rec.currency_id 
                precision = currency.decimal_places
                precision_base = self.env.company.currency_id.decimal_places
                credit_line_unrounded = False
              
                credit_line_unrounded = lines[1]["amount_currency"] + rec.igtf_amount
                credit_line = float_round(credit_line_unrounded, precision_digits=precision)
               
                
                credit_amount = abs(lines[1]["balance"])
                amount = float_round(credit_amount, precision_digits=precision)
                igtf_base = 0.0
                principal_forced = False
                total_base_residual_converted = 0.0
                
                conversion_date = rec.env.context.get('l10n_ve_conversion_date') or rec.date
                if rec.igtf_amount > 0.0:

                    total_base_residual_converted = residual_currency._convert(
                        total_base_residual,
                        currency,
                        rec.company_id,
                        conversion_date,
                    )

                    total_base_residual_converted_with_igtf = float_round(abs(total_base_residual_converted) + abs(rec.igtf_amount), precision_digits=precision)
                    balance = abs(lines[0]["balance"])
                    porcion_igtf = False
                    if total_base_residual_converted_with_igtf == abs(lines[0]["amount_currency"]) or abs(lines[0]["amount_currency"]) > total_base_residual_converted_with_igtf: 
                        
                        igtf_base = currency._convert(float_round(rec.igtf_amount, precision_digits=precision_base), comp_curr, rec.company_id, conversion_date)
                        credit_amount = currency._convert(
                                abs(lines[1]["amount_currency"]), 
                                rec.company_id.currency_id, 
                                rec.company_id, 
                                conversion_date,
                            )
                    
                    else:

                        porcion_igtf = rec.igtf_amount / abs(lines[0]["amount_currency"])

                        igtf_base = float_round((balance * porcion_igtf), precision_digits=precision_base)
                    amount = credit_amount - igtf_base
                

                if float_compare(rec.igtf_amount, 0.0, precision_digits=precision) > 0.0:
                    base_residual = abs(sum(rec.invoices_origin_ids.mapped('amount_residual_signed')))
                    # Comparing only in VEF misses a full payment on a VEF
                    # invoice paid in foreign currency: converting the debt to
                    # USD and back leaves a few-bolivar leftover from rounding,
                    # not a real difference. Also compare in the PAYMENT
                    # currency to catch that case and force the exact residual.
                    base_residual_in_payment_curr = comp_curr._convert(
                        base_residual, currency, rec.company_id, conversion_date,
                    )
                    same_in_company_currency = self._is_same_within_rounding(amount, base_residual, comp_curr)
                    same_in_payment_currency = self._is_same_within_rounding(
                        abs(credit_line), base_residual_in_payment_curr, currency,
                    )
                    if (same_in_company_currency or same_in_payment_currency) and (
                        not rec.company_id.igtf_rounding_diff_enabled
                        or rec._igtf_rounding_is_absorbable(conversion_date)
                    ):
                        amount = base_residual
                        principal_forced = True
                    if not write_off_line_vals:


                        vals[1].update({"amount_currency": credit_line, "balance": -amount})
                    else:
                        if conversion_date != rec.date: 
                            vals[1].update({"amount_currency": credit_line,"balance": -amount})
                        else:
                            vals[1].update({"amount_currency": credit_line,"balance": -base_residual})

                
                if write_off_line_vals:
                    # Recalculate write-off balance to compensate the adjusted counterpart
                    net_no_writeoff = sum(
                        v.get('balance', 0) 
                        for v in vals
                        if v is not vals[2]
                    ) - igtf_base

                    amout_currency_no_writeoff = sum(
                        v.get('amount_currency', 0) 
                        for v in vals
                        if v is not vals[2]
                    ) - rec.igtf_amount

                    vals[2]['balance'] = -net_no_writeoff
                    if vals[2]['balance'] != 0:
                        vals[2]['amount_currency'] = -amout_currency_no_writeoff
                    else:
                        vals[2]['amount_currency'] = 0.0
                
                rec.with_context(igtf_principal_forced=principal_forced)._create_inbound_move_line_igtf_vals(vals, igtf_base)
                
    def _prepare_outbound_move_line_igtf_vals(self, vals,write_off_line_vals =False):
        """ Adjusts the journal items values (`vals`) to inject the IGTF tax calculation,
        ensuring proper multi-currency balance alignment and checking for total invoice closures.

        This method recalculates the provider receivable line (`vals[1]`) by isolating the
        proportional VEF/USD amount corresponding to the transaction's core payment vs its 
        associated IGTF tax. It also provides a safeguard to force the receivable balance 
        to match the total outstanding invoice residual value when the payment completely 
        extinguishes the debt.

        :param list vals: A list of dictionaries representing the `account.move.line` 
                        values prepared by Odoo's payment creation wizard.
                        - vals[0]: Liquidity/Bank line.
                        - vals[1]: Counterpart/Receivable line.
                        - vals[2]: (Optional) Write-off/Difference line.
        :param list/bool write_off_line_vals: Optional list containing standard write-off 
                                            line structures to absorb differences.

        :return: None. Modifies the mutable `vals` list in-place and triggers the 
                internal tax row generation via `_create_inbound_move_line_igtf_vals`.
        """

        for rec in self:
            lines = [line for line in vals]
            if rec.payment_type == "outbound":
                invoice_currencies = rec.invoices_origin_ids.mapped('currency_id')
                comp_curr = rec.company_id.currency_id

                if invoice_currencies and invoice_currencies[0] == comp_curr:
                    total_base_residual = abs(sum(rec.invoices_origin_ids.mapped('amount_residual_signed')))
                    residual_currency = comp_curr
                else:
                    total_base_residual = abs(sum(rec.invoices_origin_ids.mapped('amount_residual')))
                    residual_currency = invoice_currencies[0]

                currency = rec.currency_id
                precision = currency.decimal_places
                precision_base = self.env.company.currency_id.decimal_places

                debit_line_unrounded = lines[1]["amount_currency"] - rec.igtf_amount
                debit_line = float_round(debit_line_unrounded, precision_digits=precision)

                debit_amount = abs(lines[1]["balance"])
                amount = float_round(debit_amount, precision_digits=precision)
                igtf_base = 0.0
                principal_forced = False
                total_base_residual_converted = 0.0

                conversion_date = rec.env.context.get('l10n_ve_conversion_date') or rec.date
                if rec.igtf_amount > 0.0:

                    total_base_residual_converted = residual_currency._convert(
                        total_base_residual,
                        currency,
                        rec.company_id,
                        conversion_date,
                    )

                    total_base_residual_converted_with_igtf = float_round(abs(total_base_residual_converted) + abs(rec.igtf_amount), precision_digits=precision)
                    balance = abs(lines[0]["balance"])
                    if total_base_residual_converted_with_igtf == abs(lines[0]["amount_currency"]) or abs(lines[0]["amount_currency"]) > total_base_residual_converted_with_igtf:

                        igtf_base = currency._convert(float_round(rec.igtf_amount, precision_digits=precision_base), comp_curr, rec.company_id, conversion_date)
                        debit_amount = currency._convert(
                                abs(lines[1]["amount_currency"]),
                                rec.company_id.currency_id,
                                rec.company_id,
                                conversion_date,
                            )

                    else:

                        porcion_igtf = rec.igtf_amount / abs(lines[0]["amount_currency"])
                        igtf_base = float_round((balance * porcion_igtf), precision_digits=precision_base)
                    amount = debit_amount - igtf_base

                if float_compare(rec.igtf_amount, 0.0, precision_digits=precision) > 0.0:
                    base_residual = abs(sum(rec.invoices_origin_ids.mapped('amount_residual_signed')))
                    # See the matching comment in `_prepare_inbound_move_line_igtf_vals`:
                    # also compare in the payment currency, not just VEF.
                    base_residual_in_payment_curr = comp_curr._convert(
                        base_residual, currency, rec.company_id, conversion_date,
                    )
                    same_in_company_currency = self._is_same_within_rounding(amount, base_residual, comp_curr)
                    same_in_payment_currency = self._is_same_within_rounding(
                        abs(debit_line), base_residual_in_payment_curr, currency,
                    )
                    if (same_in_company_currency or same_in_payment_currency) and (
                        not rec.company_id.igtf_rounding_diff_enabled
                        or rec._igtf_rounding_is_absorbable(conversion_date)
                    ):
                        amount = base_residual
                        principal_forced = True
                    if not write_off_line_vals:

                        vals[1].update({"amount_currency": debit_line, "balance": amount})
                    else:
                        if conversion_date != rec.date:
                            vals[1].update({"amount_currency": debit_line, "balance": amount})
                        else:
                            vals[1].update({"amount_currency": debit_line, "balance": base_residual})
                
                if write_off_line_vals:
                    # Recalculate write-off balance to compensate the adjusted counterpart
                    net_no_writeoff = sum(
                        v.get('balance', 0) 
                        for v in vals
                        if v is not vals[2]
                    ) + igtf_base

                    # Same direction as the balance above (+ igtf_base): in an
                    # outgoing payment the IGTF line is added as a debit, so
                    # its foreign-currency amount is also added, not subtracted.
                    amout_currency_no_writeoff = sum(
                        v.get('amount_currency', 0) 
                        for v in vals
                        if v is not vals[2]
                    ) + rec.igtf_amount

                    vals[2]['balance'] = -net_no_writeoff
                    if vals[2]['balance'] != 0:
                        vals[2]['amount_currency'] = -amout_currency_no_writeoff
                    else:
                        vals[2]['amount_currency'] = 0.0
                
                rec.with_context(igtf_principal_forced=principal_forced)._create_outbound_move_line_igtf_vals(vals, igtf_base)

    def _cancel_draft_advance_crosses(self):
        """`advanced_move_ids` solo trae cruces publicados. Un cruce que quedó en borrador ligado a este pago
        (p. ej. si falló su publicación) no tiene nada que confirmar: se cancela y se desliga junto con el pago,
        porque sus botones propios no pueden hacerlo."""
        self.ensure_one()
        drafts = self.env["account.move"].search([
            ("origin_payment_advanced_payment_id", "=", self.id),
            ("is_advance_move", "=", True),
            ("state", "=", "draft"),
        ])
        drafts.with_context(move_action_cancel_advance_payment=True).button_cancel()
        drafts.write({"origin_payment_advanced_payment_id": False})

    def action_cancel(self):
        for record in self:
            if record.advanced_move_ids:
                if record.advanced_move_ids and not self.env.context.get("move_action_cancel_advance_payment"):
                    return {
                        "name": "Alerta",
                        "type": "ir.actions.act_window",
                        "res_model": "move.action.cancel.advance.payment.wizard",
                        "views": [[False, "form"]],
                        "target": "new",
                        "context": {
                            "default_move_id": record.move_id.id,
                            "default_cross_move_ids": record.advanced_move_ids.ids,
                            "default_payment_id": record.id if record else False,
                            "default_partial_id": False,
                        },
                    }

            # Cancelar el pago directo (sin pasar por "Fijar a borrador"
            # primero) no ejecutaba `remove_igtf_from_account_move` -- el
            # IGTF (línea embebida o Nota de Débito, según el modo) quedaba
            # huérfano en un pago ya cancelado. Se replica aquí la misma
            # lógica que ya usa `action_draft` para mantener ambos caminos
            # consistentes.
            #
            # Un pago puede saldar VARIAS facturas (varios parciales de
            # conciliación) -- hay que procesar el IGTF/ND de CADA uno antes
            # de desconciliar, o `remove_move_reconcile()` (que rompe TODOS
            # los parciales del asiento de una sola vez) deja el IGTF/ND de
            # las facturas restantes huérfano y posteado.
            record._cancel_draft_advance_crosses()
            move_lines = record.move_id.line_ids
            partial_recs = move_lines.matched_debit_ids | move_lines.matched_credit_ids
            for partial_rec in partial_recs:
                record.move_id.remove_igtf_from_account_move(partial_rec.id)

            if partial_recs:
                record.move_id.line_ids.remove_move_reconcile()

        return super(AccountPaymentAndIgtf, self).action_cancel()

    def action_draft(self):
        for record in self:
            if record.advanced_move_ids:
                if record.advanced_move_ids and not self.env.context.get("move_action_cancel_advance_payment"):
                    return {
                        "name": "Alerta",
                        "type": "ir.actions.act_window",
                        "res_model": "move.action.cancel.advance.payment.wizard",
                        "views": [[False, "form"]],
                        "target": "new",
                        "context": {
                            "default_move_id": record.move_id.id,
                            "default_cross_move_ids": record.advanced_move_ids.ids,
                            "default_payment_id": record.id if record else False,
                            "default_partial_id": False,
                        },
                    }
            # Ver nota equivalente en `action_cancel`: procesar TODOS los
            # parciales de conciliación del asiento, no solo el primero,
            # antes de romperlos todos con `remove_move_reconcile()`.
            record._cancel_draft_advance_crosses()
            move_lines = record.move_id.line_ids
            partial_recs = move_lines.matched_debit_ids | move_lines.matched_credit_ids
            for partial_rec in partial_recs:
                record.move_id.remove_igtf_from_account_move(partial_rec.id)

            if partial_recs:
                record.move_id.line_ids.remove_move_reconcile()

        return super(AccountPaymentAndIgtf, self).action_draft()
    
    #Override
    @api.depends('move_id.line_ids.matched_debit_ids', 'move_id.line_ids.matched_credit_ids')
    def _compute_stat_buttons_from_reconciliation(self):
        ''' Retrieve the invoices reconciled to the payments through the reconciliation (account.partial.reconcile). '''
        stored_payments = self.filtered('id')
        if not stored_payments:
            self.reconciled_invoice_ids = False
            self.reconciled_invoices_count = 0
            self.reconciled_invoices_type = False
            self.reconciled_bill_ids = False
            self.reconciled_bills_count = 0
            self.reconciled_statement_line_ids = False
            self.reconciled_statement_lines_count = 0
            return

        self.env['account.payment'].flush_model(fnames=['move_id', 'outstanding_account_id'])
        self.env['account.move'].flush_model(fnames=['move_type', 'origin_payment_id', 'statement_line_id'])
        self.env['account.move.line'].flush_model(fnames=['move_id', 'account_id', 'statement_line_id'])
        self.env['account.partial.reconcile'].flush_model(fnames=['debit_move_id', 'credit_move_id'])

        self.env.cr.execute('''
            SELECT
                payment.id,
                ARRAY_AGG(DISTINCT invoice.id) AS invoice_ids,
                invoice.move_type
            FROM account_payment payment
            JOIN account_move move ON move.id = payment.move_id
            JOIN account_move_line line ON line.move_id = move.id
            JOIN account_partial_reconcile part ON
                part.debit_move_id = line.id
                OR
                part.credit_move_id = line.id
            JOIN account_move_line counterpart_line ON
                part.debit_move_id = counterpart_line.id
                OR
                part.credit_move_id = counterpart_line.id
            JOIN account_move invoice ON invoice.id = counterpart_line.move_id
            JOIN account_account account ON account.id = line.account_id
            WHERE account.account_type IN ('asset_receivable', 'liability_payable')
                AND payment.id IN %(payment_ids)s
                AND line.id != counterpart_line.id
                AND invoice.move_type in ('out_invoice', 'out_refund', 'in_invoice', 'in_refund', 'out_receipt', 'in_receipt')
            GROUP BY payment.id, invoice.move_type
        ''', {
            'payment_ids': tuple(stored_payments.ids)
        })
        query_res = self.env.cr.dictfetchall()

        for pay in self:
            
            pay.reconciled_invoice_ids = pay.invoice_ids.filtered(lambda m: m.is_sale_document(True))
            pay.reconciled_bill_ids = pay.invoice_ids.filtered(lambda m: m.is_purchase_document(True))

        if not query_res:
            self.reconciled_invoice_ids = False
            self.reconciled_invoices_count = 0
            self.reconciled_invoices_type = False
            self.reconciled_bill_ids = False
            self.reconciled_bills_count = 0
            self.reconciled_statement_line_ids = False
            self.reconciled_statement_lines_count = 0
            return
        
        for res in query_res:
            pay = self.browse(res['id'])
            
            if res['move_type'] in self.env['account.move'].get_sale_types(True):
                value = self.env['account.move'].browse(res.get('invoice_ids', []))
                
                pay.reconciled_invoice_ids |= self.env['account.move'].browse(res.get('invoice_ids', []))
            else:
                pay.reconciled_bill_ids |= self.env['account.move'].browse(res.get('invoice_ids', []))

        for pay in self:
            pay.reconciled_invoices_count = len(pay.reconciled_invoice_ids)
            pay.reconciled_bills_count = len(pay.reconciled_bill_ids)

        query_res = dict(self.env.execute_query(SQL('''
            SELECT
                payment.id,
                ARRAY_AGG(DISTINCT counterpart_line.statement_line_id) AS statement_line_ids
            FROM account_payment payment
            JOIN account_move move ON move.id = payment.move_id
            JOIN account_move_line line ON line.move_id = move.id
            JOIN account_account account ON account.id = line.account_id
            JOIN account_partial_reconcile part ON
                part.debit_move_id = line.id
                OR
                part.credit_move_id = line.id
            JOIN account_move_line counterpart_line ON
                part.debit_move_id = counterpart_line.id
                OR
                part.credit_move_id = counterpart_line.id
            WHERE account.id = payment.outstanding_account_id
                AND payment.id IN %(payment_ids)s
                AND line.id != counterpart_line.id
                AND counterpart_line.statement_line_id IS NOT NULL
            GROUP BY payment.id
        ''', payment_ids=tuple(stored_payments.ids)
        )))

        for pay in self:
            statement_line_ids = query_res.get(pay.id, [])
            pay.reconciled_statement_line_ids = [Command.set(statement_line_ids)]
            pay.reconciled_statement_lines_count = len(statement_line_ids)
            if len(pay.reconciled_invoice_ids.mapped('move_type')) == 1 and pay.reconciled_invoice_ids[0].move_type == 'out_refund':
                pay.reconciled_invoices_type = 'credit_note'
            else:
                pay.reconciled_invoices_type = 'invoice'

    @api.depends('is_advance_payment')
    def _compute_destination_account_id_domain(self):
        """
        Computes a dynamic domain for the destination_account_id field based on 
        whether the payment is marked as an advance.

        Logic:
        - If is_advance_payment is True:
            * For Suppliers: Filters for 'Current Asset' accounts marked as advance 
            accounts (Prepayments to vendors).
            * For Customers: Filters for 'Current Liability' accounts marked as advance 
            accounts (Payments received in advance).
        - If is_advance_payment is False:
            * Standard behavior: Filters for 'Receivable' and 'Payable' accounts, 
            excluding those specifically flagged for advances.

        :return: Sets the string representation of the domain in destination_account_id_domain.
        """
        for rec in self:
            domain = False 
            company_domain = [('company_ids', 'in', [rec.company_id.id]), ('reconcile', '=', True)]
            if rec.is_advance_payment:
                if rec.partner_type == 'supplier':
                   domain = company_domain + [
                        ('account_type', '=', 'asset_current'),
                        ('is_advance_account', '=', True)
                    ]
                else:
                    domain = company_domain + [
                        ('account_type', '=', 'liability_current'),
                        ('is_advance_account', '=', True)
                    ]
            else:
                if rec.partner_type == 'supplier':
                    domain = company_domain + [
                        ('account_type', '=', 'liability_payable'),
                        ('is_advance_account', '=', False)
                    ]
                    
                else:
                    domain = company_domain + [
                        ('account_type', '=', 'asset_receivable'),
                        ('is_advance_account', '=', False)
                    ]
                    
            
            rec.destination_account_id_domain = str(domain)

    
    @api.constrains('is_advance_payment', 'destination_account_id', 'partner_type')
    def _check_advance_payment_account(self):
        """
        Validates the destination account based on the payment type (Standard vs. Advance).

        Constraints:
        - Bypasses validation during module installation/update or if 'skip_check' is in context.
        - If 'is_advance_payment' is True:
            * Suppliers: Account must be 'Current Asset' and flagged as 'is_advance_account'.
            * Customers: Account must be 'Current Liability' and flagged as 'is_advance_account'.
        - If 'is_advance_payment' is False:
            * Prevents the use of accounts flagged as 'is_advance_account'.
            * Ensures standard payments use only 'Receivable' or 'Payable' account types.

        :raises ValidationError: If the selected account does not match the required 
                                type or advance flag for the current partner type.
        """
        
        for rec in self:
            if self.env.context.get('install_mode') or self.env.context.get('skip_check'):
                return
    
            if not rec.destination_account_id:
                continue

            acc = rec.destination_account_id

            if rec.is_advance_payment:
                if rec.partner_type == 'supplier':
                    if acc.account_type != 'asset_current' or not acc.is_advance_account:
                        raise UserError(_(
                            "For vendor advances, the account must be 'Current Assets' and flagged as an 'Advance Account'."
                        ))
                elif rec.partner_type == 'customer':
                    if acc.account_type != 'liability_current' or not acc.is_advance_account:
                        raise UserError(_(
                            "For customer advances, the account must be 'Current Liabilities' and flagged as an 'Advance Account'."
                        ))
            else:
                if acc.is_advance_account:
                    raise UserError(_(
                        "You cannot use an 'Advance Account' for a standard payment. Please uncheck 'Is Advance Payment' or change the account."
                    ))
                
                if acc.account_type not in ('asset_receivable', 'liability_payable'):
                    raise UserError(_(
                        "Standard payments must use 'Receivable' or 'Payable' account types."
                    ))