from odoo import api, fields, models,  Command, _
from odoo.tools.sql import column_exists, create_column
from odoo.tools import float_repr, float_is_zero, float_compare
from odoo.exceptions import UserError

import logging
_logger = logging.getLogger(__name__)



class AccountMove(models.Model):
    _inherit = "account.move"

    def _auto_init(self):
        if not column_exists(self.env.cr, "account_move", "amount_to_pay_igtf"):
            create_column(self.env.cr, "account_move", "amount_to_pay_igtf", "numeric")
            self.env.cr.execute("""
                UPDATE account_move
                SET amount_to_pay_igtf = 0.0
            """)
        if not column_exists(self.env.cr, "account_move", "amount_residual_igtf"):
            create_column(self.env.cr, "account_move", "amount_residual_igtf", "numeric")
            self.env.cr.execute("""
                UPDATE account_move
                SET amount_residual_igtf = 0.0
            """)
        return super()._auto_init()

    bi_igtf = fields.Monetary(string="BI IGTF", help="subtotal with igtf", copy=False, compute='compute_bi_igtf',store=True)

    is_advance_move = fields.Boolean(
        string="Is Advance Move?",
        store=True,
    )

    igtf_top_aply = fields.Float('Max Igtf amount to be apply', copy=False, compute='compute_bi_igtf',store=True)
    alter_bi_igtf = fields.Float('IGTF Apply',copy=False ,compute='compute_bi_igtf',store=True)
    foreign_bi_igtf = fields.Float('Foreigh Base imp Igtf',copy=False, compute='compute_bi_igtf',store=True)

    invoice_outstanding_credits_debits_widget_advance_payment = fields.Json(
        compute="_compute_payments_widget_to_reconcile_info_advance_payment",
    )
    origin_payment_advanced_payment_id = fields.Many2one("account.payment",copy=False)
 

    @api.depends('invoice_outstanding_credits_debits_widget', 'invoice_outstanding_credits_debits_widget_advance_payment')
    def _compute_invoice_has_outstanding(self):
        # override
        # First run Odoo's original logic
        super()._compute_invoice_has_outstanding()
        
        for move in self:
            # If super already set it to True, leave it as True.
            # If it is False, check our new field.
            if not move.invoice_has_outstanding:
                move.invoice_has_outstanding = bool(move.invoice_outstanding_credits_debits_widget_advance_payment)


    # RECONCILED PAYMENTS and advances ON INVOICE
    @api.depends('move_type', 'line_ids.amount_residual')
    def _compute_payments_widget_reconciled_info(self):
        # Account builds the widget (every key, can_open_move included) and the modules
        # chained after this one (l10n_ve_payment_extension) keep extending it.
        super()._compute_payments_widget_reconciled_info()
        # What this module adds: only posted invoices show reconciled payments
        # (account also builds the widget for draft ones) and every payment line
        # carries can_open_move, which decides if the popover shows the "View"
        # button. Some account builds do not compute it, so it is completed here
        # with the same rule as account (setdefault keeps the value if it exists).
        can_read_accounting = self.env.user.has_group('account.group_account_readonly')
        for move in self:
            if move.state != 'posted':
                move.invoice_payments_widget = False
                continue
            widget = move.invoice_payments_widget
            if not widget or not widget.get('content'):
                continue
            counterpart_moves = self.env['account.move'].browse(
                [vals['move_id'] for vals in widget['content'] if vals.get('move_id')]
            )
            moves_by_id = {m.id: m for m in counterpart_moves}
            content = []
            for vals in widget['content']:
                vals = dict(vals)
                counterpart = moves_by_id.get(vals.get('move_id'))
                vals.setdefault(
                    'can_open_move',
                    bool(
                        can_read_accounting
                        or (counterpart and (
                            counterpart.origin_payment_id
                            or counterpart.is_invoice(include_receipts=True)
                        ))
                    ),
                )
                content.append(vals)
            move.invoice_payments_widget = {**widget, 'content': content}

    # UNRECONCILED ADVANCE PAYMENTS
    def _compute_payments_widget_to_reconcile_info_advance_payment(self):
        for move in self:
            
            move.invoice_outstanding_credits_debits_widget_advance_payment = False

            if move.state != 'posted' \
                    or move.payment_state not in ('not_paid', 'partial') \
                    or not move.is_invoice(include_receipts=True):
                continue
            advance_accounts = False
            if move.move_type in ("out_invoice", "in_refund"):
                advance_accounts = self.env['account.account'].search([('is_advance_account', '=', True),('account_type','in',['liability_current'])])
            else:
                
                advance_accounts = self.env['account.account'].search([('is_advance_account', '=', True),('account_type','in',['asset_current'])])

            pay_term_lines = move.line_ids\
                .filtered(lambda line: line.account_id.account_type in ('asset_receivable', 'liability_payable') and  not line.account_id.is_advance_account)
            all_account_ids = (pay_term_lines.account_id | advance_accounts).ids

            domain = [
                ('account_id', 'in', all_account_ids),
                ('parent_state', '=', 'posted'),
                ('partner_id', '=', move.commercial_partner_id.id),
                ('reconciled', '=', False),
                '|', ('amount_residual', '!=', 0.0), ('amount_residual_currency', '!=', 0.0),
            ]
            
            payments_widget_vals = {'outstanding': True, 'content': [], 'move_id': move.id}

            if move.is_inbound():
                domain.append(('balance', '<', 0.0))
                payments_widget_vals['title'] = _('Anticipos')
            else:
                domain.append(('balance', '>', 0.0))
                payments_widget_vals['title'] = _('Anticipos')

            for line in self.env['account.move.line'].search(domain):
                # Solo se ofrece lo que nace de un pago: un asiento manual con una cuenta de anticipo
                # no es un anticipo y no debe aparecer en la factura (ticket 16874).
                if line.payment_id_advance or (
                        line.account_id.is_advance_account and line._l10n_ve_is_payment_origin()):
                    date_to_convert = max(move.invoice_date, line.date)
                    amount = False
                    vef_advance = move._l10n_ve_revalorize_applies(line)
                    if vef_advance:
                        # Anticipo en Bs contra factura en otra moneda (ticket 88205): histórico o tasa mayor
                        amount, date_to_convert = move._l10n_ve_advance_amount_date(
                            line, move._l10n_ve_revalorize_choice(
                                line.payment_id or line.move_id.origin_payment_advanced_payment_id))
                    elif line.currency_id == move.currency_id:
                        amount = abs(line.amount_residual_currency)
                        date_to_convert = line.date
                    elif (move.currency_id == move.company_currency_id
                            and line.currency_id != move.company_currency_id):
                        # Bs. invoice with a foreign-currency advance: the advance entry's value is proposed
                        # (its Bs. and its currency), without converting the currency at the invoice's rate
                        amount = abs(line.amount_residual)
                    else:
                    
                        if line.currency_id.id == line.move_id.company_currency_id.id: ## VEF payment

                            if line.payment_id.keep_alter_value_vef: #Keep values in alternate currency for VEF payments
                                
                                amount = line.currency_id._convert(
                                    abs(line.amount_residual),
                                    move.currency_id,
                                    move.company_id,
                                    line.date,
                                )
                                date_to_convert = line.date


                            else:

                                if line.currency_id == move.currency_id:
                                    amount = abs(line.amount_residual)
                                    date_to_convert = line.date

                                else:

                                    amount = line.currency_id._convert( #Not Keep values in alternate currency for VEF payments
                                        abs(line.amount_residual_currency),
                                        move.currency_id,
                                        move.company_id,
                                        date_to_convert
                                    )

                        else:

                            amount = line.currency_id._convert( #Not Keep values in alternate currency for VEF payments
                                abs(line.amount_residual_currency),
                                move.currency_id,
                                move.company_id,
                                date_to_convert
                            )
                                
                        
                                

                    if move.currency_id.is_zero(amount):
                        continue

                    payments_widget_vals['content'].append({
                        'journal_name': line.ref or line.move_id.name,
                        'move_name': line.move_id.name,
                        'ref': line.ref or "",
                        'date': fields.Date.to_string(line.date),
                        'account_payment_id': line.payment_id.id,
                        "amount": amount,
                        "id": line.id,
                        "move_id": line.move_id.id,
                        "payment_id": line.payment_id.id,
                        "keep_alter_value_vef": line.payment_id.keep_alter_value_vef,
                        "revalorize_wizard": vef_advance and move.company_id.revalorize_alter_mode == "mixed",
                        "position": move.currency_id.position,
                        "digits": [69, move.currency_id.decimal_places],
                        "payment_date": fields.Date.to_string(line.date),
                        "currency_id": move.currency_id.id,
                        "amount_residual_currency":abs(line.amount_residual_currency),
                        "date_to_convert": date_to_convert
                        
                    })
            
            if not payments_widget_vals['content']:
                continue

            move.invoice_outstanding_credits_debits_widget_advance_payment = payments_widget_vals

    # Unreconciled Payments
    @api.depends('move_type', 'line_ids.amount_residual')
    def _compute_payments_widget_to_reconcile_info(self):
        """Cada fila lleva `rate`: la tasa sin redondear (moneda del pago -> moneda de la factura)
        con la que se calculó `amount`, para que el cruce use exactamente la misma conversión."""
        super()._compute_payments_widget_to_reconcile_info()

        for move in self:
            move.invoice_outstanding_credits_debits_widget  = False

            if move.state != 'posted' \
                    or move.payment_state not in ('not_paid', 'partial') \
                    or not move.is_invoice(include_receipts=True):
                continue
            
            pay_term_lines = move.line_ids\
                .filtered(lambda line: line.account_id.account_type in ('asset_receivable', 'liability_payable') and  not line.account_id.is_advance_account)

            domain = [
                ('account_id', 'in', pay_term_lines.account_id.ids),
                ('parent_state', '=', 'posted'),
                ('partner_id', '=', move.commercial_partner_id.id),
                ('reconciled', '=', False),
                '|', ('amount_residual', '!=', 0.0), ('amount_residual_currency', '!=', 0.0),
            ]
            
            payments_widget_vals = {'outstanding': True, 'content': [], 'move_id': move.id}

            if move.is_inbound():
                domain.append(('balance', '<', 0.0))
                payments_widget_vals['title'] = _('Outstanding credits')
            else:
                domain.append(('balance', '>', 0.0))
                payments_widget_vals['title'] = _('Outstanding debits')

            for line in self.env['account.move.line'].search(domain):
                
                if not line.account_id.is_advance_account and not line.move_id.is_advance_move:
                    date_to_convert = max(move.invoice_date, line.date)
                    amount = False
                    accounting_rate = False
                    if line.currency_id == move.currency_id:
                        amount = abs(line.amount_residual_currency)
                        date_to_convert = line.date
                    else:
                    
                        if line.currency_id.id == move.company_currency_id.id: ## VEF payment

                            if line.payment_id.keep_alter_value_vef: #Keep values in alternate currency for VEF payments
                                
                                amount = line.currency_id._convert(
                                    abs(line.amount_residual),
                                    move.currency_id,
                                    move.company_id,
                                    line.date,
                                )
                                date_to_convert = line.date


                            else:
                                if line.currency_id == move.currency_id:
                                    amount = abs(line.amount_residual)
                                    date_to_convert = line.date

                                else:

                                    amount = line.currency_id._convert( #Not Keep values in alternate currency for VEF payments
                                        abs(line.amount_residual_currency),
                                        move.currency_id,
                                        move.company_id,
                                        date_to_convert
                                    )
                        
                        elif (
                            move.currency_id == move.company_currency_id
                            and line.date >= move.invoice_date
                            and line.amount_residual_currency
                        ):
                            # Pago en divisa de fecha igual o posterior a la de una factura en moneda de la compañía:
                            # el apunte ya fija cuántos Bs vale; la divisa no se devalúa. Se ofrece ese saldo en Bs
                            # (no la divisa reconvertida a la tasa del día, que difiere por el redondeo a centavos)
                            # con la tasa contable del propio pago, para que el cruce aplique exactamente lo mostrado.
                            amount = abs(line.amount_residual)
                            date_to_convert = line.date
                            # Tasa original si el crédito se usa en parte; la de su residual si se consume entero,
                            # para que cierre contra su propio saldo aun después de usarse en cuotas.
                            original = abs(line.balance) / abs(line.amount_currency)
                            partial = line.currency_id.compare_amounts(
                                move.amount_residual / original, abs(line.amount_residual_currency)) < 0
                            accounting_rate = original if partial else abs(line.amount_residual) / abs(line.amount_residual_currency)

                        else:

                            amount = line.currency_id._convert( #Not Keep values in alternate currency for VEF payments
                                abs(line.amount_residual_currency),
                                move.currency_id,
                                move.company_id,
                                date_to_convert
                            )
                            if move._l10n_ve_is_rounding_gap(line, amount, date_to_convert):
                                # El core absorbe esa brecha y aplica el saldo en Bs del apunte (ticket 16464).
                                # La tasa del cruce no cambia: hacerlo generaría diferencial en aplicaciones parciales.
                                amount = abs(line.amount_residual)

                    if move.currency_id.is_zero(amount):
                        continue
                            

                    payments_widget_vals['content'].append({
                        "journal_name": line.ref or line.move_id.name,
                        "move_name": line.move_id.name,
                        "ref": line.ref or "",
                        "date": fields.Date.to_string(line.date),
                        "account_payment_id": line.payment_id.id,
                        "amount": amount,
                        "id": line.id,
                        "move_id": line.move_id.id,
                        "payment_id": line.payment_id.id,
                        "keep_alter_value_vef": line.payment_id.keep_alter_value_vef,
                        "position": move.currency_id.position,
                        "digits": [69, move.currency_id.decimal_places],
                        "payment_date": fields.Date.to_string(line.date),
                        "currency_id": move.currency_id.id,
                        "amount_residual_currency":abs(line.amount_residual_currency),
                        "date_to_convert": date_to_convert,
                        "rate": accounting_rate or line.currency_id._get_conversion_rate(
                            line.currency_id, move.currency_id, move.company_id, date_to_convert,
                        ),
                    })


            if not payments_widget_vals["content"]:
                continue

            move.invoice_outstanding_credits_debits_widget = payments_widget_vals
    
    def _l10n_ve_is_rounding_gap(self, line, amount, date):
        """Whether `amount` (the line's foreign residual converted at `date`) differs from the line's booked
        company-currency residual only by the rounding of the foreign amount (half its smallest unit). Core
        reconciles the booked residual in that case, so it is what the widget must offer. Not when the line
        covers the whole invoice in its own currency: core then closes the invoice and books the cents as
        exchange difference, so the converted amount is the one that covers what gets applied."""
        self.ensure_one()
        if self.currency_id != self.company_currency_id or not line.amount_residual_currency:
            return False
        rate = line.currency_id._get_conversion_rate(line.currency_id, self.currency_id, self.company_id, date)
        if not line.currency_id.compare_amounts(self.amount_residual / rate, abs(line.amount_residual_currency)):
            return False
        tolerance = self.currency_id.round(rate * line.currency_id.rounding / 2)
        return self.currency_id.compare_amounts(abs(amount - abs(line.amount_residual)), tolerance) <= 0

    def _l10n_ve_revalorize_applies(self, line):
        """Ticket 88205: solo un anticipo en Bs (VEF) que se cruza contra una factura en OTRA moneda.
        VEF contra VEF no hay revalorización."""
        self.ensure_one()
        vef = self.env.ref("base.VEF", raise_if_not_found=False)
        payment = line.payment_id or line.move_id.origin_payment_advanced_payment_id
        return bool(
            vef and payment and payment.is_advance_payment
            and self.company_id.currency_id == vef
            and line.currency_id == vef and payment.currency_id == vef
            and self.currency_id != vef
        )

    def _l10n_ve_advance_amount_date(self, line, revalorize):
        """(monto en la moneda de la factura, fecha de valoración) del anticipo en Bs `line`.
        Histórico: los Bs al tipo del día del anticipo. Revalorizado: los Bs a la tasa de la fecha mayor entre la
        «Fecha de tasa» de la factura y la del anticipo."""
        self.ensure_one()
        date = max(self.invoice_date or line.date, line.date) if revalorize else line.date
        bs = abs(line.amount_residual_currency if revalorize else line.amount_residual)
        return line.currency_id._convert(bs, self.currency_id, self.company_id, date), date

    def _l10n_ve_revalorize_choice(self, payment):
        """True = tasa de la fecha mayor entre factura y anticipo; False = histórico (tasa del día del anticipo).

        Al aplicar el anticipo manda el check «Conservar monto alterno histórico» del pago (marcado = histórico).
        La configuración de la compañía solo define con qué valor nace ese check (Activo marcado, Desactivado
        desmarcado), así los anticipos registrados antes de cambiarla conservan su resultado. En Mixto, lo elegido
        en el wizard (contexto) tiene prioridad. Sin pago (anticipo sin registro de pago) se usa la compañía."""
        mode = self.company_id.revalorize_alter_mode
        if mode == "mixed":
            choice = self.env.context.get("l10n_ve_revalorize_choice")
            if choice:
                return choice == "revalorized"
        if not payment:
            return mode != "active"
        return not payment.keep_alter_value_vef

    def action_open_revalorize_wizard(self, line_id):
        self.ensure_one()
        wizard = self.env["l10n_ve.revalorize.advance.wizard"].create(
            {"move_id": self.id, "line_id": line_id})
        return {
            "type": "ir.actions.act_window",
            "name": _("Apply advance · %s", wizard.payment_id.name or ""),
            "res_model": "l10n_ve.revalorize.advance.wizard",
            "res_id": wizard.id,
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "new",
        }

    def _create_advance_payment_move(self, amount_residual, lines):
        self.ensure_one()
        advance_amount = 0.0
        widget = getattr(self, 'invoice_outstanding_credits_debits_widget_advance_payment', {}) or {}
        widget_content = widget.get('content', []) if isinstance(widget, dict) else []

        target_move_id = lines.move_id.id
        matched_content = next(
            (c for c in widget_content if c.get('move_id') == target_move_id), 
            None
        )
        
        advance_amount = matched_content.get('amount', 0.0) if matched_content else 0.0
        advance_amount_payment_curr = matched_content.get('amount_residual_currency', 0.0) if matched_content else 0.0

        conversion_date = matched_content.get('date_to_convert') if matched_content else False
        vef_line = lines.filtered(lambda l: l.id == (matched_content or {}).get('id'))[:1] or lines[:1]
        payment = lines.move_id.origin_payment_advanced_payment_id or lines.move_id.origin_payment_id
        vef_advance = self._l10n_ve_revalorize_applies(vef_line)
        revalorize = vef_advance and self._l10n_ve_revalorize_choice(payment)
        if vef_advance:
            advance_amount, conversion_date = self._l10n_ve_advance_amount_date(vef_line, revalorize)

        if not advance_amount or advance_amount == 0.0:
            raise UserError(_('The advance amount to apply was not found.'))            
       

        advance_amount_residual = amount_residual 
        if not payment:
            raise UserError(_('No associated Payment record found.'))
        
        is_customer = self.move_type in ["out_invoice", "in_refund"]
        
        receivable_payable_line = self.line_ids.filtered(
            lambda l: l.account_id.account_type in ("asset_receivable", "liability_payable")
        )
        if not receivable_payable_line:
            raise UserError(_('No accounts receivable/payable line found on the invoice.'))            
        account_rp = receivable_payable_line.account_id.id
        
        igtf_amount = 0.0
        is_igtf_journal = (
            payment.journal_id.is_igtf
            if (
                self.partner_id._check_igtf_apply_improved(self.move_type)
                and not self.journal_id.is_purchase_international
            )
            else False
        )
   
            
        base_amount_applied = min(advance_amount_residual, advance_amount)

        # Escalar el monto en moneda de pago a la porción realmente aplicada
        applied_payment_curr = advance_amount_payment_curr
        if advance_amount > 0:
            applied_payment_curr = payment.currency_id.round(
                advance_amount_payment_curr * (base_amount_applied / advance_amount))

         # --- Configuración de Cuentas ---
        advance_line = lines.filtered_domain([
            '|',
                '&', ('account_id.account_type', '=', 'liability_current'), ('account_id.is_advance_account', '=', True),
                '&', ('account_id.account_type', '=', 'asset_current'), ('account_id.is_advance_account', '=', True),
            ('account_id.reconcile', '=', True)
        ])
        
        advance_line = advance_line.account_id[:1]

        self.env["l10n_ve_igtf.utils"].check_advance_config(
            self.company_id, self.partner_id, is_customer, need_account=not advance_line,
        )
        if not advance_line:
            advance_line = self.partner_id._get_advance_account(is_customer, self.company_id)
        
        advance_val = False
        counter_part_val = False
        if is_customer:
            name_rp, name_adv = "CUENTA POR COBRAR CLIENTE", "ANTICIPO/CLIENTE"
            account_adv = advance_line.id
            igtf_account = self.env.company.customer_account_igtf_id.id
        else:
            name_rp, name_adv = "CUENTA POR PAGAR PROVEEDOR", "ANTICIPO/PROVEEDOR"
            account_adv = advance_line.id
            igtf_account = self.env.company.supplier_account_igtf_id.id

        common_vals = {
            "partner_id": self.partner_id.id,
            "payment_id_advance": payment.id,
            "reconciled": False,
            "date": conversion_date,
        }

        advance_val = {
            "name": name_adv,
            "account_id": account_adv,
            }
        
        counter_part_val = {
            "name": name_rp,
            "account_id": account_rp,
        }   
        igtf_in_invoice_curr = 0.0
        if is_igtf_journal:
            # The advance carries the amount with IGTF included; principal +
            # IGTF is consumed. The IGTF comes from the amount being crossed (not from the gross
            # advance amount) and the last consumption takes what remains, with no loose cents.
            applied_payment_curr, base_amount_applied, igtf_amount, igtf_in_invoice_curr = \
                self._igtf_advance_cross_amounts(
                    payment, advance_amount, advance_amount_payment_curr,
                    advance_amount_residual, conversion_date,
                )

        # --- Bs. invoice with a foreign-currency advance ---
        # The widget proposes the advance entry's value and the cross takes it: the advance currency is consumed
        # at ITS value (its Bs. and its currency) and the invoice closes with its exact Bs. The
        # rounding cents of the currency (up to half a cent in Bs.) are not exchange difference.
        company_currency = self.company_id.currency_id
        force_balance = None
        advance_own_balance = None
        if (not is_igtf_journal and self.currency_id == company_currency
                and payment.currency_id != company_currency):
            advance_bs = abs(lines.amount_residual)
            advance_cur = abs(lines.amount_residual_currency)
            if advance_bs and advance_cur:
                tolerance = company_currency.round(
                    payment.currency_id.rounding / 2.0 * advance_bs / advance_cur) + company_currency.rounding
                if abs(advance_bs - advance_amount_residual) <= tolerance:
                    base_amount_applied = advance_amount_residual
                    applied_payment_curr = advance_cur
                    advance_own_balance = advance_bs
                elif advance_bs > advance_amount_residual:
                    base_amount_applied = advance_amount_residual
                    applied_payment_curr = payment.currency_id.round(
                        advance_cur * advance_amount_residual / advance_bs)
                    advance_own_balance = company_currency.round(advance_bs * applied_payment_curr / advance_cur)
                else:
                    base_amount_applied = advance_bs
                    applied_payment_curr = advance_cur
                    advance_own_balance = advance_bs
                force_balance = base_amount_applied

        # --- Forzar balance cuando el cruce cubre exactamente el residual ---
        factura_line = receivable_payable_line
        # With the rounding accounts enabled nothing is forced: the cents go to their own line
        # (see `_same_currency_advance_rounding_line`). Without the option, the balance is forced
        # only when the difference is rounding (as before).
        same_currency_cross = (
            force_balance is None and not is_igtf_journal
            and abs(base_amount_applied - advance_amount_residual) <= self.currency_id.rounding
            and payment.currency_id == self.currency_id)
        use_rounding_line = same_currency_cross and bool(self._igtf_rounding_account(is_customer))
        if same_currency_cross and not use_rounding_line:
            force_balance = self._igtf_cross_force_balance(
                payment, applied_payment_curr, factura_line, conversion_date)

        # --- Construcción de las Líneas base ---
        line_vals = self.prepare_advance_payment_vals(
            payment, base_amount_applied, advance_val, counter_part_val,
            conversion_date, common_vals,
            amount_payment_curr=applied_payment_curr,
            force_balance=force_balance)
        
        if use_rounding_line:
            line_vals = self._same_currency_advance_rounding_line(
                line_vals, payment, conversion_date, is_customer)

        if advance_own_balance is not None:
            line_vals = self._advance_cross_own_value_line(
                line_vals, payment, advance_own_balance, force_balance, conversion_date, is_customer)

        if is_igtf_journal and igtf_amount > 0.0:

            line_vals = self.prepare_igtf_payment_vals(
                line_vals, payment, igtf_amount, igtf_account, conversion_date, common_vals
            )
            line_vals = self._igtf_cross_rounding_line(
                line_vals, payment, igtf_amount, conversion_date, is_customer)
               
        if vef_advance and not revalorize:
            line_vals = self._l10n_ve_historic_alt_at_applied_rate(line_vals, vef_line)

        # --- Entry Creation ---
        advance_journal = self.company_id.advance_payment_igtf_journal_id
        
        return self.env["account.move"].create({
            "journal_id": advance_journal.id,
            "date": conversion_date if (vef_advance or not payment.keep_alter_value_vef) else payment.date,
            "partner_id": self.partner_id.id,
            "ref": "CRUCE DE ANTICIPO",
            "line_ids": line_vals,
            "is_advance_move": True,
            "currency_id": payment.currency_id.id,
            "origin_payment_advanced_payment_id": payment.id, 
        })

    def _l10n_ve_historic_alt_at_applied_rate(self, line_vals, vef_line):
        """Ticket 88205: cruce HISTÓRICO de un anticipo en Bs contra una factura en la moneda alterna.

        Los Bs del anticipo cierran la factura a su valor de la fecha de tasa aplicada (la mayor entre la fecha de
        tasa de la factura y la del anticipo). Si el alterno del cruce quedara al del día del anticipo, la factura se
        cerraría por más alterno del que valen los Bs que se le entregan (sobrecierre) y la diferencia sólo
        aparecería en Bs (EXCH nativo con alterno 0). Con ambas líneas del cruce al alterno de la tasa aplicada, el
        motor genera la diferencia alterna contra el pago y el EXCH nativo lleva su alterno."""
        self.ensure_one()
        company = self.company_id
        foreign = company.foreign_currency_id
        if not (company.l10n_ve_use_foreign_exchange_diff and foreign and foreign != company.currency_id
                and self.currency_id == foreign):
            return line_vals
        applied_date = self._l10n_ve_advance_amount_date(vef_line, True)[1]
        if applied_date == vef_line.date or len(line_vals) != 2:
            return line_vals
        for command in line_vals:
            vals = command[2]
            balance = vals["balance"]
            alt = foreign.round(company.currency_id._convert(abs(balance), foreign, company, applied_date))
            vals["foreign_debit_adjustment" if balance > 0 else "foreign_credit_adjustment"] = alt
        return line_vals

    def _igtf_cross_force_balance(self, payment, applied_payment_curr, invoice_line, conversion_date):
        """Bs. to force in the cross of an advance that exactly covers the balance of the
        invoice, or None.

        Forcing the Bs. of the cross to those of the invoice balance only serves to absorb
        rounding cents. If the difference is a REAL rate difference (the
        advance and the invoice are from different days), forcing it sends the whole exchange difference
        to the advance account and the receivables close with no difference: the
        exchange note on sales never appears and the internal entry falls on the advance,
        unlike a normal payment. With different dates the difference then stays
        in the invoice's receivables, where the notes logic or the exchange
        entry sees it, just like in a payment through the wizard.
        """
        self.ensure_one()
        company = self.company_id
        company_currency = company.currency_id
        residual_bs = abs(invoice_line.amount_residual)
        if payment.currency_id == company_currency:
            unforced = abs(applied_payment_curr)
        else:
            unforced = payment.currency_id._convert(
                abs(applied_payment_curr), company_currency, company,
                fields.Date.to_date(conversion_date),
            )
        # Rounding only: at most one unit of the payment currency (in Bs.) plus a cent, and the
        # same rate on both dates. A real rate difference is far larger and is never forced.
        if not self._igtf_rounding_absorbable(payment.currency_id, conversion_date):
            return None
        tolerance = company_currency.round(payment.currency_id._convert(
            payment.currency_id.rounding, company_currency, company,
            fields.Date.to_date(conversion_date))) + company_currency.rounding
        if float_compare(abs(unforced - residual_bs), tolerance, precision_rounding=company_currency.rounding) <= 0:
            return residual_bs
        return None

    def _igtf_advance_cross_amounts(self, payment, advance_amount, advance_amount_payment_curr,
                                    invoice_residual, conversion_date):
        """Amounts of the cross of an advance with IGTF against this invoice.

        The advance holds the gross amount (principal + IGTF). The principal that
        closes the invoice (or all that it can reach) is crossed, plus the IGTF of that principal:

        * If the advance suffices: principal = invoice balance and IGTF = the one
            needed to close it (what is missing from the cap).
        * If it does not suffice: the whole advance is consumed; principal = gross / (1 + %) and
            IGTF = gross - principal. It is the only place where it is split by dividing, and
            the IGTF is left as a subtraction so the sum is exact.

        Returns (consumed in payment currency, consumed in invoice
        currency, IGTF in payment currency, IGTF in invoice currency).
        """
        self.ensure_one()
        company = self.company_id
        cur_inv, cur_pay = self.currency_id, payment.currency_id
        pct = (company.igtf_percentage or 0.0) / 100.0
        ratio = (advance_amount / advance_amount_payment_curr) if advance_amount_payment_curr else 1.0
        if cur_pay == cur_inv:
            ratio = 1.0
        principal_close = cur_pay.round(invoice_residual / ratio) if ratio else invoice_residual
        if payment._igtf_is_skipped():
            # The payment was flagged "do not apply IGTF": its amount carries no IGTF, so the
            # cross consumes only principal and creates no IGTF (same as before this change).
            principal_pay = min(principal_close, advance_amount_payment_curr)
            consumed_pay = cur_pay.round(principal_pay)
            return consumed_pay, cur_inv.round(consumed_pay * ratio), 0.0, 0.0
        igtf_close = self.env["l10n_ve_igtf.utils"].igtf_for_principal(
            self, principal_close, cur_pay, conversion_date, company=company,
        )
        if cur_pay.compare_amounts(principal_close + igtf_close, advance_amount_payment_curr) <= 0:
            principal_pay, igtf_pay = principal_close, igtf_close
        else:
            principal_pay = cur_pay.round(advance_amount_payment_curr / (1.0 + pct))
            igtf_pay = cur_pay.round(advance_amount_payment_curr - principal_pay)
        consumed_pay = cur_pay.round(principal_pay + igtf_pay)
        consumed_inv = cur_inv.round(consumed_pay * ratio)
        igtf_inv = cur_inv.round(igtf_pay * ratio)
        return consumed_pay, consumed_inv, igtf_pay, igtf_inv

    def _igtf_rounding_absorbable(self, payment_currency, conversion_date):
        """Is the cents difference between the payment (or cross) and these invoices only rounding?

        * Bolivar invoice: yes. It does not change with the rate; the extra or missing Bs. come from
            rounding the dollar base to cents (C01 and C02), even if the dates differ.
        * Foreign-currency invoice of the same day as the payment, or with the same rate on different days: yes.
        * Foreign-currency invoice with another date and another rate: no. Each day has its rate and that
            difference is a legitimate exchange difference that must stay as such."""
        if not self:
            return True
        company = self[:1].company_id
        company_currency = company.currency_id
        if all(invoice.currency_id == company_currency for invoice in self):
            return True
        invoice_dates = {invoice.invoice_date or invoice.date for invoice in self}
        if invoice_dates == {conversion_date}:
            return True
        Currency = self.env["res.currency"]
        foreign = (self.mapped("currency_id") | payment_currency) - company_currency
        for invoice_date in invoice_dates:
            for currency in foreign:
                at_invoice = Currency._get_conversion_rate(currency, company_currency, company, invoice_date)
                at_payment = Currency._get_conversion_rate(currency, company_currency, company, conversion_date)
                if not float_is_zero(at_invoice - at_payment, precision_digits=6):
                    return False
        return True

    def _igtf_rounding_account(self, is_customer):
        """The IGTF rounding difference account of the company for this side, or an empty
        recordset when the option is off or the account is not set."""
        company = self.company_id
        if not company.igtf_rounding_diff_enabled:
            return self.env["account.account"]
        return (
            company.igtf_rounding_diff_customer_account_id
            if is_customer else company.igtf_rounding_diff_supplier_account_id
        )

    def _same_currency_advance_rounding_line(self, line_vals, payment, conversion_date, is_customer):
        """Cross of an advance in the SAME foreign currency as the invoice, with the rounding
        accounts enabled: nothing is forced. If the cross closes the invoice with a difference
        that is only cents rounding, the invoice line takes its exact Bs. and the cents go to a
        dedicated line of the cross (Bs. only). A real rate difference (other date and rate) or
        a difference larger than rounding is left alone: it stays on the invoice, where the
        exchange difference sees it."""
        self.ensure_one()
        account = self._igtf_rounding_account(is_customer)
        rp_line = self.line_ids.filtered(
            lambda l: l.account_id.account_type in ("asset_receivable", "liability_payable"))
        if not account or len(line_vals) < 2 or not rp_line:
            return line_vals
        if not self._igtf_rounding_absorbable(payment.currency_id, conversion_date):
            return line_vals
        company = self.company_id
        company_currency = company.currency_id
        pay_currency = payment.currency_id
        date = fields.Date.to_date(conversion_date)
        advance, counterpart = line_vals[0][2], line_vals[1][2]
        residual_bs = company_currency.round(abs(sum(rp_line.mapped("amount_residual"))))
        tolerance = company_currency.round(pay_currency._convert(
            pay_currency.rounding, company_currency, company, date)) + company_currency.rounding
        if abs(abs(counterpart["balance"]) - residual_bs) > tolerance:
            return line_vals
        counterpart["balance"] = residual_bs if counterpart["balance"] > 0 else -residual_bs
        rounding = company_currency.round(-(advance["balance"] + counterpart["balance"]))
        if not company_currency.is_zero(rounding):
            line_vals.append(Command.create({
                "name": _("Foreign currency advance rounding difference"),
                "currency_id": pay_currency.id,
                "amount_currency": 0.0,
                "balance": rounding,
                "account_id": account.id,
                "partner_id": self.partner_id.id,
                "date": conversion_date,
                "reconciled": False,
            }))
        return line_vals

    def _advance_cross_own_value_line(self, line_vals, payment, advance_own_balance, invoice_balance,
                                      conversion_date, is_customer):
        """Cross of a foreign-currency advance with a Bs. invoice: if the company enabled the rounding
        accounts, the advance line carries the own value of what it consumes (its Bs.), the invoice
        line its exact Bs. and the cents of difference go to a dedicated line of the cross (Bs.
        only). So the advance is left with no exchange difference. Without the option, the cross closes the invoice
        with its Bs. on both lines and the cents are fixed by the native exchange difference."""
        self.ensure_one()
        company = self.company_id
        account = (
            company.igtf_rounding_diff_customer_account_id
            if is_customer else company.igtf_rounding_diff_supplier_account_id
        )
        if not company.igtf_rounding_diff_enabled or not account or len(line_vals) < 2:
            return line_vals
        company_currency = company.currency_id
        advance, counterpart = line_vals[0][2], line_vals[1][2]
        advance["balance"] = advance_own_balance if advance["balance"] > 0 else -advance_own_balance
        counterpart["balance"] = invoice_balance if counterpart["balance"] > 0 else -invoice_balance
        rounding = company_currency.round(-(advance["balance"] + counterpart["balance"]))
        if not company_currency.is_zero(rounding):
            line_vals.append(Command.create({
                "name": _("Foreign currency advance rounding difference"),
                "currency_id": payment.currency_id.id,
                "amount_currency": 0.0,
                "balance": rounding,
                "account_id": account.id,
                "partner_id": self.partner_id.id,
                "date": conversion_date,
                "reconciled": False,
            }))
        return line_vals

    def _igtf_cross_rounding_line(self, line_vals, payment, igtf_amount, conversion_date, is_customer):
        """Advance cross with IGTF: if the company enabled the rounding accounts and the cross
        closes the invoice with a difference that is only cents rounding, the payment on the
        invoice is left at its exact Bs., the IGTF is currency x rate of the day and the cents go to
        a dedicated line of the cross (Bs. only, amount in currency 0,00), the same as in a payment.
        The cross always balances. With another date and rate, with a difference larger than
        rounding or with the option off nothing changes: the difference stays on the invoice, where
        the exchange difference or the note sees it."""
        self.ensure_one()
        company = self.company_id
        if not company.igtf_rounding_diff_enabled:
            return line_vals
        account = (
            company.igtf_rounding_diff_customer_account_id
            if is_customer else company.igtf_rounding_diff_supplier_account_id
        )
        rp_line = self.line_ids.filtered(
            lambda l: l.account_id.account_type in ("asset_receivable", "liability_payable"))
        if not account or len(line_vals) < 3 or not rp_line:
            return line_vals
        if not self._igtf_rounding_absorbable(payment.currency_id, conversion_date):
            return line_vals
        company_currency = company.currency_id
        pay_currency = payment.currency_id
        date = fields.Date.to_date(conversion_date)
        vals = [line[2] for line in line_vals]
        advance, counterpart, igtf = vals[0], vals[1], vals[2]
        residual_bs = company_currency.round(abs(sum(rp_line.mapped("amount_residual"))))
        # the cross must close the invoice: its Bs. without rounding differ only by the cents
        tolerance = company_currency.round(pay_currency._convert(
            pay_currency.rounding, company_currency, company, date)) + company_currency.rounding
        if abs(abs(counterpart["balance"]) - residual_bs) > tolerance:
            return line_vals
        igtf_exact = company_currency.round(pay_currency._convert(
            pay_currency.round(igtf_amount), company_currency, company, date))
        counterpart["balance"] = residual_bs if counterpart["balance"] > 0 else -residual_bs
        igtf["balance"] = igtf_exact if igtf["balance"] > 0 else -igtf_exact
        rounding = company_currency.round(-(advance["balance"] + counterpart["balance"] + igtf["balance"]))
        if abs(rounding) > tolerance:
            return line_vals
        if not company_currency.is_zero(rounding):
            line_vals.append(Command.create({
                "name": _("IGTF rounding difference"),
                "currency_id": pay_currency.id,
                "amount_currency": 0.0,
                "balance": rounding,
                "account_id": account.id,
                "partner_id": self.partner_id.id,
                "date": conversion_date,
                "reconciled": False,
            }))
        return line_vals

    def prepare_advance_payment_vals(self, payment, amount, advance_values, counter_part_values, date, common_vals, amount_payment_curr=None, force_balance=None):
        self.ensure_one()
        sign = 1 if payment.payment_type == 'inbound' else -1

        if payment.currency_id == self.currency_id:
            amount_advance = amount * sign
        elif amount_payment_curr:
            amount_advance = amount_payment_curr * sign
        else:
            amount_advance = self.currency_id._convert(
                amount * sign,  payment.currency_id, self.company_id, date )

        if force_balance is not None:
            advance_balance = force_balance * sign
        elif payment.currency_id == self.company_id.currency_id:
            advance_balance = amount_advance
        elif amount_payment_curr:
            advance_balance = payment.currency_id._convert(
                amount_payment_curr * sign,  self.company_id.currency_id, self.company_id, date )
        else:
            advance_balance = self.currency_id._convert(
                amount * sign,  self.company_id.currency_id, self.company_id, date )
        
        line_vals = []

        line_vals.append(Command.create({
            'name': advance_values['name'],
            'account_id': advance_values['account_id'],
            'currency_id': payment.currency_id.id,
            'balance': advance_balance,          # Línea principal
            'amount_currency': amount_advance,
            **common_vals
        }))

        line_vals.append(Command.create({
            'name': counter_part_values['name'],
            'account_id': counter_part_values['account_id'],
            'currency_id':  payment.currency_id.id,
            'balance': -advance_balance,
            'amount_currency': -amount_advance,
            **common_vals
        }))
        
        return line_vals
    
    def prepare_igtf_payment_vals(self, vals, payment, igtf_to_pay, igtf_account_id, date, common_vals):
        self.ensure_one()
        is_inbound = payment.payment_type == 'inbound'

        igtf_amount = igtf_to_pay

        igtf_balance = payment.currency_id._convert(
            igtf_amount, self.company_currency_id, self.company_id, date
        )

        
        if isinstance(vals[1], tuple) and len(vals[1]) == 3:
            partner_line_dict = vals[1][2]
        else:
            partner_line_dict = vals[1]

       
        if is_inbound:
            val = payment.currency_id.round(partner_line_dict['amount_currency'] + igtf_amount)
            partner_line_dict['amount_currency'] = val

            val2 = payment.currency_id.round(partner_line_dict['balance'] + igtf_balance)
            partner_line_dict['balance'] = val2
        else:
            val = payment.currency_id.round(partner_line_dict['amount_currency'] - igtf_amount)
            partner_line_dict['amount_currency'] = val

            val2 = payment.currency_id.round(partner_line_dict['balance'] - igtf_balance)
            partner_line_dict['balance'] = val2


        total_balance_prev = 0.0
        for line in vals:
            line_dict = line[2] if isinstance(line, tuple) and len(line) == 3 else line
            if isinstance(line_dict, dict):
                total_balance_prev += line_dict.get('balance', 0.0)
        
        igtf_residual_amount_currency = -sum(
            (l[2] if isinstance(l, tuple) and len(l) == 3 else l).get('amount_currency', 0.0)
            for l in vals if isinstance(l, (dict, tuple))
        )

        igtf_residual_balance = self.company_currency_id.round(-total_balance_prev)

        vals.append(Command.create({
            'name': 'IGTF',
            'account_id': igtf_account_id,  
            'currency_id': payment.currency_id.id,
            'balance': igtf_residual_balance,                
            'amount_currency': payment.currency_id.round(igtf_residual_amount_currency),   
            **common_vals
        }))
        
        return vals

    def _reconcile_move_with_payment_difference(self, payment_move, cross_move):
        """
        Realiza una doble conciliación entre un asiento de factura (self) y un asiento de cruce/pago (cross_move).

        El proceso concilia:
        1. Las líneas de Cuentas de Anticipo (Advance Account) para marcar el uso del anticipo.
        2. Las líneas de Cuentas por Cobrar/Pagar (A/R o A/P) para cerrar la deuda de la factura.

        :param account.move payment_move: El asiento de pago/anticipo original (ya no usado, se usa self.line_ids).
        :param account.move cross_move: El asiento de cruce de anticipo recién creado.
        :return: True si la conciliación fue exitosa.
        :rtype: bool
        """
        self.ensure_one()
        is_customer = False

        if self.move_type in ["out_invoice", "in_refund"]:
            is_customer = True
        elif self.move_type in ["in_invoice", "out_refund"]:
            is_customer = False
        else:
            return False 

        company = self.company_id
        self = self.with_company(company)
        cross_move = cross_move.with_company(company)
        cross_move.action_post()


        advance_line = payment_move.line_ids.filtered_domain([
            '|',
                '&', ('account_id.account_type', '=', 'liability_current'), ('account_id.is_advance_account', '=', True),
                '&', ('account_id.account_type', '=', 'asset_current'), ('account_id.is_advance_account', '=', True),
            ('account_id.reconcile', '=', True)
        ])

        advance_line = advance_line.account_id[:1]

        if not advance_line:
            
            advance_line = self.partner_id._get_advance_account(is_customer, self.company_id)
                

        original_advance_lines = payment_move.line_ids.filtered(
            lambda l: l.account_id.id == advance_line.id
        )
        cross_advance_lines = cross_move.line_ids.filtered(
            lambda l: l.account_id.id == advance_line.id
        )

        advance_lines_to_reconcile = original_advance_lines + cross_advance_lines

        for line in advance_lines_to_reconcile:
            if not line.date_maturity:
                line.date_maturity = line.date

                
        advance_lines_to_reconcile.reconcile()

        
        asset_types = ["asset_receivable", "liability_payable"]
        
        cross_rp_lines = cross_move.line_ids.filtered(
            lambda l: l.account_id.account_type in asset_types
        )
        
        invoice_rp_lines = self.line_ids.filtered(
            lambda l: l.account_id.account_type in asset_types
        )

        rp_lines_to_reconcile = cross_rp_lines + invoice_rp_lines

        for line in rp_lines_to_reconcile:
            if not line.date_maturity:
                line.date_maturity = line.date


        rp_lines_to_reconcile.reconcile()

        # Force-recomputes `payment_state` on the invoice -- this
        # reconciliation is built by hand over plain `account.move`
        # entries (never a real `account.payment`), and that path can
        # leave `payment_state` stuck on whatever value was stored right
        # before this cross settled (ej. still 'partial' after
        # `amount_residual` already reached 0), instead of picking up
        # core's own recompute. Same lazy pattern as
        # `account.partial.reconcile.unlink()` (`l10n_ve_accountant`).
        self.env.add_to_compute(
            self.env['account.move']._fields['payment_state'], self
        )

        return True
    
    def js_assign_outstanding_line(self, line_id):
        """Asigna un crédito pendiente; si el pago y la factura difieren de moneda, fija
        `l10n_ve_widget_rates` ({línea: moneda de la contraparte por unidad de la suya}) para
        aplicar el monto del widget. Excluye retenciones y la ND de IGTF, que conservan la tasa
        del pago."""
        self.ensure_one()

        outstanding_line = self.env["account.move.line"].browse(line_id)
        payment_move = outstanding_line.move_id
        
        
        is_advance_payment = payment_move.is_advance_move or payment_move.origin_payment_advanced_payment_id or (
            payment_move.origin_payment_id and payment_move.origin_payment_id.is_advance_payment
        )
        initial_residual = abs(self.amount_residual)
        if is_advance_payment:
            
            
            move_to_reconcile = self._create_advance_payment_move(
                initial_residual, 
                outstanding_line
            ) 
            
            self._reconcile_move_with_payment_difference(
                outstanding_line.move_id, 
                move_to_reconcile
            )

            return

        if (
            outstanding_line.currency_id != self.currency_id
            and not self.env.context.get('l10n_ve_exchange_is_retention_reconcile')
            and not getattr(self, 'l10n_ve_igtf_note_debit_origin', False)
        ):
            widget = self.invoice_outstanding_credits_debits_widget or {}
            entry = next((c for c in widget.get('content', []) if c['id'] == line_id), None)
            if entry and entry.get('rate'):
                rates = {line_id: entry['rate']}
                if self.currency_id == self.company_currency_id:
                    rates = {
                        line.id: 1.0 / entry['rate']
                        for line in self.line_ids.filtered(
                            lambda l: l.account_id == outstanding_line.account_id and not l.reconciled
                        )
                    }
                self = self.with_context(l10n_ve_widget_rates=rates)
        return super().js_assign_outstanding_line(line_id)

    def js_remove_outstanding_partial(self, partial_id):
        self.ensure_one()

        partial = self.env["account.partial.reconcile"].browse(partial_id)
        partial_move_id = next((m for m in (partial.credit_move_id.move_id, partial.debit_move_id.move_id) if m.origin_payment_id or m.origin_payment_advanced_payment_id), None)
        move_credit = partial.credit_move_id.move_id
        move_debit = partial.debit_move_id.move_id
        
        payment_id = False
        if partial_move_id:
            payment_id = partial_move_id.origin_payment_id or partial_move_id.origin_payment_advanced_payment_id
      
        factura = None
        if move_credit.move_type in ['out_invoice', 'in_invoice']:
            factura = move_credit
        elif move_debit.move_type in ['out_invoice', 'in_invoice']:
            factura = move_debit



        if partial_move_id and payment_id.advanced_move_ids:
            cross_move_ids = payment_id.advanced_move_ids.filtered(lambda m: m.state not in ('draft', 'cancel')).ids
            if cross_move_ids and payment_id.move_id.id == partial_move_id.id:
                return {
                    "name": "Alerta",
                    "type": "ir.actions.act_window",
                    "res_model": "move.action.cancel.advance.payment.wizard",
                    "views": [[False, "form"]],
                    "target": "new",
                    "context": {
                        "default_move_id": factura.id,
                        "default_cross_move_ids": cross_move_ids,
                        "default_payment_id": payment_id.id if payment_id else False,
                        "default_partial_id": partial_id,
                    },
                }
            else:
                
                executed = self.remove_igtf_from_account_move(partial_id)
                partial = self.env["account.partial.reconcile"].browse(partial_id)
                if partial:
                    self.cancel_advance_payment_transaction(payment_id, partial_move_id)
                return
            
        executed = self.remove_igtf_from_account_move(partial_id)
        partial = self.env["account.partial.reconcile"].browse(partial_id)

        if not executed and partial:
            return super().js_remove_outstanding_partial(partial.id)
    
    def cancel_advance_payment_transaction(self, origin_payment_id, partial_reconcile):
        if not partial_reconcile:
            raise UserError(_("The partial reconciliation record is mandatory for cancellation."))        
        
        partial_reconcile = partial_reconcile.with_context(move_action_cancel_advance_payment=True)
        partial_reconcile.line_ids.remove_move_reconcile()
        partial_reconcile.button_draft()
        partial_reconcile.button_cancel()
        partial_reconcile.write({'origin_payment_advanced_payment_id': False})
        origin_payment_id.write({'advanced_move_ids': [(3, partial_reconcile.id)]})

    def _compute_amount(self):
        """Recompute what was computed from the amounts while these were being computed.

        The amounts of a draft move come from ``tax_totals``, whose IGTF summary reads ``bi_igtf``,
        and ``bi_igtf`` reads ``payment_state``. Both depend on ``amount_residual``: when they are
        still pending at that point they are computed from the residual amount of before, and
        nothing computes them again, so a settled invoice stays partially paid.
        """
        dependents = [
            field
            for field in (self._fields["payment_state"], *self.pool.field_computed[self._fields["bi_igtf"]])
            if field.store
        ]
        pending = {field: self.env.records_to_compute(field) & self for field in dependents}
        super()._compute_amount()
        for field, records in pending.items():
            self.env.add_to_compute(field, self.env.not_to_compute(field, records))

    def _igtf_move_pays_igtf_apart(self, move):
        """True if the payment/cross `move` pays IGTF but without an IGTF line in its
        entry. `l10n_ve_igtf_note_debit` overrides it: there the IGTF goes in a
        separate debit note."""
        return False

    def _igtf_cap_state(self):
        """IGTF cap of the invoice and what has already been charged, in the invoice currency.

        It comes from what is APPLIED (the reconciliation partials of the invoice), not from
        what is stored on each payment: a payment can be applied only in part or to
        several invoices, and its IGTF is attributed to this invoice in proportion to
        what was crossed with it.

        * cap     = % x (invoice total - what was paid WITHOUT IGTF)
        * charged = IGTF of payments/crosses with IGTF, prorated by what was applied
        """
        self.ensure_one()
        company = self.company_id
        pct = (company.igtf_percentage or 0.0) / 100.0
        igtf_accounts = company.customer_account_igtf_id | company.supplier_account_igtf_id
        lines = self.line_ids.filtered(
            lambda l: l.account_id.account_type in ("asset_receivable", "liability_payable"))
        partials = (lines.matched_debit_ids | lines.matched_credit_ids).sudo()
        exchange_moves = partials.exchange_move_id
        without_igtf = 0.0
        charged = 0.0
        for partial in partials:
            if partial.debit_move_id in lines:
                inv_amount, other = partial.debit_amount_currency, partial.credit_move_id
            else:
                inv_amount, other = partial.credit_amount_currency, partial.debit_move_id
            move = other.move_id
            if move in exchange_moves:
                continue
            igtf_lines = move.line_ids.filtered(lambda l: l.account_id in igtf_accounts)
            if not igtf_lines:
                if self._igtf_move_pays_igtf_apart(move):
                    continue  # the IGTF of this payment is charged separately (debit note)
                without_igtf += abs(inv_amount)
                continue
            counterpart = move.line_ids.filtered(
                lambda l: l.account_id.account_type in ("asset_receivable", "liability_payable"))
            principal = abs(sum(counterpart.mapped("amount_currency")))
            if principal:
                charged += abs(sum(igtf_lines.mapped("amount_currency"))) * abs(inv_amount) / principal
        cap = pct * max(abs(self.amount_total) - without_igtf, 0.0)
        return cap, charged

    def _igtf_base_is_computable(self):
        """¿Se calcula la base de IGTF de esta factura?

        Sí con saldo abierto, o con la factura publicada y conciliada que ya no
        debe nada. `payment_state` NO sirve de compuerta: es otro campo
        almacenado y Odoo lo recalcula antes o después de `bi_igtf` según el
        orden de recálculo, que cambia entre procesos (semilla de hash de
        Python). Con el saldo en 0 y `payment_state` aún en 'not_paid' la base y
        el tope quedaban en 0, y como `bi_igtf` no depende de `payment_state` no
        se volvían a calcular. Se decide con datos que ya están escritos; una
        factura revertida (`payment_state == 'reversed'`) sigue sin base.
        """
        self.ensure_one()
        if abs(self.amount_residual) > 0:
            return True
        if self.state != 'posted' or self.payment_state == 'reversed':
            return False
        lines = self.line_ids.filtered(lambda line: line.account_id.reconcile)
        return bool(lines.matched_debit_ids or lines.matched_credit_ids)

    @api.depends('amount_residual', 'payment_state')
    def compute_bi_igtf(self):
        """Base imponible de IGTF; busca los parciales de cada pago contra TODAS las cuotas de la factura."""
        for rec in self:
            rec.igtf_top_aply = 0.0
            rec.alter_bi_igtf = 0.0
            rec.foreign_bi_igtf = 0.0
            rec.bi_igtf = 0.0

            if rec._igtf_base_is_computable():
                rec.igtf_top_aply = abs(rec.amount_total_signed) * (rec.company_id.igtf_percentage / 100)
                receivable_payable_lines = rec.line_ids.filtered(lambda line: line.account_id.reconcile)

                # `.sudo()` -- reemplaza a `reconciled_lines_ids` (núcleo,
                # `_compute_reconciled_lines_ids`), que filtra sus
                # contrapartes con `_filtered_access('read')` antes de
                # devolverlas. `matched_debit_ids`/`matched_credit_ids`
                # (el reemplazo, hecho para evitar el `Field.write()` del
                # M2M de `reconciled_lines_ids` y su `RecursionError`) NO
                # aplica ese mismo filtro -- sin `sudo()` acá, este
                # compute ALMACENADO (`store=True`) revienta con
                # `AccessError` en cuanto el usuario no tiene permiso de
                # lectura sobre la contraparte (ej. pago en OTRA
                # compañía), donde antes la línea simplemente se omitía
                # en silencio.
                final_payment_moves = (
                    receivable_payable_lines.matched_debit_ids.debit_move_id
                    | receivable_payable_lines.matched_credit_ids.credit_move_id
                ).sudo().mapped('move_id')

                account = [rec.company_id.customer_account_igtf_id.id,rec.company_id.supplier_account_igtf_id.id ]
                
                total_bi_igtf = 0.0
                igtf_top = 0.0
                alter_bi_igtf = 0.0
                foreign_bi_igtf = 0.0
                bank_amount = 0.0
                target_account = False
                partial_amount = 0.0

                partner_context = rec.partner_id.with_company(rec.company_id)
                for payment_move in final_payment_moves:
                    if rec.move_type in ['out_invoice', 'out_refund']:
                        target_account = partner_context.property_account_receivable_id
                    else:
                        target_account = partner_context.property_account_payable_id

                    igtf_line = payment_move.line_ids.filtered(lambda line: line.account_id.id in account)
                    partner_line = payment_move.line_ids.filtered(lambda l: l.account_id.id == target_account.id)
                    bank_line = payment_move.line_ids.filtered(lambda line: line.account_id.id not in partner_line.mapped('account_id').ids and line.account_id.id not in igtf_line.mapped('account_id').ids)
                    
                    igtf_amount = 0.0
                    amount_base_payment = 0.0
                    foreign_base_exact = None
                    if bank_line and partner_line:

                        factura_lines = rec.line_ids.filtered(lambda l: l.account_id.id == target_account.id)

                        # factura_line can hold more than one line (an invoice with
                        # several due dates leaves several entries on the receivable/
                        # payable account), so .id blows up with "Expected singleton".
                        # With .ids and 'in' the single-line case behaves the same.
                        partial = self.env['account.partial.reconcile'].search([
                            '|',
                            '&', ('debit_move_id', 'in', factura_lines.ids), ('credit_move_id', 'in', partner_line.ids),
                            '&', ('debit_move_id', 'in', partner_line.ids), ('credit_move_id', 'in', factura_lines.ids),
                        ])
                        bank_amount = abs(bank_line[0].amount_currency)
                        bank_amount_balance = abs(bank_line[0].balance)
                        if partial:
                            partial_amount = abs(sum(partial.mapped('amount')))
                        
                        if igtf_line and partial:
                        
                            igtf_amount = abs(igtf_line[0].balance)
                            igtf_amount_currency = abs(igtf_line[0].amount_currency)
                            partial_amount = abs(sum(partial.mapped('amount')))
                        
                        if not igtf_line and bank_line and partial:
                            igtf_top += partial_amount
                            
                        
                        if igtf_line and bank_line and partial:
                            # Payment/cross with the IGTF computed on the PRINCIPAL (current
                            # rule): its IGTF is the % of the amount that settles the debt. It is
                            # detected by the amount (within a cent of the payment currency) and not
                            # by rounding heuristics. It is attributed to this invoice in
                            # proportion to what was applied: a half-applied payment, or one applied to several
                            # invoices, does not charge this one the payment's full IGTF.
                            pct_igtf = rec.company_id.igtf_percentage / 100
                            # amounts in the payment currency: what was applied to this invoice, what
                            # the payment has in receivables and what the customer actually
                            # handed over without IGTF (bank - IGTF)
                            applied_cur = sum(
                                abs(p.debit_amount_currency if p.debit_move_id in partner_line else p.credit_amount_currency)
                                for p in partial
                            )
                            cxc_cur = abs(sum(partner_line.mapped('amount_currency')))
                            share = min(applied_cur / cxc_cur, 1.0) if cxc_cur else 1.0
                            paid_principal_cur = max(bank_amount - igtf_amount_currency, 0.0)
                            base_cur = min(paid_principal_cur * share, applied_cur)
                            on_principal = bool(
                                base_cur and applied_cur
                                and float_compare(abs(igtf_amount_currency * share - base_cur * pct_igtf), bank_line[0].currency_id.rounding,
                                precision_rounding=bank_line[0].currency_id.rounding) <= 0
                            )
                            if on_principal:
                                # with write-off the applied amount includes the written-off
                                # difference: the base is what the customer paid with IGTF
                                ratio = base_cur / applied_cur
                                amount_base_payment = partial_amount * ratio
                                igtf_amount = igtf_amount * share
                                foreign_base_exact = sum(
                                    abs(p.debit_amount_currency if p.debit_move_id in factura_lines else p.credit_amount_currency)
                                    for p in partial
                                ) * ratio

                            elif payment_move.origin_payment_id and payment_move.origin_payment_id.reconciled_invoices_count > 1:

                                amount_base_payment = partial_amount

                            elif 'pos_payment_ids' in bank_line[0].move_id._fields and getattr(bank_line[0].move_id, 'pos_payment_ids', False):
                                amount_base_payment = rec.company_id.currency_id.round(igtf_amount / (rec.company_id.igtf_percentage / 100))
                            

                            elif  rec.company_id.currency_id.round(partial_amount * (rec.company_id.igtf_percentage / 100)) == igtf_amount:
                                    
                                amount_base_payment = partial_amount
                                igtf_amount = amount_base_payment * (rec.company_id.igtf_percentage / 100)
                               
                            else:
                                if rec.company_id.currency_id.round(bank_amount * (rec.company_id.igtf_percentage / 100)) == igtf_amount_currency:
                                    
                                    amount_base_payment = bank_amount_balance
                                    igtf_amount = igtf_amount 
                                else:
                                    amount_base_payment = partial_amount
                                    igtf_amount = igtf_amount 

                        if igtf_line and partial:
                            alter_bi_igtf += igtf_amount

                    conversion_date = False

                    if rec.invoice_date != False and payment_move.date <= rec.invoice_date:
                        conversion_date = rec.invoice_date
                    else:
                        conversion_date = payment_move.date

                    total_bi_igtf += amount_base_payment

                    if total_bi_igtf > abs(rec.amount_total_signed):
                        total_bi_igtf = abs(rec.amount_total_signed)

                    if foreign_base_exact is not None:
                        # base in the invoice currency taken from what was applied, not from
                        # reconverting the Bs. at another day's rate (gave 996,22 of 1.000)
                        foreign_bi_igtf += foreign_base_exact
                    else:
                        foreign_bi_igtf += rec.company_id.currency_id._convert(
                            amount_base_payment,
                            rec.currency_id,
                            rec.company_id,
                            conversion_date,
                        )

                    if foreign_bi_igtf > abs(rec.amount_total):
                        foreign_bi_igtf = abs(rec.amount_total)


                apply = rec.igtf_top_aply - (igtf_top * (rec.company_id.igtf_percentage / 100))
                rec.igtf_top_aply = apply
                rec.alter_bi_igtf = alter_bi_igtf
                rec.foreign_bi_igtf = foreign_bi_igtf
                rec.bi_igtf = total_bi_igtf

    def remove_igtf_from_account_move(self, partial_id):
        """DISEÑO INTENCIONAL, no un bug: al desconciliar un pago con IGTF, esta
        función borra la línea de IGTF, absorbe su monto en la línea de
        CxC/CxP y reclasifica esa línea a la cuenta de anticipo
        (`is_advance_payment=True`). No se puede "conservar" la línea de IGTF
        tal cual porque todavía no se sabe contra qué factura ni a qué tasa
        se va a reaplicar el anticipo -- el IGTF se recalcula desde cero
        cuando eso ocurre (ver `l10n-ve-igtf-advance-reapply-rate-and-split`
        openspec), ahora con la tasa real del cruce en vez de la tasa de
        fecha de factura. Preservar la línea aquí rompería esa regeneración
        y reintroduciría el IGTF con tasa vieja.

        Sin línea de IGTF (asientos en VEF, diarios sin IGTF, modo `debit_note`) no hace nada y
        devuelve False: `button_draft` desconcilia TODO el asiento, no solo el parcial pedido.
        """

        partial_reconcile = self.env['account.partial.reconcile'].with_company(self.company_id).sudo().browse(partial_id).exists()
        
        related_moves = partial_reconcile.debit_move_id.move_id | partial_reconcile.credit_move_id.move_id
        
        igtf_account_ids = [
            self.company_id.customer_account_igtf_id.id,
            self.company_id.supplier_account_igtf_id.id
        ]

        not_search = [
            'out_invoice',
            'out_refund',
            'in_invoice',
            'in_refund',
            'out_receipt',
            'in_receipt',
        ]
        
        liquidity_account_types = ['asset_cash','bank','asset_current','liability_current']
        payment_move = related_moves.filtered(
            lambda move: move.line_ids.filtered(
                lambda line: line.account_id.account_type in liquidity_account_types and line.move_id.move_type not in not_search
            )
        )[:1]

        
        if not payment_move:
            return False
        vef = self.env.ref("base.VEF", raise_if_not_found=False) or self.env["res.currency"]
        if payment_move.currency_id == vef and not payment_move.origin_payment_advanced_payment_id and not payment_move._is_advance_cross():
            return 

        igtf_line = payment_move.line_ids.filtered(lambda line: line.account_id.id in igtf_account_ids)
        if not igtf_line and not payment_move.origin_payment_advanced_payment_id and not payment_move._is_advance_cross():
            return False

        try:
            payment_move.with_context(move_action_cancel_advance_payment=True).button_draft()

        except Exception:
            _logger.warning("Could not reset move %s to draft to remove its IGTF", payment_move.display_name, exc_info=True)
            return False
        
        
        igtf_line = payment_move.line_ids.filtered(lambda line: line.account_id.id in igtf_account_ids)
        receivable_payable_line = payment_move.line_ids.filtered(
            lambda line: line.account_id.id in [payment_move.partner_id.property_account_payable_id.id,payment_move.partner_id.property_account_receivable_id.id ]
        )[:1]
        if igtf_line and receivable_payable_line:
            
            igtf_line_balance = igtf_line.balance

            current_debit = receivable_payable_line.debit
            current_credit = receivable_payable_line.credit
            new_lines_commands = []
            
            for line in payment_move.line_ids:

                if line.id == igtf_line.id:
                    new_lines_commands.append((2, line.id, False))
                    
                elif line.id == receivable_payable_line.id:
                    
                    current_debit = line.debit
                    current_credit = line.credit
                    current_balance = line.balance
                    current_f_balance = line.foreign_balance
                    current_amount_currency = line.amount_currency
                    current_f_debit = line.foreign_debit
                    current_f_credit = line.foreign_credit
                    
                    if igtf_line_balance > 0: # IGTF DÉBIT
                        new_debit = current_debit + igtf_line_balance
                        new_credit = 0.0
                        new_balance = current_balance + igtf_line.balance
                        new_f_balance = current_f_balance + igtf_line.foreign_balance
                        new_amount_currency = current_amount_currency + igtf_line.amount_currency
                        new_f_debit = current_f_debit + igtf_line.foreign_debit
                        new_f_credit = current_f_credit + igtf_line.foreign_credit
                      
                    else: # IGTF CRÉDIT
                        new_credit = current_credit + abs(igtf_line_balance)
                        new_debit = 0.0
                        new_balance = current_balance + igtf_line.balance
                        new_f_balance = current_f_balance + igtf_line.foreign_balance
                        new_amount_currency = current_amount_currency + igtf_line.amount_currency
                        new_f_debit = current_f_debit + igtf_line.foreign_debit
                        new_f_credit = current_f_credit + igtf_line.foreign_credit
                    
                    advance_account = payment_move.partner_id._get_advance_account(
                        current_credit > 0, payment_move.company_id
                    ).id
                    
                    line_vals = {
                        'debit': new_debit,
                        'credit': new_credit,
                        'balance': new_balance,
                        'amount_currency': new_amount_currency,
                        'foreign_balance':new_f_balance,
                        'foreign_debit':new_f_debit,
                        'foreign_credit':new_f_credit,
                        'account_id': advance_account if not payment_move.origin_payment_id.destination_account_id.is_advance_account else payment_move.origin_payment_id.destination_account_id.id,
                        'name': line.name,
                    }

                    new_lines_commands.append((1, line.id, line_vals))
                else:
                    new_lines_commands.append((1, line.id, {}))

            payment_move.write({
                'line_ids': new_lines_commands
            })

            if 'is_advance_payment' in payment_move.origin_payment_id._fields:

                if payment_move.origin_payment_id and not payment_move.origin_payment_id.is_advance_payment:

                    payment_move.origin_payment_id.write({
                        'is_advance_payment':True,
                        'igtf_amount': 0.0
                    })
            

            
        try:

            if payment_move._is_advance_cross():
                # Un cruce sin pago origen (pago borrado o dato histórico) también se cancela: ya no
                # tiene función y `_post` no lo deja volver a publicarse.
                if payment_move.origin_payment_advanced_payment_id:
                    payment_move.origin_payment_advanced_payment_id.write({'advanced_move_ids': [(3, payment_move.id)]})
                payment_move.with_context(move_action_cancel_advance_payment=True).button_cancel()
            else:
                payment_move.action_post()
        except Exception:
            _logger.warning("Could not settle move %s after removing its IGTF", payment_move.display_name, exc_info=True)
            return False
            
        return True
    

    def _is_advance_cross(self):
        """Asiento de cruce de anticipo: lo marca `is_advance_move` al crearse y no se borra al cancelarlo (a
        diferencia de `origin_payment_advanced_payment_id`). La reversión de un cruce no es un cruce."""
        self.ensure_one()
        return bool(self.is_advance_move and not self.reversed_entry_id)

    def _check_advance_cross_lifecycle(self):
        """Un cruce de anticipo solo cambia de estado por los caminos que lo gestionan (desconciliar desde la
        factura, o pasar a borrador/cancelar el pago origen), que lo declaran con el contexto
        `move_action_cancel_advance_payment`. Sus botones propios no deben deshacerlo por separado."""
        if self.env.context.get('move_action_cancel_advance_payment'):
            return
        crosses = self.filtered(lambda m: m._is_advance_cross())
        if crosses:
            raise UserError(_(
                "The advance payment cross entry %s cannot be reset to draft or cancelled by itself. "
                "Unreconcile it from the invoice, or reset to draft or cancel its origin payment.",
                ', '.join(crosses.mapped('display_name')),
            ))

    def _post(self, soft=True):
        orphans = self.filtered(lambda m: m._is_advance_cross() and not m.origin_payment_advanced_payment_id)
        if orphans:
            raise UserError(_(
                "The advance payment cross entry %s has no origin payment, so it cannot be posted.",
                ', '.join(orphans.mapped('display_name')),
            ))
        return super()._post(soft=soft)

    def button_cancel(self):
        self._check_advance_cross_lifecycle()
        return super().button_cancel()

    def button_draft(self):
        self._check_advance_cross_lifecycle()
        self._check_draftable()
        self.line_ids.analytic_line_ids.with_context(skip_analytic_sync=True).unlink()
        self.mapped('line_ids').remove_move_reconcile()
        return super().button_draft()
