from odoo import api, models, fields, _ ,Command
from odoo.exceptions import UserError
import logging
from odoo.tools.float_utils import float_round 
from odoo.tools import float_is_zero , float_compare
from odoo.tools.misc import clean_context
import markupsafe

_logger = logging.getLogger(__name__)


class AccountPaymentRegisterIgtf(models.TransientModel):
    _inherit = "account.payment.register"

    amount = fields.Monetary(currency_field='currency_id', store=True, readonly=False,
        compute='_compute_amount')
    
    is_igtf = fields.Boolean(string="IGTF", 
                             help="IGTF",
                             compute="_compute_check_igtf", store=True)
                             
    amount_with_igtf = fields.Float(
        string="Amount with IGTF",
        
    )

    amount_without_difference = fields.Monetary(
        string="Amount without Difference",
        compute="_compute_amount", readonly=False 
    )

    def _default_igtf_percent_from_company(self):
        return self.env.company.igtf_percentage

    igtf_percentage = fields.Float(
        string="IGTF Percentage Aplicado",
        default=_default_igtf_percent_from_company,
        help="IGTF aplicado, obtenido de la configuración de la compañía en el momento de la creación.",
        store=True,
    )

    igtf_amount = fields.Float(
        string="IGTF Amount", 
        help="IGTF Amount",
        compute="_compute_amount", readonly=False
        
    )
    igtf_to_show = fields.Monetary(string="Amount with IGTF",compute="_compute_amount", readonly=False)

    is_igtf_on_foreign_exchange = fields.Boolean(
        string="IGTF on Foreign Exchange?",
        default=False,
        help="IGTF on Foreign Exchange?",
        store=True,
    )

    

    payment_difference = fields.Monetary(
        compute='_compute_payment_difference',readonly=False)


    

    available_journal_ids = fields.Many2many(
        comodel_name='account.journal',
        compute='_compute_available_journal_ids'
    )

    show_payment_difference = fields.Boolean(compute='_compute_show_payment_difference', readonly=False)

    last_computed_amount = fields.Float("Last Computed Amount", digits=(16, 2))

    def get_moves(self):
        return self.env["l10n_ve_igtf.utils"].get_moves_from_context()
    
    @api.depends('can_edit_wizard', 'source_amount', 'source_amount_currency', 'source_currency_id',
                 'company_id', 'currency_id', 'payment_date', 'installments_mode', 'is_igtf',
                 'custom_user_amount', 'payment_difference_handling')
    def _compute_amount(self):
        igtf_wizards = self.filtered(lambda w: w.is_igtf)
        other_wizards = self - igtf_wizards

        if other_wizards:
            return super(AccountPaymentRegisterIgtf, other_wizards)._compute_amount()

        for wizard in igtf_wizards:
            total_amount_values = wizard._get_total_amounts_to_pay(wizard._get_batches())
            if not wizard.journal_id or not wizard.currency_id or not wizard.payment_date or not wizard.is_igtf:
                wizard.amount = wizard.amount or 0.0
                wizard.igtf_to_show = 0.0
                wizard.igtf_amount = 0.0
                wizard.amount_without_difference = 0.0

            elif wizard.custom_user_amount:
                principal, igtf = wizard._igtf_split_total(wizard.amount)
                wizard.igtf_to_show = igtf
                wizard.igtf_amount = igtf

                total_amount_values = wizard._get_total_amounts_to_pay(wizard._get_batches())
                is_different = wizard.currency_id.compare_amounts(
                    wizard.amount, total_amount_values['amount_by_default'] + abs(igtf)
                ) != 0
                if is_different and wizard.payment_difference_handling != 'open':

                    wizard.amount_without_difference = abs(total_amount_values['amount_by_default'])
                else:
                    # the principal comes from separating the IGTF from the amount (or is the amount itself
                    # when the IGTF is charged separately with a ND)
                    wizard.amount_without_difference = principal

            else:
                
                igtf = wizard._igtf_for_principal(total_amount_values['amount_by_default'])
                wizard.amount_without_difference = total_amount_values['amount_by_default']
                wizard.igtf_to_show = igtf
                wizard.igtf_amount = igtf
                wizard.amount = total_amount_values['amount_by_default'] + igtf

            wizard.last_computed_amount = wizard.amount

    
    @api.depends('can_edit_wizard', 'amount', 'installments_mode', 'is_igtf','amount_without_difference')
    def _compute_payment_difference(self):
        igtf_wizards = self.filtered(lambda w: w.is_igtf)
        other_wizards = self - igtf_wizards

        if other_wizards:
            super(AccountPaymentRegisterIgtf, other_wizards)._compute_payment_difference()

        for wizard in igtf_wizards:
            if wizard.payment_date:
                total_amount_values = wizard._get_total_amounts_to_pay(wizard._get_batches())
                igtf = wizard._igtf_split_total(abs(wizard.amount))[1]
                efective_amount = abs(wizard.amount) - igtf
                if wizard.installments_mode in ('overdue', 'next', 'before_date'):
                    wizard.payment_difference = total_amount_values['amount_for_difference'] - efective_amount
                elif wizard.installments_mode == 'full':
                    wizard.payment_difference = total_amount_values['full_amount_for_difference'] - efective_amount
                else:
                    wizard.payment_difference = total_amount_values['amount_for_difference'] - efective_amount
            else:
                wizard.payment_difference = 0.0
    
   
                             
    @api.depends("journal_id","currency_id")
    def _compute_check_igtf(self):
        """ Check if the company is a ordinary contributor.

        Exception: if the invoice's journal has is_purchase_international=True,
        IGTF is not applicable regardless of the payment journal's is_igtf flag.
        """
        for payment in self:
            payment.is_igtf = False
            payment.is_igtf_on_foreign_exchange = False
            if payment.journal_id.is_igtf:

                move_ids = self.get_moves()
                for move_id in move_ids:
                    # Skip IGTF for invoices belonging to international purchase journals
                    if move_id.journal_id.is_purchase_international:
                        continue
                    if (
                        payment.partner_id._check_igtf_apply_improved(move_id.move_type)
                        and payment.currency_id != self.env.ref("base.VEF") and not move_id.debit_origin_id
                    ):
                        payment.is_igtf = True
                        payment.is_igtf_on_foreign_exchange = True
            

    @api.onchange("amount", "payment_date")
    def _onchange_amount(self):
        igtf_wizards = self.filtered(lambda w: w.is_igtf)
        other_wizards = self - igtf_wizards

        if other_wizards:
            super(AccountPaymentRegisterIgtf, other_wizards)._onchange_amount()

        for payment in igtf_wizards:
            total_amount_values = payment._get_total_amounts_to_pay(payment._get_batches())
            principal, igtf = payment._igtf_split_total(payment.amount)
            natural_igtf = payment._igtf_for_principal(total_amount_values['amount_by_default'])
            natural_amount = total_amount_values['amount_by_default'] + natural_igtf

            if payment.currency_id.is_zero(payment.amount - natural_amount):
                payment.custom_user_amount = False
                payment.last_computed_amount = payment.amount
                continue

            payment.igtf_to_show = igtf
            payment.igtf_amount = igtf
            payment.amount_without_difference = principal
            payment.last_computed_amount = payment.amount
            payment.custom_user_amount = payment.amount
            payment.custom_user_currency_id = payment.currency_id

    @api.onchange("amount_without_difference")
    def _onchange_amount_without_difference(self):
        """The user edits the AMOUNT WITHOUT IGTF (the principal credited to the debt): the
        IGTF comes from that principal and the total to pay (`amount`) is the sum of both."""
        # With "Mark as paid" (`reconcile`) `_compute_amount` rewrites this field
        # with the full debt (it is the effective amount after the write-off): it is not a
        # user edit and must not restore the total. It is only edited with the
        # difference open.
        for wizard in self.filtered(lambda w: w.is_igtf and w.payment_difference_handling == 'open'):
            principal = wizard.amount_without_difference or 0.0
            igtf = wizard._igtf_for_principal(principal)
            total_amount_values = wizard._get_total_amounts_to_pay(wizard._get_batches())
            natural_amount = total_amount_values['amount_by_default'] + wizard._igtf_for_principal(
                total_amount_values['amount_by_default'])
            total = wizard._igtf_total_to_pay(principal, igtf)
            wizard.igtf_to_show = igtf
            wizard.igtf_amount = igtf
            wizard.amount = total
            wizard.last_computed_amount = total
            if wizard.currency_id.is_zero(total - natural_amount):
                wizard.custom_user_amount = False
            else:
                wizard.custom_user_amount = total
                wizard.custom_user_currency_id = wizard.currency_id

    def _igtf_total_to_pay(self, principal, igtf):
        """Total that goes into the bank for a principal: principal + IGTF (the IGTF goes in the
        same entry). Overridden by `l10n_ve_igtf_note_debit` when the IGTF is
        charged separately, with a debit note."""
        self.ensure_one()
        due = self._get_total_amounts_to_pay(self._get_batches())['amount_by_default']
        if self.currency_id.compare_amounts(principal, due) > 0:
            # Overpaying: the principal already covers the debt and the IGTF (which comes from it, it is not
            # added on top); the surplus stays as advance or write-off. If it does not reach to cover
            # the IGTF, it is completed up to debt + IGTF.
            return self.currency_id.round(max(principal, due + igtf))
        return self.currency_id.round(principal + igtf)

    def _igtf_for_principal(self, principal):
        """IGTF (payment currency) of crediting `principal` to the wizard's invoices."""
        self.ensure_one()
        utils = self.env["l10n_ve_igtf.utils"]
        total = 0.0
        # The principal is shared out among the invoices in order, each one taking up to its
        # own debt: giving the whole principal to every invoice would charge IGTF twice.
        remaining = principal
        for invoice in self.get_moves():
            if self.currency_id.compare_amounts(remaining, 0.0) <= 0:
                break
            date_conver = self.payment_date if self.indexed_default else invoice.invoice_date
            due = abs(invoice.amount_residual)
            if invoice.currency_id != self.currency_id:
                due = invoice.currency_id._convert(
                    due, self.currency_id, self.company_id, date_conver)
            part = min(remaining, due)
            total += utils.igtf_for_principal(
                invoice, part, self.currency_id, self.payment_date,
                company=self.company_id, indexed_default=self.indexed_default, rounded=False,
            )
            remaining -= part
        return self.currency_id.round(total)

    def _igtf_split_total(self, amount):
        """(principal, IGTF) from a typed TOTAL (principal + IGTF).

        The typed total includes the IGTF: the principal is separated (total divided by 1 +
        %) and the IGTF comes from that principal, not from the total. The principal is left as
        total - IGTF so the sum balances to the cent.
        """
        self.ensure_one()
        factor = 1.0 + (self.company_id.igtf_percentage or 0.0) / 100.0
        if not amount or amount <= 0 or factor <= 1.0:
            return amount, 0.0
        due = self._get_total_amounts_to_pay(self._get_batches())['amount_by_default']
        igtf_close = self._igtf_for_principal(due)
        if self.currency_id.compare_amounts(amount, due + igtf_close) > 0:
            # Total greater than debt + IGTF (overpayment): the IGTF is already covered, it comes from the
            # total and is not added on top; the principal is the typed total.
            return amount, igtf_close
        net = self.currency_id.round(amount / factor)
        igtf = self._igtf_for_principal(net)
        return self.currency_id.round(amount - igtf), igtf

    def calculate_igtf_for_payment(self, invoice, amount_payment, payment_currency, payment_date, base=False):
        return self.env["l10n_ve_igtf.utils"].calculate_igtf_for_payment(
            invoice, amount_payment, payment_currency, payment_date, base=base, indexed_default=self.indexed_default
        )

    def convert_to_company_currency(self, from_currency, amount, date):
        self.ensure_one()
        return self.env["l10n_ve_igtf.utils"]._convert_to_company_currency(
            from_currency, amount, date, self.company_id,
        )

    def convert_to_external_currency(self, from_currency, amount, date):
        self.ensure_one()
        return self.env["l10n_ve_igtf.utils"]._convert_to_external_currency(
            from_currency, amount, date, self.company_id,
        )
        
  
    
    @api.depends('available_journal_ids')
    def _compute_journal_id(self):
        for wizard in self:
            if wizard.can_edit_wizard:
                batch = wizard._get_batches()[0]
                wizard.journal_id = wizard._get_batch_journal(batch)
            else:
                wizard.journal_id = self.env['account.journal'].search([
                    *self.env['account.journal']._check_company_domain(wizard.company_id),
                    ('type', 'in', ('bank', 'cash')),('is_igtf', '!=', True),
                    ('id', 'in', self.available_journal_ids.ids),
                ], limit=1)

    @api.model
    def _get_batch_journal(self, batch_result):
        
        payment_values = batch_result['payment_values']
        foreign_currency_id = payment_values['currency_id']
        partner_bank_id = payment_values['partner_bank_id']
        company = min(batch_result['lines'].company_id, key=lambda c: len(c.parent_ids))

        currency_domain = [('currency_id', '=', foreign_currency_id)]
        partner_bank_domain = [('bank_account_id', '=', partner_bank_id)]

        default_domain = [
            *self.env['account.journal']._check_company_domain(company),
            ('type', 'in', ('bank', 'cash', 'credit')),
            ('is_igtf', '!=', True),
            ('id', 'in', self.available_journal_ids.ids)
        ]

        if partner_bank_id:
            extra_domains = (
                currency_domain + partner_bank_domain,
                partner_bank_domain,
                currency_domain,
                [],
            )
        else:
            extra_domains = (
                currency_domain,
                [],
            )

        for extra_domain in extra_domains:
            journal = self.env['account.journal'].search(default_domain + extra_domain, limit=1)
            if journal:
                return journal

        return self.env['account.journal']
            
    @api.model
    def _get_wizard_values_from_batch(self, batch_result, create=False): #obtiene los valores al abrir wizard de pago
        wizard_values = super()._get_wizard_values_from_batch(batch_result)

        batch_lines = batch_result['lines']
        # Extraemos los IDs de las facturas (move_id) vinculadas a esas líneas
        invoice_ids = batch_lines.mapped('move_id')

        source_amount = wizard_values['source_amount_currency'] 
        source = wizard_values['source_amount']
        currency = wizard_values['source_currency_id']

        wizard_values['igtf_amount'] = 0.0
        wizard_values['igtf_percentage'] = self.igtf_percentage
        wizard_values['is_igtf_on_foreign_exchange'] = self.is_igtf_on_foreign_exchange
        
        igtf = 0.0
        final_amount_with_igtf = 0.0
        total_igtf_amount = 0.0
        if create and create.is_igtf:
            if currency != self.env.ref("base.VEF").id:
               
                igtf_for_invoice = self.calculate_igtf_for_payment(
                    invoice_ids, 
                    invoice_ids.amount_residual,
                    self.currency_id,
                    self.payment_date,
                )
                total_igtf_amount += igtf_for_invoice
                base_abs = abs(source_amount)
                final_amount_with_igtf = base_abs + total_igtf_amount
                igtf = self.env["l10n_ve_igtf.utils"]._convert_to_company_currency(
                    invoice_ids.currency_id, total_igtf_amount, self.payment_date, self.company_id,
                )
            else:

                
                currency = self.env['res.currency'].browse(currency)
                source = currency._convert(source_amount, self.currency_id, self.company_id, self.payment_date)
                igtf_for_invoice = self.calculate_igtf_for_payment(
                    invoice_ids, 
                    source,
                    self.currency_id,
                    self.payment_date,
                )
                total_igtf_amount += igtf_for_invoice
                base_abs = abs(source_amount)
                final_amount_with_igtf = base_abs + total_igtf_amount
                igtf = self.env["l10n_ve_igtf.utils"]._convert_to_company_currency(
                    invoice_ids.currency_id, total_igtf_amount, self.payment_date, self.company_id,
                )

            wizard_values['source_amount'] = source  + igtf 
            wizard_values['source_amount_currency'] =  final_amount_with_igtf 
            wizard_values['igtf_amount'] = total_igtf_amount
            wizard_values['igtf_percentage'] = self.igtf_percentage
            wizard_values['is_igtf_on_foreign_exchange'] = self.is_igtf_on_foreign_exchange
        return wizard_values
    
    def _create_payment_vals_from_wizard(self, batch_result):
        """
        This method is used to add the foreign rate and the foreign inverse rate to the payment
        values that are used to create the payment from the wizard.
        """
        batch_lines = batch_result['lines']
        # Extraemos los IDs de las facturas (move_id) vinculadas a esas líneas
        invoice_ids = batch_lines.mapped('move_id')

        payment_vals = super()._create_payment_vals_from_wizard(batch_result)
        payment_vals.update(
            {
                "igtf_amount": self.igtf_amount if self.igtf_amount != 0.0 else self.igtf_to_show,
                "payment_from_wizard": True,
                "igtf_percentage": self.igtf_percentage,
                "is_igtf_on_foreign_exchange": self.is_igtf_on_foreign_exchange,
                "invoices_origin_ids": invoice_ids,
                "currency_id": self.currency_id.id,
            }
        )

        return payment_vals
   
    def _create_payment_vals_from_batch(self, batch_result): #crea los valores para cada pago individual

        batch_lines = batch_result['lines']
        # Extraemos los IDs de las facturas (move_id) vinculadas a esas líneas
        invoice_ids = batch_lines.mapped('move_id')
        batch_values = self._get_wizard_values_from_batch(batch_result, create=self)

        if batch_values['payment_type'] == 'inbound':
            partner_bank_id = self.journal_id.bank_account_id.id
        else:
            partner_bank_id = batch_result['payment_values']['partner_bank_id']

        payment_method_line = self.payment_method_line_id

        if batch_values['payment_type'] != payment_method_line.payment_type:
            payment_method_line = self.journal_id._get_available_payment_method_lines(batch_values['payment_type'])[:1]

        currency = batch_values['source_currency_id']
        new_val = False

        if currency != self.currency_id.id:
            currency = self.env['res.currency'].browse(currency)
            source_amount = invoice_ids.amount_residual
            new_val = currency._convert(
                source_amount, self.currency_id, self.company_id, self._get_conversion_date(),
            ) + batch_values['igtf_amount']

        payment_vals = {
            'date': self.payment_date,
            'amount': new_val if new_val != False else batch_values['source_amount_currency'],
            'payment_type': batch_values['payment_type'],
            'partner_type': batch_values['partner_type'],
            'memo': self._get_communication(batch_result['lines']),
            'journal_id': self.journal_id.id,
            'company_id': self.company_id.id,
            'currency_id': self.currency_id.id,
            'partner_id': batch_values['partner_id'],
            'igtf_amount': batch_values['igtf_amount'],
            'payment_from_wizard': True,
            'igtf_percentage': batch_values['igtf_percentage'],
            'is_igtf_on_foreign_exchange': batch_values['is_igtf_on_foreign_exchange'],
            'payment_method_line_id': payment_method_line.id,
            'destination_account_id': batch_result['lines'][0].account_id.id,
            'write_off_line_vals': [],
            'invoices_origin_ids': invoice_ids,
            'foreign_rate': self.foreign_rate,
            'foreign_inverse_rate': self.foreign_inverse_rate,
        }

        if partner_bank_id:
            payment_vals['partner_bank_id'] = partner_bank_id

        total_amount_values = self._get_total_amounts_to_pay([batch_result])
        total_amount = total_amount_values['amount_by_default']
        currency = self.env['res.currency'].browse(batch_values['source_currency_id'])
        if total_amount_values['epd_applied']:
            payment_vals['amount'] = total_amount
            epd_aml_values_list = []
            conversion_date = self._get_conversion_date()
            for aml in batch_result['lines']:
                if aml.move_id._is_eligible_for_early_payment_discount(currency, self.payment_date):
                    epd_aml_values_list.append({
                        'aml': aml,
                        'amount_currency': -aml.amount_residual_currency,
                        'balance': currency._convert(-aml.amount_residual_currency, aml.company_currency_id, self.company_id, conversion_date),
                    })

            open_amount_currency = (batch_values['source_amount_currency'] - total_amount) * (-1 if batch_values['payment_type'] == 'outbound' else 1)
            open_balance = currency._convert(open_amount_currency, aml.company_currency_id, self.company_id, conversion_date)
            early_payment_values = self.env['account.move']\
                ._get_invoice_counterpart_amls_for_early_payment_discount(epd_aml_values_list, open_balance)
            for aml_values_list in early_payment_values.values():
                payment_vals['write_off_line_vals'] += aml_values_list
        return payment_vals


    def _create_payments(self):
        """
        This method is called when the wizard is submitted. It will create a move to reconcile with the payment difference

        Returns:
            list: account.payment
        """
        
        payments = super(AccountPaymentRegisterIgtf, self.with_context(skip_account_move_reversal=True))._create_payments()
        
        ignore_gtf = self.env.context.get("ignore_igtf", False)

        
        is_provider =  self.partner_type == 'supplier'

        due_currency_id = self.source_currency_id
        
        due_amount = due_currency_id._convert(self.source_amount_currency,self.currency_id,company=self.company_id,date=self.payment_date)
       
        for payment in payments:
            
            if payment.igtf_amount:

                amount = payment.amount
            
                if not ignore_gtf:
                    
                    due_amount += payment.igtf_amount 


                self.group_payment = False
                
                if (
                    float_compare(amount, due_amount, precision_rounding=self.currency_id.rounding) == 1
                    and payment.igtf_amount 
                    and self.payment_difference_handling != 'reconcile' 
                    and not self.group_payment
                ):
                    difference = amount - due_amount
                    
                    move_to_reconcile_with_payment_difference = (
                        self._create_move_to_reconcile_with_payment_difference(payment,difference,due_currency_id)
                    )
                    if move_to_reconcile_with_payment_difference:
                        move_to_reconcile_with_payment_difference.action_post()
                    
                        if is_provider:
                            self._reconcile_payment_provider_and_move_lines(
                                payment, move_to_reconcile_with_payment_difference
                            )
                        else:
                            self._reconcile_payment_and_move_lines(
                                payment, move_to_reconcile_with_payment_difference
                            )
                        payment.write({"advanced_move_ids": [(4, move_to_reconcile_with_payment_difference.id)]})
        return payments

    def _create_move_to_reconcile_with_payment_difference(self, payment, diff,due_currency_id):
        """
        Create a move to reconcile with the payment difference

        Args:
            payment (account.payment): Payment object

        Returns:
            account.move: Move object
        """
        
        advance_account_id = (
            payment.partner_id.default_advance_customer_account_id.id
            if payment.partner_type == "customer"
            else payment.partner_id.default_advance_supplier_account_id.id
        )

        partner_account_id = (
            payment.partner_id.property_account_receivable_id.id
            if payment.partner_type == "customer"
            else payment.partner_id.property_account_payable_id.id
        )

        reconcile = payment.move_id.line_ids.filtered(lambda line: line.account_id.id == partner_account_id)
     
        amount_currency = abs(reconcile.amount_residual_currency)
        amount_bs = abs(reconcile.amount_residual)
        currency = payment.currency_id
       

        
        if abs(amount_currency) != 0.0:
            # An advance is created with the surplus: before creating the entry it requires the
            # advance journal and the partner's account, with a clear message (the
            # UserError rolls back the whole operation, nothing is left half-done).
            self.env["l10n_ve_igtf.utils"].check_advance_config(
                self.company_id, payment.partner_id, payment.partner_type == "customer",
            )
            payment_line_ids = [
                Command.create(
                    {
                        "account_id": advance_account_id,
                        "amount_currency": -amount_currency,
                        "payment_id_advance": payment.id,
                        "currency_id":currency.id,
                        "debit": amount_bs if amount_bs < 0 else 0.0,
                        "credit": abs(amount_bs) if amount_bs > 0 else 0.0,
                    },
                ),
                Command.create(
                    {
                        "account_id": partner_account_id,
                        "amount_currency": amount_currency,
                        "payment_id_advance": payment.id,
                        "currency_id":currency.id,
                        "debit": amount_bs if amount_bs > 0 else 0.0,
                        "credit": abs(amount_bs) if amount_bs < 0 else 0.0,
                    },
                ),
            ]
                
            move_to_reconcile_with_payment_difference = self.env["account.move"].create(
                {
                    "journal_id": self.company_id.advance_payment_igtf_journal_id.id,
                    "date": payment.date,
                    "partner_id": payment.partner_id.id,
                    "vat": payment.partner_id.vat,
                    "ref": "RESTANTE DE PAGO EN DIVISA" + "(" + payment.name + ")",
                    "is_advance_move": True,
                    "line_ids": payment_line_ids,
                    "origin_payment_advanced_payment_id": payment.id
                }
            )

          
            return move_to_reconcile_with_payment_difference
        
    def _reconcile_payment_and_move_lines(self, payment, move):
        """
        Reconcile payment and move lines

        Args:
            payment (account.payment): Payment object
            move (account.move): Move object
        """
        asset_receivable_lines = move.line_ids.filtered(
            lambda x: x.account_id.account_type == "asset_receivable" and not x.reconciled and x.account_id.is_advance_account == True 
        )
        payment_line = payment.move_id.line_ids.filtered(
            lambda x: x.account_id.account_type == "asset_receivable" and not x.reconciled and x.account_id.is_advance_account == True 
        )
        if asset_receivable_lines and payment_line:
            payment_line_to_reconcile = self.env["account.move.line"].browse([payment_line.id])
            payment_line_to_reconcile |= asset_receivable_lines
            payment_line_to_reconcile.reconcile()

    def _reconcile_payment_provider_and_move_lines(self, payment, move):
        """
        Reconcile payment and move lines from provider.

        Args:
            payment (account.payment): Payment object
            move (account.move): Move object
        """
        liability_payable_lines = move.line_ids.filtered(
            lambda x: x.account_id.account_type == "liability_payable" and not x.reconciled and x.account_id.is_advance_account == True 
        )
        payment_line = payment.move_id.line_ids.filtered(
            lambda x: x.account_id.account_type == "liability_payable" and not x.reconciled and x.account_id.is_advance_account == True 
        )
        if liability_payable_lines and payment_line:
            payment_line_to_reconcile = self.env["account.move.line"].browse([payment_line.id])
            payment_line_to_reconcile |= liability_payable_lines
            payment_line_to_reconcile.reconcile()
