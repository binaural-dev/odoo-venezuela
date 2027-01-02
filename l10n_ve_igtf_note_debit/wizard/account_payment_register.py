from odoo import api, fields, models, _
from odoo.exceptions import UserError
from odoo.tools.misc import clean_context


class AccountPaymentRegisterIgtfNoteDebit(models.TransientModel):
    _inherit = "account.payment.register"

   
    igtf_note_debit_include_in_payment = fields.Boolean(
        string="Include IGTF in Amount",
        default=lambda self: self.env.company.igtf_note_debit_include_in_payment_default,
    )

    igtf_note_debit_mode = fields.Selection(related="company_id.igtf_note_debit_mode")

    # Bandera interna (no expuesta en la vista): marca que el próximo write
    # de `amount` viene de nuestro propio recompute al destildar el
    # checkbox, no de una edición manual del usuario. Un campo real del
    # wizard (a diferencia de `self.env.context`) sí sobrevive el ciclo de
    # onchange de Odoo (que puede re-evaluar `_onchange_amount` en una
    # iteración posterior tras nuestro propio write) -- ver
    # `_onchange_igtf_note_debit_include_in_payment` y `_onchange_amount`.
    igtf_note_debit_internal_amount_write = fields.Boolean(default=False, copy=False)

    total_amount_with_igtf_note_debit = fields.Monetary(
        string="Total to Pay (payment + IGTF Debit Note)",
        compute="_compute_total_amount_with_igtf_note_debit",
        currency_field="currency_id",
    )

    # NOTA: `@api.depends` se resuelve a partir del método FINAL de la MRO
    # (Odoo no acumula los decoradores de las clases padre) -- hay que
    # copiar aquí la lista COMPLETA de dependencias que usa
    # `l10n_ve_igtf/wizard/account_payment_register.py::_compute_amount`,
    # sin quitar ninguna, y solo añadir el campo nuevo.
    @api.depends(
        'can_edit_wizard', 'source_amount', 'source_amount_currency', 'source_currency_id',
        'company_id', 'currency_id', 'payment_date', 'installments_mode', 'is_igtf',
        'custom_user_amount', 'payment_difference_handling',
        'igtf_note_debit_include_in_payment',
    )
    def _compute_amount(self):
        super()._compute_amount()
        for wizard in self:
            # Si el usuario ya escribió a mano el monto a pagar
            # (`custom_user_amount`), con 'Incluir IGTF en el pago'
            # desmarcado ese monto YA es el importe puro de la factura (sin
            # IGTF) -- no hay que restarle nada. `amount_without_difference`
            # en ese caso viene mal calculada desde `l10n_ve_igtf` (asume
            # que el monto tecleado incluye el IGTF embebido, semántica del
            # flujo 'inline').
            #
            # Este método es un COMPUTE (no un onchange): se re-dispara con
            # CUALQUIER cambio en sus `@api.depends`, así que la corrección
            # de abajo tiene que aplicarse EN CADA recompute, no una sola
            # vez -- por eso vive acá y no en un onchange separado (un
            # onchange del checkbox por sí solo NO sobrevive al siguiente
            # recompute de este método, que volvería a poner `amount` en
            # el valor "natural" con IGTF incluido).
            if not (
                wizard.igtf_note_debit_mode == "debit_note"
                and wizard.is_igtf
                and not wizard.igtf_note_debit_include_in_payment
                and not wizard.custom_user_amount
            ):
                continue
            # Marcar el flag ANTES de escribir `amount`: distingue esta
            # reescritura interna (recompute automático) de una edición
            # manual real del usuario -- ver `_onchange_amount` abajo, que
            # reacciona a este mismo write dentro del mismo ciclo de
            # onchange de Odoo (confirmado: `web/models/models.py`, el
            # bucle `while todo` de `onchange()` reprocesa 'amount' como
            # campo recién cambiado, en la MISMA llamada, no en una
            # petición aparte).
            wizard.igtf_note_debit_internal_amount_write = True
            wizard.amount = wizard.amount_without_difference
            wizard.last_computed_amount = wizard.amount

    def _igtf_total_to_pay(self, principal, igtf):
        """With the IGTF charged separately (ND), the payment covers only the principal."""
        self.ensure_one()
        if self.igtf_note_debit_mode == "debit_note" and not self.igtf_note_debit_include_in_payment:
            return principal
        return super()._igtf_total_to_pay(principal, igtf)

    def _igtf_split_total(self, amount):
        """With the ND and 'Include IGTF in the payment' unchecked, the wizard amount
        is already the pure PRINCIPAL of the invoice (the IGTF goes separately, in the ND): there is
        nothing to separate, the IGTF is principal x %."""
        self.ensure_one()
        if self.igtf_note_debit_mode == "debit_note" and not self.igtf_note_debit_include_in_payment:
            return amount, self._igtf_for_principal(amount)
        return super()._igtf_split_total(amount)

    # Ver nota en `_compute_amount` sobre por qué hace falta esta bandera:
    # el write de `amount` de arriba retrigger este `_onchange_amount`
    # (heredado, reacciona a 'amount') dentro del mismo ciclo de onchange.
    # Sin la bandera, `l10n_ve_igtf::_onchange_amount` compararía el monto
    # ya recalculado (SIN IGTF) contra el total CON IGTF, concluiría
    # erróneamente que hubo una edición manual, y pisaría
    # `custom_user_amount`/`amount_without_difference`. Se bypasea SOLO
    # cuando la bandera indica que el write vino de nuestro propio
    # recompute -- cualquier otro cambio de `amount` (ej. un pago parcial
    # tecleado a mano sobre una sola factura) sigue yendo a `super()` sin
    # alterar, preservando la detección normal de edición manual.
    # NOTA: el trigger es SOLO 'amount'/'payment_date' (igual que la base) --
    # 'igtf_note_debit_include_in_payment' NO debe estar acá. Si lo estuviera,
    # Odoo invoca este método una SEGUNDA vez en el mismo ciclo de onchange
    # (una vez por 'amount' cambiado -- bypass correcto vía el flag -- y otra
    # vez por el checkbox cambiado, YA con el flag reseteado por la primera
    # invocación, cayendo en `super()` y corrompiendo `custom_user_amount`
    # de nuevo). Confirmado empíricamente: con el trigger duplicado, el
    # segundo llamado siempre llega con flag=False aunque `amount` no haya
    # cambiado desde la primera invocación.
    @api.onchange("amount", "payment_date")
    def _onchange_amount(self):
        # `_onchange_amount` está registrado también bajo el trigger
        # 'payment_date' -- cuando el usuario cambia `payment_date` (con el
        # checkbox ya desmarcado y `amount` ya en su valor "sin IGTF"),
        # Odoo invoca ESTE método directamente, ANTES de que el recompute
        # perezoso de `amount` (disparado por `_compute_amount`, que
        # también depende de `payment_date`) haya corrido -- confirmado
        # contra `web/models/models.py::_apply_onchange_methods`. Si se lee
        # la bandera en ese punto, todavía tiene su valor previo (False),
        # el bypass no aplica, se llama a `super()` con el monto viejo, y
        # RECIÉN DESPUÉS el recompute de `amount` pone la bandera en True
        # -- demasiado tarde, ya se corrompió `custom_user_amount`. Forzar
        # aquí la lectura de `amount` obliga a que `_compute_amount` (y su
        # escritura de la bandera) corra ANTES de decidir el bypass.
        for wizard in self:
            # Fuerza el recompute perezoso de `amount` antes de leer la
            # bandera (ver nota arriba); la asignación a `_` evita el
            # falso positivo de pylint "pointless-statement" que dispara
            # una lectura de atributo sin usar su valor.
            _ = wizard.amount
        # The flag can outlive the onchange that raised it (the wizard is saved with
        # it), so the write is ours only while the amount is still the recomputed one.
        bypass_recs = self.filtered(
            lambda w: w.igtf_note_debit_internal_amount_write
            and w.currency_id.is_zero(w.amount - w.amount_without_difference)
        )
        other_recs = self - bypass_recs
        other_recs.filtered("igtf_note_debit_internal_amount_write").igtf_note_debit_internal_amount_write = False
        if other_recs:
            super(AccountPaymentRegisterIgtfNoteDebit, other_recs)._onchange_amount()
        for wizard in bypass_recs:
            wizard.igtf_note_debit_internal_amount_write = False
            wizard.last_computed_amount = wizard.amount

    @api.depends("amount", "igtf_to_show", "igtf_note_debit_include_in_payment", "is_igtf", "igtf_note_debit_mode")
    def _compute_total_amount_with_igtf_note_debit(self):
        for wizard in self:
            if (
                wizard.igtf_note_debit_mode == "debit_note"
                and wizard.is_igtf
                and not wizard.igtf_note_debit_include_in_payment
            ):
                wizard.total_amount_with_igtf_note_debit = wizard.amount + wizard.igtf_to_show
            else:
                wizard.total_amount_with_igtf_note_debit = wizard.amount

    # Ver nota equivalente en `_compute_amount` sobre por qué hace falta
    # copiar la lista COMPLETA de dependencias del override base.
    @api.depends(
        'can_edit_wizard', 'amount', 'installments_mode', 'is_igtf', 'amount_without_difference',
        'igtf_note_debit_include_in_payment',
    )
    def _compute_payment_difference(self):

        super()._compute_payment_difference()
        for wizard in self:
            if not (
                wizard.igtf_note_debit_mode == "debit_note"
                and wizard.is_igtf
                and not wizard.igtf_note_debit_include_in_payment
                and wizard.payment_date
            ):
                continue
            total_amount_values = wizard._get_total_amounts_to_pay(wizard._get_batches())
            efective_amount = abs(wizard.amount)
            if wizard.installments_mode == "full":
                wizard.payment_difference = total_amount_values["full_amount_for_difference"] - efective_amount
            else:
                wizard.payment_difference = total_amount_values["amount_for_difference"] - efective_amount

    def _check_igtf_note_debit_group_payment(self):
        # `self.is_igtf` ya encapsula diario IGTF + partner aplicable +
        # moneda + `debit_origin_id` (`l10n_ve_igtf::_compute_check_igtf`) --
        # sin este chequeo, CUALQUIER pago agrupado multi-factura quedaba
        # bloqueado en compañías con el modo activado, aunque las facturas
        # no aplicaran IGTF (ej. pago en VEF, partner exento), contradiciendo
        # el propio mensaje de error de abajo y lo documentado en el README/spec.
        if (
            self.company_id.igtf_note_debit_mode != "debit_note"
            or not self.group_payment
            or not self.is_igtf
        ):
            return
        invoices = self.get_moves()
        if isinstance(invoices, set):
            invoices = sum(invoices, self.env["account.move"])
        if len(invoices) > 1:
            raise UserError(_(
                "'Group Payments' cannot be used when the 'IGTF Perception "
                "Mode' is 'Automatic Fiscal Debit Note': each invoice paid "
                "through an IGTF journal must generate its own Debit Note. "
                "Uncheck 'Group Payments' and register the payment for each "
                "invoice separately."
            ))

    def _igtf_redo_payment_with_cross(self, payment, invoice, payment_lines):
        """Undoes the native reconciliation of the payment with the invoice and applies it through the IGTF cross
        (`js_assign_outstanding_line`): the principal closes the debt and the IGTF goes out with its ND in Bs."""
        if not (payment_lines.matched_debit_ids | payment_lines.matched_credit_ids):
            return False
        if len(invoice.line_ids.filtered(
                lambda l: l.account_type in ("asset_receivable", "liability_payable"))) != 1:
            return False  # the IGTF cross does not yet support invoices with several installments
        payment_lines.remove_move_reconcile()
        line = payment_lines.filtered(lambda l: not l.reconciled)[:1]
        if not line:
            return False
        invoice.with_context(clean_context(self.env.context)).js_assign_outstanding_line(line.id)
        return True

    def _l10n_ve_defers_payment_surplus(self):
        # The IGTF included in the payment stays open on its entry until the debit
        # note takes it: only what is left after that is an advance.
        if self.company_id.igtf_note_debit_mode == "debit_note" and self.igtf_note_debit_include_in_payment:
            return True
        return super()._l10n_ve_defers_payment_surplus()

    def _l10n_ve_move_deferred_surplus(self, payments):
        if not self._l10n_ve_defers_payment_surplus() or self.payment_difference_handling == "reconcile":
            return
        for payment in payments.filtered(lambda p: p.igtf_amount > 0.0):
            lines = self._get_payment_surplus_lines(payment)
            surplus = abs(sum(lines.mapped("amount_residual_currency")))
            if not payment.currency_id.is_zero(surplus):
                self._l10n_ve_move_surplus_to_advance(payment, surplus, self.source_currency_id)

    def _create_payments(self):
        self._check_igtf_note_debit_group_payment()

        payments = super()._create_payments()

        if self.company_id.igtf_note_debit_mode != "debit_note":
            return payments

     
        invoices = self.get_moves()

        if isinstance(invoices, set):
            invoices = sum(invoices, self.env["account.move"])
        if not invoices:
            return payments

        for payment in payments:
            if not payment.igtf_amount or payment.igtf_amount <= 0.0:
                continue

            # Cada `payment` puede corresponder a una factura distinta
            # (pago sin agrupar de varias facturas a la vez) -- se usa la
            # factura realmente conciliada por ESTE pago cuando hay más de
            # una factura en el batch; con una sola, se conserva el mismo
            # comportamiento de siempre (evita depender de que
            # `reconciled_invoice_ids` ya esté actualizado en este punto).
            invoice = invoices[:1]
            if len(invoices) > 1:
                invoice = payment.reconciled_invoice_ids[:1] or invoice
            if not invoice:
                continue

            company_currency = payment.company_id.currency_id
            reconcilable_lines = payment.move_id.line_ids.filtered(
                lambda l: l.account_type in ("asset_receivable", "liability_payable")
            )
            
            payment_total_base = payment.move_id.amount_total_signed
            payment_residual_base = reconcilable_lines.amount_residual

            # The typed amount includes the IGTF (principal + IGTF): the invoice only receives the
            # principal and the IGTF goes to the ND. If the native reconciliation ate the whole payment on
            # the invoice (the total does not exceed the debt) nothing is left to charge the ND: the
            # payment is reapplied through the IGTF cross, which separates the IGTF from the principal.
            if (
                self.igtf_note_debit_include_in_payment
                and company_currency.is_zero(payment_residual_base)
                and self._igtf_redo_payment_with_cross(payment, invoice, reconcilable_lines)
            ):
                continue

            # The IGTF is always indexed: same date it was computed at.
            conversion_date = payment.date
            igtf_amount_company_curr = payment.currency_id._convert(
                payment.igtf_amount, company_currency, payment.company_id, conversion_date,
            )
         
            if abs(payment_residual_base) > 0:
                supposed_invoice_amount = payment.currency_id.round(
                    abs(payment_total_base) - abs(igtf_amount_company_curr)
                )
                # Solo se sustituye el IGTF calculado por el residual del
                # pago cuando el pago cubre EXACTAMENTE el total de la
                # factura (comparación con tolerancia real de la moneda,
                # no una constante mágica). Con `<= 0.1` sin `abs()` en la
                # resta, un pago PARCIAL (donde `supposed_invoice_amount <
                # invoice.amount_total_signed`) también entraba aquí y se
                # sustituía el IGTF por el residual completo del pago --
                # monto incorrecto en la ND para el escenario más común.
                if invoice.currency_id.compare_amounts(
                    abs(supposed_invoice_amount), abs(invoice.amount_total_signed)
                ) == 0:
                    igtf_amount_company_curr = abs(payment_residual_base)

            debit_note = invoice.prepare_igtf_payment_debit_note(
                igtf_amount_company_curr, invoice, payment,
            )

            outstanding_line = reconcilable_lines.filtered(
                lambda l: not l.reconciled and abs(l.amount_residual) > 0.01
            )[:1]
            invoice.settle_igtf_debit_note(
                debit_note, payment,
                include_in_payment=self.igtf_note_debit_include_in_payment,
                outstanding_line=outstanding_line,
            )

        self._l10n_ve_move_deferred_surplus(payments)
        return payments
