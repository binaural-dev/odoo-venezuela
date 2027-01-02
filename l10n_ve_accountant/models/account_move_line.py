import math
from contextlib import contextmanager
from odoo import api, fields, models, Command, _
from odoo.tools import float_compare, float_round, float_is_zero
from odoo.exceptions import UserError, ValidationError
import logging

_logger = logging.getLogger(__name__)


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    not_foreign_recalculate = fields.Boolean()
    foreign_currency_id = fields.Many2one(
        related="move_id.foreign_currency_id", store=True
    )
    foreign_rate = fields.Float(related="move_id.foreign_rate", store=True)
    foreign_inverse_rate = fields.Float(
        related="move_id.foreign_inverse_rate", store=True, index=True
    )

    foreign_price = fields.Float(
        help="Foreign Price of the line",
        compute="_compute_foreign_price",
        min_display_digits="Foreign Product Price",
        store=True,
        readonly=False,
    )
    foreign_subtotal = fields.Monetary(
        help="Foreign Subtotal of the line",
        compute="_compute_foreign_subtotal",
        currency_field="foreign_currency_id",
        store=True,
    )
    foreign_price_total = fields.Monetary(
        help="Foreign Total of the line",
        compute="_compute_foreign_subtotal",
        currency_field="foreign_currency_id",
        store=True,
    )
    amount_currency = fields.Monetary(precompute=False)

    # Report fields
    foreign_debit = fields.Monetary(
        currency_field="foreign_currency_id",
        compute="_compute_foreign_debit_credit",
        store=True,
    )
    foreign_credit = fields.Monetary(
        currency_field="foreign_currency_id",
        compute="_compute_foreign_debit_credit",
        store=True,
    )
    foreign_balance = fields.Monetary(
        currency_field="foreign_currency_id",
        compute="_compute_foreign_balance",
        inverse="_inverse_foreign_balance",
        store=True,
    )

    international_purchase_exent_product = fields.Boolean(string="International Purchase Exent Product")
    is_purchase_international = fields.Boolean(related="move_id.journal_id.is_purchase_international")

    technical_price_unit = fields.Float(
        copy=False,
        help="Technical field for price computation: last unit price computed "
        "from the product or the pricelist.",
    )

    def _get_foreign_fixed_tax_rate(self):
        """Rate to express the fixed taxes of this line in the alternate currency."""
        self.ensure_one()
        move = self.move_id
        currency = self.currency_id or move.currency_id
        if move.is_invoice(include_receipts=True):
            rate = move._get_product_base_line_currency_rate(self)
        else:
            rate = abs(self.amount_currency / self.balance) if self.balance else 0.0
        return self.env["account.tax"]._l10n_ve_get_foreign_fixed_tax_rate(
            self.company_id, currency, rate, self._get_foreign_rate_date()
        )

    def _get_foreign_taxes(self):
        """Taxes of the line, ready to be computed in the alternate currency."""
        self.ensure_one()
        return self.tax_ids.with_context(l10n_ve_fixed_tax_rate=self._get_foreign_fixed_tax_rate())

    def _get_foreign_rate_date(self):
        """Fecha con la que se busca la tasa para convertir montos de esta linea.

        Unica fuente de fecha para todo calculo de moneda alterna de la linea:
        _compute_foreign_price y _get_non_invoice_foreign_value.

        Facturas y notas de credito/debito: invoice_date, que en esta
        localizacion es la fecha de la tasa (la fecha visible del documento es
        invoice_date_display). Asientos manuales y de pago: la fecha contable
        (date), que es la unica que tienen.

        Reversos (NC/ND y reintegro/reembolso del asiento de un pago): se valoran
        a la fecha de tasa del asiento ORIGINAL revertido, para que el reverso
        devuelva EXACTAMENTE el monto en moneda alterna que quedo registrado,
        aunque la tasa haya cambiado entre la fecha del original y la del
        reverso. Sin esto, el reverso del asiento de un pago (move_type 'entry')
        recalculaba el USD a la tasa del dia del reverso y descuadraba la moneda
        alterna (ticket #15114). El caso NC/ND ya quedaba correcto porque su
        invoice_date se hereda del original; aqui se unifica el criterio para
        que el reverso del pago tambien lo herede.
        """
        self.ensure_one()
        return self._foreign_rate_date_for_move(self.move_id)

    def _foreign_rate_date_for_move(self, move):
        """Fecha de tasa de un asiento, siguiendo la cadena de reversos.

        Un reverso apunta con reversed_entry_id a su asiento original (siempre
        hacia atras en el tiempo, sin ciclos), asi que hereda la fecha del
        original recursivamente.
        """
        if move.reversed_entry_id:
            return self._foreign_rate_date_for_move(move.reversed_entry_id)
        if move.is_invoice(include_receipts=True):
            return move.invoice_date or move.date or fields.Date.context_today(self)
        return move.date or fields.Date.context_today(self)

    foreign_debit_adjustment = fields.Monetary(
        currency_field="foreign_currency_id",
        help="When setted, this field will be used to fill the foreign debit field",
    )
    foreign_credit_adjustment = fields.Monetary(
        currency_field="foreign_currency_id",
        help="When setted, this field will be used to fill the foreign credit field",
    )

    config_deductible_tax = fields.Boolean(related='company_id.config_deductible_tax')

    not_deductible_tax = fields.Boolean(default=False)

    @api.depends('international_purchase_exent_product')
    def _compute_tax_ids(self):
        super()._compute_tax_ids()

    def _get_computed_taxes(self):
        res = super()._get_computed_taxes()
        if self.international_purchase_exent_product and self.company_id.exent_aliquot_purchase_international:
            res = self.company_id.exent_aliquot_purchase_international
        return res
    

    @api.depends("product_id", "move_id.name")
    def _compute_name(self):
        lines_without_name = self.filtered(lambda l: not l.name)
        res = super(AccountMoveLine, lines_without_name)._compute_name()
        for line in self.filtered(
            lambda l: l.move_type in ("out_invoice", "out_receipt")
            and l.account_id.account_type == "asset_receivable"
        ):
            line.name = line.move_id.name
        return res

    def _has_manual_price(self):
        """The unit price is not the last one computed from the product or the
        pricelist: it was typed by hand or came from another document (reversed
        invoice, sale order, synchronization). technical_price_unit is not
        copied, so a line created or copied with a price is flagged as manual.
        """
        self.ensure_one()
        currency = (
            self.currency_id
            or self.move_id.currency_id
            or self.company_id.currency_id
            or self.env.company.currency_id
        )
        return bool(currency.compare_amounts(self.technical_price_unit, self.price_unit))

    def _compute_price_unit(self):
        """account_invoice_pricelist adds `quantity` as a trigger, so changing
        the quantity reset the price to the pricelist one even when it was typed
        by hand or came from the reversed invoice (task 84438). Same rule as
        Odoo's sale.order.line: a manual price is only recomputed with
        force_price_recomputation ("Update prices" button).
        """
        lines = self
        if not self.env.context.get("force_price_recomputation"):
            lines = self.filtered(lambda line: not line._has_manual_price())
        res = super(AccountMoveLine, lines)._compute_price_unit()
        for line in lines:
            line.technical_price_unit = line.price_unit
        return res

    @api.depends(
        "price_unit",
        "currency_id",
        "move_id.currency_id",
        "move_id.invoice_date",
        "move_id.date",
    )
    def _compute_foreign_price(self):
        for line in self:
            # Checked before reading currency_id: on an unsaved move it is
            # computed from the journal, which the company may not have.
            if not line.company_id.foreign_currency_id:
                line.foreign_price = 0.0
                continue
            line.foreign_price = line.currency_id._l10n_ve_foreign_price(
                line.price_unit, line.company_id, line._get_foreign_rate_date()
            )

    @api.depends("foreign_price", "quantity", "discount", "tax_ids", "price_unit")
    def _compute_foreign_subtotal(self):
        for line in self:
            line._set_foreign_amounts(line._get_effective_discount_percent())

    def _set_foreign_amounts(self, discount):
        """foreign_subtotal y foreign_price_total con el descuento dado (%).
        l10n_ve_invoice lo llama con el porcentaje exacto del descuento fijo."""
        self.ensure_one()
        self.foreign_subtotal, self.foreign_price_total = self._get_foreign_taxes()._l10n_ve_foreign_amounts(
            self.foreign_price, self.quantity, discount, self.foreign_currency_id,
            product=self.product_id, partner=self.partner_id, is_refund=self.is_refund,
        )

    # ── Helpers for foreign computation ──────────────────────────────

    def _set_foreign(self, value):
        """Set foreign_debit/credit from a signed value."""
        self.foreign_debit = abs(value) if value > 0 else 0.0
        self.foreign_credit = abs(value) if value < 0 else 0.0
        # `foreign_debit/credit` depend on `foreign_balance` (and vice versa):
        # when this runs because `foreign_balance` was just written, the ORM
        # does not re-trigger it, leaving it a cent off from the debit/credit
        # fixed here. Force it to be recomputed from them.
        self.env.add_to_compute(self._fields["foreign_balance"], self)

    def _get_foreign_sibling_values(self):
        """Return (number of lines in the company currency, sum of the amount in the alternate
        currency of the lines in that currency) of the entry of this line.

        While `_compute_foreign_debit_credit` runs they are read once per entry
        (`foreign_sibling_cache` in the context) and not once per line: reading the sibling
        lines for every line is quadratic in the number of lines of the entry.
        """
        cache = self.env.context.get("foreign_sibling_cache")
        key = self.move_id.id
        if cache is not None and key in cache:
            return cache[key]
        foreign_lines = self.move_id.line_ids.filtered(
            lambda l: l.currency_id == l.company_id.foreign_currency_id
        )
        currency_lines = self.move_id.line_ids.filtered(
            lambda l: l.currency_id == l.company_id.currency_id
        )
        result = (len(currency_lines), sum(foreign_lines.mapped("amount_currency")))
        if cache is not None:
            cache[key] = result
        return result

    def _get_non_invoice_foreign_value(self):
        """Foreign value (signed) for non-invoice entries."""
        currency_lines_count, balance = self._get_foreign_sibling_values()
        if balance and currency_lines_count == 1:
            return -balance

        foreign_currency = self.company_id.foreign_currency_id
        if not foreign_currency:
            # Company without an alternate currency: `_convert` falls back to the company
            # currency, as before; there is no alternate rounding to balance.
            return self.company_id.currency_id._convert(
                self.debit - self.credit,
                foreign_currency,
                self.company_id,
                self._get_foreign_rate_date(),
            )
        exact = self.company_id.currency_id._convert(
            self.debit - self.credit,
            foreign_currency,
            self.company_id,
            self._get_foreign_rate_date(),
            round=False,
        )
        converted = self.env.context.get("foreign_rate_converted_lines")
        if converted is not None:
            # `_balance_foreign_rounding` needs the unrounded value of every line that is
            # priced at the rate, to hand out the rounding remainder of the entry.
            converted.setdefault(self.move_id.id, []).append((self, exact))
        return foreign_currency.round(exact)

    def _is_in_foreign_currency(self):
        """True si la linea esta en la moneda alterna de la compania y tiene
        monto: su valor alterno es su propio amount_currency."""
        return bool(
            self.currency_id == self.company_id.foreign_currency_id and self.amount_currency
        )

    def _get_foreign_value(self):
        """Return the foreign value (signed) for this line, or None."""
        self.ensure_one()

        # 1 — PT / Tax: use foreign_balance directly. `_sync_tax_lines`
        # (account_move.py, `_round_mode`) ahora resincroniza y escribe
        # `foreign_balance` de la linea de impuesto directamente cuando
        # cambia `move_currency_to_company_currency_rate` -- esa escritura
        # dispara `_inverse_foreign_balance`, que fija foreign_debit/credit.
        # Ya no hace falta re-derivar el valor aca con `_convert()`.
        #
        # Excepcion: el asiento de base efectivo (IMBEF) que genera el core al
        # conciliar copia el display_type 'tax' de la factura, pero sus lineas
        # nacen con foreign_balance = 0. Devolverlo dejaba el monto alterno del
        # impuesto en 0 (ticket 10703 en v17). Esas lineas se valoran por la
        # ruta de asiento no-factura (amount_currency / tasa).
        if (
            self.display_type in ("payment_term", "tax")
            and not self.move_id.tax_cash_basis_origin_move_id
        ):
            # Documento en la moneda alterna: el monto alterno es el mismo
            # amount_currency (paso 5). El foreign_balance que deja
            # _sync_tax_lines sale de recalcular el impuesto aparte y puede
            # diferir en el ultimo decimal del de Odoo (ticket 16962).
            if self._is_in_foreign_currency():
                return self.amount_currency
            return self.foreign_balance

        # 2 — Section / Subsection / Note: zero. `line_subsection` is the
        # display_type Odoo 19 added to this family; without it a
        # subsection fell through to the branches below and could be
        # handed a non-zero alternate-currency balance, unbalancing the
        # entry in the foreign currency.
        if self.display_type in ("line_section", "line_subsection", "line_note"):
            return 0.0

        # 3 — Manual debit adjustment
        if self.foreign_debit_adjustment:
            return abs(self.foreign_debit_adjustment)

        # 4 — Manual credit adjustment
        if self.foreign_credit_adjustment:
            return -abs(self.foreign_credit_adjustment)

        # 5 — Line already in alternate currency
        if self._is_in_foreign_currency():
            return self.amount_currency


        # 7 — Non-invoice entry (journal entry, payment, etc.)
        if not self.move_id.is_invoice(include_receipts=True):
            return self._get_non_invoice_foreign_value()

        # 8 — Product / COGS: from foreign_subtotal
        # NOTE: foreign_subtotal uses native sign (positive = income)
        # while _set_foreign uses accounting sign (positive = debit).
        # Negate to align both conventions.
        if self.display_type in ("product", "cogs"):
            sign = self.move_id.direction_sign * -1
            return -(self.foreign_subtotal * sign)

        return None

    def _skip_foreign_compute(self):
        """Return True if this line should skip foreign computation."""
        return (
            self.move_id.journal_id == self.company_id.currency_exchange_journal_id
            or self.not_foreign_recalculate
        )

    @api.depends(
        "debit",
        "credit",
        "foreign_subtotal",
        "foreign_balance",
        "amount_currency",
        "not_foreign_recalculate",
        "foreign_debit_adjustment",
        "foreign_credit_adjustment",
        "move_id.invoice_date",
        "move_id.date",
        # `_get_non_invoice_foreign_value` looks at the sibling lines: when the
        # others are in the alternate currency, the only line in the company
        # currency takes their amount with the opposite sign. Without these
        # dependencies, moving the counterpart to USD after the entry was created
        # (e.g. when reconciling a bank statement line in Bs) left the bank line
        # at the rate of the day and the entry unbalanced in the alternate
        # currency (ticket #16410).
        "move_id.line_ids.amount_currency",
        "move_id.line_ids.currency_id",
        # the rounding remainder of the entry is shared among its lines priced at the rate
        # (`_balance_foreign_rounding`): when one of them changes, all of them are recomputed.
        # Also when a line enters or leaves that group (manual adjustment, skip flag): removing
        # the adjustment of one line recomputed that line alone, it took its own rounding back
        # and the entry was a cent off again.
        "move_id.line_ids.debit",
        "move_id.line_ids.credit",
        "move_id.line_ids.foreign_debit_adjustment",
        "move_id.line_ids.foreign_credit_adjustment",
        "move_id.line_ids.not_foreign_recalculate",
        # which lines may absorb the remainder depends on their account
        # (`_can_absorb_foreign_rounding`).
        "move_id.line_ids.account_id",
    )
    def _compute_foreign_debit_credit(self):
        converted = {}
        for line in self.with_context(foreign_sibling_cache={}, foreign_rate_converted_lines=converted):
            if line._skip_foreign_compute():
                continue
            value = line._get_foreign_value()
            if value is not None:
                line._set_foreign(value)
        self._balance_foreign_rounding(converted)

    def _can_absorb_foreign_rounding(self):
        """Whether this line may take the rounding remainder of its entry.

        The lines that are matched against something else keep their own conversion: bank and
        cash, receivable and payable, advance accounts, the accounts of the journal (default,
        suspense, outstanding receipts/payments) and the outstanding and destination accounts of
        the payment. Their alternate amount is matched against the invoice or the bank statement,
        and a cent moved there comes back as an exchange difference entry. The remainder goes to
        the other lines (write-off, exchange difference, expense, income, taxes).

        It goes by the role of the account and not by its `reconcile` flag: the Venezuelan chart
        of accounts (`l10n_ve`) marks almost every account as reconcilable, the exchange
        difference ones included, and with the flag no line of a payment with a write-off could
        take the cent (ticket #16986).
        """
        self.ensure_one()
        account = self.account_id
        if not account or account.account_type in ("asset_cash", "asset_receivable", "liability_payable"):
            return False
        # `is_advance_account` comes from l10n_ve_igtf, which may not be installed
        if "is_advance_account" in account._fields and account.is_advance_account:
            return False
        journal = self.move_id.journal_id
        matched_accounts = (
            journal.default_account_id
            | journal.suspense_account_id
            | (journal.inbound_payment_method_line_ids | journal.outbound_payment_method_line_ids).payment_account_id
        )
        payment = self.move_id.origin_payment_id
        if payment:
            matched_accounts |= payment.outstanding_account_id | payment.destination_account_id
        return account not in matched_accounts

    @api.model
    def _balance_foreign_rounding(self, converted):
        """Make the lines priced at the rate of an entry add up to the rounding of their exact total.

        On entries that are not invoices (payments, journal entries) each line converts its
        company-currency amount to the alternate currency and rounds it on its own, so the sum of
        the rounded lines can differ from the rounded sum by a few currency units: the entry
        balances in the company currency and not in the alternate one (ticket #16410, group D).

        `converted` maps move id -> [(line, exact value)] of the lines this computation priced at
        the rate. The difference between the sum of their rounded values and the rounding of their
        exact total is handed out one currency unit at a time among the lines that may absorb it
        (`_can_absorb_foreign_rounding`: never bank, cash, receivable, payable or the accounts the
        journal or the payment match against), starting with the
        ones whose rounding lost the most (largest remainder). Without such a line the entry is
        left as it was.

        It only looks at those lines: nothing is read from the other lines of the entry (fixed
        amounts, lines already in the alternate currency, entries of the exchange journal), so it
        does not depend on their state, nothing is guessed about whether a difference against
        them is rounding or a real rate difference, and the result is the same however the lines
        are batched or recomputed. It works with the rounding of any alternate currency.
        """
        for items in converted.values():
            currency = items[0][0].company_id.foreign_currency_id
            if not currency:
                continue
            unit = currency.rounding
            rounded = [currency.round(exact) for _line, exact in items]
            steps = round((currency.round(sum(exact for _line, exact in items)) - sum(rounded)) / unit)
            if not steps:
                continue
            candidates = [i for i, (line, _exact) in enumerate(items) if line._can_absorb_foreign_rounding()]
            if not candidates:
                continue
            # remainder of each line, in units: positive = its rounding went down
            order = sorted(
                candidates,
                key=lambda i: ((items[i][1] - rounded[i]) / unit, abs(items[i][1]), items[i][0].id),
                reverse=steps > 0,
            )
            moved = dict.fromkeys(order, 0)
            for step in range(abs(steps)):
                moved[order[step % len(order)]] += 1 if steps > 0 else -1
            for index, units in moved.items():
                if units:
                    line, _exact = items[index]
                    line._set_foreign(currency.round(rounded[index] + units * unit))

    @api.depends("foreign_credit", "foreign_debit")
    def _compute_foreign_balance(self):
        for line in self:
            line.foreign_balance = line.foreign_debit - line.foreign_credit

    def _inverse_foreign_balance(self):
        for line in self:
            line.foreign_debit = (
                abs(line.foreign_balance) if line.foreign_balance > 0 else 0.0
            )
            line.foreign_credit = (
                abs(line.foreign_balance) if line.foreign_balance < 0 else 0.0
            )


    def _prepare_analytic_distribution_line(
        self, distribution, account_ids, distribution_on_each_plan
    ):
        """
        This method adds the foreign_amount in the foreign currency to the analytical account line
        """
        self.ensure_one()
        res = super()._prepare_analytic_distribution_line(
            distribution, account_ids, distribution_on_each_plan
        )
        # Proporcional al monto que ya calculo el core para esta linea.
        if self.balance:
            res["foreign_amount"] = res["amount"] * self.foreign_balance / self.balance
        else:
            res["foreign_amount"] = -self.foreign_balance * distribution / 100.0
        return res

    def _round_analytic_distribution_line(self, analytic_lines_vals):
        """Redondea foreign_amount y reparte su error igual que el core hace con amount.

        El core solo ajusta `amount`; sin esto, al guardar cada linea se redondea por
        separado y la suma en moneda alterna puede descuadrar centavos.
        """
        super()._round_analytic_distribution_line(analytic_lines_vals)
        currency = self.foreign_currency_id
        vals_list = [vals for vals in analytic_lines_vals or [] if "foreign_amount" in vals]
        if not currency or not vals_list:
            return
        rounding_error = 0.0
        for vals in vals_list:
            rounded = currency.round(vals["foreign_amount"])
            rounding_error += rounded - vals["foreign_amount"]
            vals["foreign_amount"] = rounded
        for vals in vals_list:
            if currency.is_zero(rounding_error):
                break
            step = max(
                currency.rounding,
                abs(currency.round(rounding_error / len(vals_list))),
            )
            if rounding_error < 0.0:
                vals["foreign_amount"] += step
                rounding_error += step
            else:
                vals["foreign_amount"] -= step
                rounding_error -= step

    @api.model
    def abs_amount_lines_ids_adjust(self):
        for line in self:
            line.write(
                {
                    "foreign_debit_adjustment": abs(line.foreign_debit_adjustment),
                    "foreign_credit_adjustment": abs(line.foreign_credit_adjustment),
                    "foreign_debit": abs(line.foreign_debit),
                    "foreign_credit": abs(line.foreign_credit),
                }
            )

    @api.onchange("quantity")
    def _onchange_quantity(self):
        if self.quantity < 0:
            raise ValidationError(_("The quantity entered cannot be negative"))

    @api.onchange("price_unit")
    def _onchange_price_unit(self):
        if self.price_unit < 0:
            raise ValidationError(_("The price entered cannot be negative"))

    # ── Real Portion ──

    @contextmanager
    def _sync_invoice(self, container):
        if container['records'].env.context.get('skip_invoice_line_sync'):
            yield
            return

        with super()._sync_invoice(container):
            yield

        self._fix_price_included_base_per_line(container['records'])
        self._apply_product_real_portion(container['records'])

    @api.onchange('amount_currency', 'currency_id')
    def _inverse_amount_currency(self):
        """
        Updates the 'balance' (company currency amount) whenever the 'amount_currency' 
        or 'currency_id' changes, ensuring a symmetric rounding.

        This method addresses the common floating-point discrepancy where a balance 
        converted to foreign currency and then back to company currency results in 
        a small difference (e.g., 0.01). 

        The logic performs a "Symmetry Test":
        1. It calculates the initial balance using the current exchange rate.
        2. It simulates a back-conversion to the foreign currency.
        3. If the back-conversion doesn't match the original 'amount_currency' due to 
        rounding noise, it applies a micro-adjustment to the 'balance' in the 
        company currency (VES) to force a perfect match.

        :return: None
        """
        for line in self:
            if line.currency_id == line.company_id.currency_id and line.balance != line.amount_currency:
                line.balance = line.amount_currency
                
            elif (
                line.currency_id != line.company_id.currency_id
                and not line.move_id.is_invoice(True)
                and not self.env.is_protected(self._fields['balance'], line)
            ):
                rate = line.currency_rate
                if not rate:
                    continue
                    
                raw_balance = line.amount_currency / rate
                
                rounded_balance = line.company_id.currency_id.round(raw_balance)
                
                back_to_foreign = rounded_balance * rate
                diff_foreign = line.amount_currency - back_to_foreign
                
                if not float_is_zero(diff_foreign, precision_rounding=line.currency_id.rounding):
                    adjustment = float_round(diff_foreign / rate, precision_rounding=line.company_id.currency_id.rounding)
                    line.balance = rounded_balance + adjustment
                else:
                    line.balance = rounded_balance

    def _get_effective_discount_percent(self):
        """Discount % that really applies to the line, used where the line
        amounts are rebuilt by hand instead of through the tax computation.
        Modules that discount through a field of their own extend it."""
        self.ensure_one()
        return self.discount or 0.0

    def _price_included_split(self):
        """Returns (base_currency, base_company, included_currency,
        included_company) of a product line whose taxes are all flat
        percentage price-included, or None for any other line.
        The rule lives in `account.tax._l10n_ve_price_included_split`."""
        self.ensure_one()
        move = self.move_id
        taxes = self.tax_ids
        if self.display_type != 'product' or not move.is_invoice(include_receipts=True):
            return None
        if not taxes._l10n_ve_is_simple_price_included():
            return None
        raw_included = (
            self.price_unit * self.quantity
            * (1 - self._get_effective_discount_percent() / 100.0) * move.direction_sign
        )
        currency = self.currency_id
        cc = move.company_currency_id
        rate = 1.0 if currency == cc else (self.currency_rate or 1.0)
        base_currency, included_currency = taxes._l10n_ve_price_included_split(raw_included, currency)
        base_company, included_company = taxes._l10n_ve_price_included_split(raw_included / rate, cc)
        return base_currency, base_company, included_currency, included_company

    @api.model
    def _fix_price_included_base_per_line(self, lines):
        """Recomputes each product line's price-included base on its own
        (core's `round_globally` sums ALL same-tax lines first, so
        identical lines can post different amounts). Scoped to simple
        flat percentage price-included taxes only."""
        for line in lines:
            if line.move_id.state != 'draft':
                continue
            split = line._price_included_split()
            if split is None:
                continue
            new_amount_currency, new_balance = split[0], split[1]
            if not line.currency_id.is_zero(new_amount_currency - line.amount_currency):
                line.amount_currency = new_amount_currency
            if not line.move_id.company_currency_id.is_zero(new_balance - line.balance):
                line.balance = new_balance

    @api.model
    def _apply_product_real_portion(self, lines):
        """Correct cross-currency rounding on product lines.

        When an invoice is in a foreign currency, each product line's balance
        (company currency) is independently rounded to the company currency's
        precision. The sum of these rounded balances can differ by the currency
        rounding unit from the rounded conversion of the total line amount at
        the raw exchange rate. This method distributes that difference across
        product lines proportionally so the entry remains balanced.

        The expected total uses the document's stored ``invoice_currency_rate``,
        not ``line.currency_rate`` (derived from an already-rounded balance) nor
        the rate of the date, which may have been edited after posting.
        """
        for move in lines.move_id:
            if not move.is_invoice(include_receipts=True):
                continue
            if move.currency_id == move.company_currency_id:
                continue
            if move.state != 'draft':
                continue
            if move.env.cr.cache.get(('_real_portion_distributed', move.id)):
                continue
            # The move's own `_sync_dynamic_lines` is running: it distributes
            # at the end, with the entry complete.
            if move.id in move.env.cr.cache.get('_dynamic_lines_in_progress', ()):
                continue

            cc = move.company_currency_id
            product_lines = lines.filtered(
                lambda l: l.move_id == move
                and l.display_type == 'product'
                and l.currency_id != l.company_currency_id
            )
            if not product_lines:
                continue

            total_currency = sum(product_lines.mapped('amount_currency'))
            rate_date = move.invoice_date or move.date or fields.Date.context_today(move)
            move_rate = move.invoice_currency_rate
            if move_rate:
                expected = cc.round(total_currency / move_rate)
            else:
                expected = cc.round(move.currency_id._convert(
                    total_currency, cc, move.company_id, rate_date
                ))
            actual = sum(product_lines.mapped('balance'))
            diff = cc.round(expected - actual)

            if cc.is_zero(diff):
                continue

            self._adjust_product_distribution(
                product_lines, diff, cc, move,
            )

    @api.model
    def _adjust_product_distribution(
        self, product_lines, diff, cc, move,
    ):
        bal_map = {line.id: line.balance for line in product_lines}
        total_abs = sum(abs(b) for b in bal_map.values())
        if cc.is_zero(total_abs):
            return

        sign = 1 if diff > 0 else -1
        abs_diff = abs(diff)
        sorted_ids = sorted(product_lines.ids, key=lambda lid: -abs(bal_map[lid]))
        remaining_units = round(abs_diff / cc.rounding)
        n = len(sorted_ids)

        for i, line_id in enumerate(sorted_ids):
            if remaining_units <= 0:
                break
            cur_bal = bal_map[line_id]
            if i < n - 1:
                ratio = abs(cur_bal) / total_abs
                share = cc.round(ratio * abs_diff)
                units = round(share / cc.rounding)
                if units > remaining_units:
                    units = remaining_units
            else:
                units = remaining_units
            new_balance = cc.round(cur_bal + sign * units * cc.rounding)
            product_lines.browse(line_id).balance = new_balance
            remaining_units -= units

        move.real_portion_count += 1

    
    @api.constrains("discount")
    def _check_max_discount(self):
        """Validates that discount value on invoice lines does not reach or exceed 100%."""
        for line in self:
            if not line.product_id:
                continue

            if line.discount >= 100.0:
                product_name = line.product_id.display_name
                discount_val = f"{line.discount}%"

                raise UserError(
                    _(
                        "Product: %(product)s\n"
                        "Discount: %(discount)s\n"
                        "Discounts of 100%% or higher are not allowed on invoices.\n"
                        "Please adjust the discount percentage before saving."
                    )
                    % {
                        "product": product_name,
                        "discount": discount_val,
                    }
                )

    def _check_constrains_account_id_journal_id(self):
        for line in self.filtered(
            lambda x: x.display_type not in ('line_section', 'line_subsection', 'line_note')
        ):
            journal = line.move_id.journal_id
            journal_currency = journal.currency_id
            # If the journal has no currency of its own, it accepts entries in
            # any currency (core behavior). If it DOES force a currency, no
            # line may use a different one -- block before running the core's
            # own validations (archived account, account secondary currency).
            if journal_currency and line.currency_id != journal_currency:
                raise UserError(_(
                    'The journal %(journal)s only accepts entries in %(journal_currency)s, '
                    'but this line is in %(line_currency)s.',
                    journal=journal.name,
                    journal_currency=journal_currency.name,
                    line_currency=line.currency_id.name,
                ))

    # ── Alternate-currency ("moneda alterna") exchange difference ──
    # Extends core's own exchange-difference move (or builds a standalone
    # one) so its lines also carry `foreign_debit`/`foreign_credit`.
    # Ver openspec: design-notes.md § _prepare_reconciliation_single_partial

    @api.model
    def _l10n_ve_exact_company_residual(self, available, aml_values, counterpart_currency, shadowed_aml_values,
                                        other_aml_values):
        """A company currency credit (a payment or an advance cross in Bs, not a document) worth less than what
        the foreign currency line owes, in both currencies, is consumed whole: core converts its residual to the foreign currency, rounds it, and converts
        it back at the same rate, which leaves a few cents of the line open (10.12 USD x 889.2553 = 8,999.26 of
        9,000 Bs). Core then records an exchange difference on EACH side: one entry with two lines natively, but
        two documents when the difference is a debit/credit note, and neither matches what the reconciliation
        announced. Converting back at the rate of the rounded residual itself consumes the exact amount, so the
        whole difference stays on the foreign currency line."""
        conversion = available.get(counterpart_currency)
        line = aml_values['aml']
        other_line = (other_aml_values or {}).get('aml')
        company_currency = line.company_currency_id
        remaining = aml_values['amount_residual']
        if (
            not conversion
            or not other_line
            or counterpart_currency == company_currency
            or company_currency.is_zero(remaining)
            or line.move_id.is_invoice(include_receipts=True)
            or line._get_reconciliation_aml_field_value('currency_id', shadowed_aml_values) != company_currency
            or other_line._get_reconciliation_aml_field_value('currency_id', shadowed_aml_values)
            != counterpart_currency
        ):
            return
        owed, owed_currency = other_aml_values['amount_residual'], other_aml_values['amount_residual_currency']
        residual = abs(conversion['residual'])
        # Covering the whole debt in Bs is ticket 17315's case, settled below at the invoice rate.
        if (
            company_currency.is_zero(owed)
            or counterpart_currency.compare_amounts(residual, abs(owed_currency)) >= 0
            or company_currency.compare_amounts(abs(remaining), abs(owed)) >= 0
        ):
            return

        def bs_range(rate):
            half = counterpart_currency.rounding / 2
            return [company_currency.round(amount / rate) for amount in (residual - half, residual, residual + half)]

        # Core keeps the whole line when both conversions fall within each other's rounding (same rate):
        # only the cents it would leave open are corrected.
        credit_range, debit_range = bs_range(conversion['rate']), bs_range(abs(owed_currency / owed))
        credit, debit = min(credit_range[1], abs(remaining)), debit_range[1]
        if credit_range[0] <= debit <= credit_range[2] and debit_range[0] <= credit <= debit_range[2]:
            return
        if company_currency.compare_amounts(credit, abs(remaining)) < 0:
            conversion['rate'] = residual / abs(remaining)

    @api.model
    def _prepare_move_line_residual_amounts(self, aml_values, counterpart_currency, shadowed_aml_values=None,
                                            other_aml_values=None):
        """EXTENDS core: a company currency payment that covers everything a
        foreign currency invoice owes in company currency settles everything it
        owes in its own currency too.

        The two residuals of the invoice do not always convert into each other:
        with `round_per_line` each tax line is rounded on its own in both
        currencies. Core converts the payment at the day's rate and leaves the
        difference open although the whole debt was paid (ticket 17315).

        A company currency line that the other line consumes whole is consumed
        at its exact amount (see `_l10n_ve_exact_company_residual`).
        """
        available = super()._prepare_move_line_residual_amounts(
            aml_values, counterpart_currency, shadowed_aml_values=shadowed_aml_values,
            other_aml_values=other_aml_values,
        )
        self._l10n_ve_exact_company_residual(available, aml_values, counterpart_currency, shadowed_aml_values,
                                             other_aml_values)
        payment_line = aml_values['aml']
        invoice_line = (other_aml_values or {}).get('aml')
        conversion = available.get(counterpart_currency)
        if (
            not conversion
            or not invoice_line
            or counterpart_currency == payment_line.company_currency_id
            or payment_line._get_reconciliation_aml_field_value(
                'currency_id', shadowed_aml_values) != payment_line.company_currency_id
            or payment_line.move_id.is_invoice(include_receipts=True)
            or not invoice_line.move_id.is_invoice(include_receipts=True)
            or invoice_line._get_reconciliation_aml_field_value(
                'currency_id', shadowed_aml_values) != counterpart_currency
        ):
            return available

        owed = other_aml_values['amount_residual']
        owed_currency = other_aml_values['amount_residual_currency']
        paid = aml_values['amount_residual']
        company_currency = payment_line.company_currency_id
        if (
            company_currency.is_zero(owed)
            or counterpart_currency.is_zero(owed_currency)
            or company_currency.compare_amounts(abs(paid), abs(owed)) < 0
        ):
            return available

        # Only at the invoice's own rate: any other rate is a real exchange difference.
        invoice_rate = invoice_line.move_id.invoice_currency_rate
        if not invoice_rate or not math.isclose(conversion['rate'], invoice_rate, rel_tol=1e-9):
            return available

        # Only the rounding drift of the invoice itself: at most one unit per product line.
        drift = counterpart_currency.round(abs(owed_currency) - abs(owed) * invoice_rate)
        product_lines = invoice_line.move_id.invoice_line_ids.filtered(lambda l: l.display_type == 'product')
        max_drift = counterpart_currency.rounding * max(len(product_lines), 1)
        if counterpart_currency.is_zero(drift) or counterpart_currency.compare_amounts(abs(drift), max_drift) > 0:
            return available

        rate = abs(owed_currency / owed)
        available[counterpart_currency] = {
            'residual': counterpart_currency.round(paid * rate),
            'rate': rate,
        }
        return available

    def _prepare_reconciliation_single_partial(self, debit_values, credit_values, shadowed_aml_values=None, **kwargs):
        debit_line = debit_values.get('aml')
        credit_line = credit_values.get('aml')
        initial_debit_residual = debit_values.get('amount_residual')
        initial_credit_residual = credit_values.get('amount_residual')

        res = super()._prepare_reconciliation_single_partial(
            debit_values, credit_values, shadowed_aml_values=shadowed_aml_values, **kwargs
        )

        # `shadowed_aml_values` only shows up on preview/simulation calls
        # (e.g. the Enterprise reconcile wizard's `_compute_reco_wizard_data`,
        # recomputed on every UI change to paint residuals before anything is
        # confirmed) -- the real reconciliation path (`_reconcile_plan_with_sync`)
        # never passes it. Everything past this point either queues a
        # standalone entry on the cursor (flushed as a REAL posted move by
        # `_create_exchange_difference_moves`, even if the user ends up
        # confirming a different pairing) or mutates a dict that's about to
        # be persisted -- neither is safe to run for a "what if" computation.
        # Ver openspec: design-notes.md § _prepare_reconciliation_single_partial
        if shadowed_aml_values:
            return res

        # Honor core's own suppression context, or an absent
        # `exchange_values` here reads as "nothing to fix" and wrongly
        # falls through to the standalone branch below.
        # Ver openspec: design-notes.md § _prepare_reconciliation_single_partial
        if self.env.context.get('no_exchange_difference') or self.env.context.get('no_exchange_difference_no_recursive'):
            return res

        exchange_values = (res or {}).get('exchange_values') or {}
        line_commands = (exchange_values.get('move_values') or {}).get('line_ids') or []

        if not debit_line or not credit_line or not (res or {}).get('partial_values'):
            return res

        # Ver openspec: design-notes.md § _prepare_reconciliation_single_partial
        exchange_date = self._get_alt_exchange_date(debit_line, credit_line, exchange_values)

        # Prefer the invoice side as rate source (core's own convention);
        # fall back to the earlier-dated side when neither is an invoice.
        # Ver openspec: design-notes.md § _prepare_reconciliation_single_partial
        if debit_line.move_id.is_invoice(True):
            rate_source, counterpart = debit_line, credit_line
        elif credit_line.move_id.is_invoice(True):
            rate_source, counterpart = credit_line, debit_line
        elif debit_line.date <= credit_line.date:
            rate_source, counterpart = debit_line, credit_line
        else:
            rate_source, counterpart = credit_line, debit_line

        # A rate source already in the alternate currency has exact exposure: its native slice carries no alternate
        # amount (see `_alt_exchange_diff_currency`) and only the NET of both lines is real. Any other case injects
        # its slice into core's native entry, as always.
        # Ver openspec: design-notes.md § _prepare_reconciliation_single_partial
        excluded = not rate_source._alt_exchange_diff_currency(rate_source)
        if line_commands and not excluded:
            self._inject_foreign_exchange_amounts(exchange_values, rate_source, debit_line, credit_line)
            return res
        # Empty `line_commands` genuinely means nothing needed fixing in
        # company currency at all (core zeroes residuals before any other
        # module diverts the document) -- safe to diff residuals directly.
        if not line_commands and not self._get_settled_company_amount(
                debit_line, debit_values.get('amount_residual'), initial_debit_residual):
            return res

        # No sign re-orientation needed: the result is symmetric in
        # debit/credit, already correctly signed for `rate_source` as-is.
        # Ver openspec: design-notes.md § compute_alt_exchange_diff_from_settlement
        debit_residuals = (initial_debit_residual, debit_values.get('amount_residual'))
        credit_residuals = (initial_credit_residual, credit_values.get('amount_residual'))
        consumed = None
        if debit_line._alt_exchange_diff_currency():
            consumed = debit_line._l10n_ve_settled_foreign_amounts(
                credit_line, debit_values, credit_values, debit_residuals, credit_residuals,
            )
            self._l10n_ve_record_foreign_consumption(
                res['partial_values'], debit_values, credit_values, consumed,
            )
        alt_diff = debit_line._compute_alt_exchange_diff_from_settlement(
            credit_line, *debit_residuals, *credit_residuals, rate_source, consumed=consumed,
        )
        if not alt_diff:
            return res

        if line_commands:
            # Core's native entry exists: the net goes ON it (one asiento, both currencies).
            self._set_alt_on_exchange_pair(exchange_values, line_commands[0][2], line_commands[1][2], alt_diff)
            return res
        self._queue_standalone_foreign_exchange_difference(rate_source, counterpart, alt_diff, exchange_date)
        return res

    @api.model
    def _l10n_ve_exchange_reference_date(self, lines):
        """Reconciliation date: the latest of the line dates, using an invoice's
        invoice date (`invoice_date_display`) rather than its accounting date. On a vendor
        bill the accounting date can be today (core moves it to the open period or to the
        sequence), and the exchange entry must carry the invoice's date."""
        dates = []
        for line in lines:
            move = getattr(line, 'move_id', None)
            invoice_date = move and move.is_invoice(include_receipts=True) and (move.invoice_date_display or move.invoice_date)
            if invoice_date:
                dates.append(invoice_date)
            elif line.date:
                dates.append(line.date)
        return max(dates) if dates else False

    def _get_alt_exchange_date(self, debit_line, credit_line, exchange_values):
        """Date for the alternate-currency exchange difference entry.

        Reuses core's own exchange-move date. If it built none, uses the
        reconciliation date (`max(debit, credit)`, with invoices at their
        invoice date) -- never "today" (wrong rate for past partials) -- and
        only when that date falls in a locked period applies the core rule
        (`journal.accounting_date`), the same one the native entry follows. Without
        an exchange journal there is no rule to apply: the raw date is kept.
        Ver openspec: design-notes.md § _prepare_reconciliation_single_partial
        """
        exchange_date = (exchange_values.get('move_values') or {}).get('date')
        if exchange_date:
            return exchange_date
        exchange_date = self._l10n_ve_exchange_reference_date([debit_line, credit_line])
        exchange_journal = self._get_exchange_journal(debit_line.company_id)
        if not exchange_journal:
            return exchange_date
        if not debit_line.company_id._get_violated_lock_dates(exchange_date, True, exchange_journal):
            return exchange_date
        return exchange_journal.with_context(move_date=exchange_date).accounting_date

    def _get_settled_company_amount(self, debit_line, new_residual, initial_residual):
        """Signed company-currency amount settled in this partial, from the
        DEBIT side's perspective. Only meaningful when core found no
        per-side currency asymmetry to fix (see caller).
        """
        company_currency = debit_line.company_id.currency_id
        consumed = company_currency.round(abs(initial_residual or 0.0) - abs(new_residual or 0.0))
        if company_currency.is_zero(consumed):
            return 0.0
        sign = 1.0 if (initial_residual or 0.0) >= 0 else -1.0
        return sign * consumed

    def _foreign_exposure_at_residual(self, residual):
        """Pure function of `residual`: alternate-currency amount out of
        this line's own FIXED `foreign_debit`/`foreign_credit`, scaled by
        `residual / original` (never re-derived from a rate here). Being
        pure is what makes multi-partial sums telescope with zero drift.
        Ver openspec: design-notes.md § foreign_exposure_at_residual
        """
        self.ensure_one()
        company_currency = self.company_id.currency_id
        original = self.debit - self.credit
        if company_currency.is_zero(original) or company_currency.is_zero(residual):
            return 0.0
        original_foreign = self.foreign_debit - self.foreign_credit
        if company_currency.is_zero(residual - original):
            return original_foreign
        foreign_currency = self.company_id.foreign_currency_id
        return foreign_currency.round(original_foreign * (residual / original))

    def _alt_exchange_diff_currency(self, rate_source=None):
        """The company's alternate currency, or `False` if the toggle is
        off or none is configured. With `rate_source` (the slice injected
        into core's native entry) also `False` when it is itself
        denominated in that currency: its exposure is already exact, so
        the native VEF difference must not carry an alternate amount. The
        net of both lines (`_compute_alt_exchange_diff_from_settlement`)
        has no such exclusion: it is zero by itself when both sides are
        exact, and the remainder is real.
        Ver openspec: design-notes.md § Exclusión: factura en moneda alterna
        """
        company = self.company_id
        if not company.l10n_ve_use_foreign_exchange_diff:
            return False
        foreign_currency = company.foreign_currency_id
        if not foreign_currency or foreign_currency == company.currency_id:
            return False
        if rate_source is not None and rate_source.currency_id == foreign_currency:
            return False
        return foreign_currency

    def _l10n_ve_foreign_remaining(self, residual_before, values):
        """Alternate amount this line has left, from what its partials recorded as consumed
        (stored ones plus those pending in `values`). Falls back to the prorated share when
        they don't account for the whole settled amount."""
        self.ensure_one()
        company_currency = self.company_id.currency_id
        partials = (self.matched_debit_ids | self.matched_credit_ids).filtered('l10n_ve_foreign_consumed_set')
        covered = sum(partials.mapped('amount')) + values.get('l10n_ve_foreign_covered', 0.0)
        original = self.debit - self.credit
        if company_currency.compare_amounts(covered, abs(original) - abs(residual_before)):
            return self._foreign_exposure_at_residual(residual_before)
        consumed = (
            sum(partials.filtered(lambda p: p.debit_move_id == self).mapped('l10n_ve_debit_foreign_consumed'))
            + sum(partials.filtered(lambda p: p.credit_move_id == self).mapped('l10n_ve_credit_foreign_consumed'))
            + values.get('l10n_ve_foreign_consumed', 0.0)
        )
        return self.foreign_debit - self.foreign_credit - consumed

    def _l10n_ve_settled_foreign_amounts(
        self, other, self_values, other_values, self_residuals, other_residuals,
    ):
        """Alternate amounts consumed by `self` (debit) and `other` (credit) in one partial.
        Residuals are (before, after) pairs.

        A line that gets fully settled consumes whatever it has left; one that stays open
        consumes its prorated share. When the partial closes a document line (e.g. an
        installment) and leaves the other side open at the same rate, the open side consumes
        the amount of the closed line instead: they only differ by rounding.
        """
        self.ensure_one()
        company_currency = self.company_id.currency_id
        sides = []
        for line, values, (before, after) in (
            (self, self_values, self_residuals), (other, other_values, other_residuals),
        ):
            remaining = line._l10n_ve_foreign_remaining(before, values)
            closed = company_currency.is_zero(after)
            amount = remaining if closed else (
                line._foreign_exposure_at_residual(before) - line._foreign_exposure_at_residual(after)
            )
            sides.append({'line': line, 'amount': amount, 'remaining': remaining, 'closed': closed})
        debit, credit = sides
        if debit['closed'] != credit['closed']:
            closed, opened = (debit, credit) if debit['closed'] else (credit, debit)
            if closed['line']._l10n_ve_is_rounding_apart(opened['line'], closed['amount'], opened):
                opened['amount'] = -closed['amount']
        return debit['amount'], credit['amount']

    def _l10n_ve_is_rounding_apart(self, opened_line, closed_amount, opened):
        """Whether the open side of a partial can take the amount of this closed document line."""
        self.ensure_one()
        foreign_currency = self.company_id.foreign_currency_id
        if not self.move_id.is_invoice(include_receipts=True):
            return False
        if foreign_currency in (self.currency_id, opened_line.currency_id):
            return False
        if float_compare(self.foreign_inverse_rate, opened_line.foreign_inverse_rate, precision_digits=6):
            return False
        difference = abs(foreign_currency.round(closed_amount + opened['amount']))
        return (
            foreign_currency.compare_amounts(difference, foreign_currency.rounding) <= 0
            and foreign_currency.compare_amounts(abs(closed_amount), abs(opened['remaining'])) <= 0
        )

    @api.model
    def _l10n_ve_record_foreign_consumption(self, partial_values, debit_values, credit_values, consumed):
        """Stores the consumption on the partial to be created and keeps it at hand for the
        next partials of the same reconciliation, which don't see it in the database yet."""
        debit_consumed, credit_consumed = consumed
        partial_values.update({
            'l10n_ve_debit_foreign_consumed': debit_consumed,
            'l10n_ve_credit_foreign_consumed': credit_consumed,
            'l10n_ve_foreign_consumed_set': True,
        })
        for values, amount in ((debit_values, debit_consumed), (credit_values, credit_consumed)):
            values['l10n_ve_foreign_consumed'] = values.get('l10n_ve_foreign_consumed', 0.0) + amount
            values['l10n_ve_foreign_covered'] = values.get('l10n_ve_foreign_covered', 0.0) + partial_values['amount']

    def _compute_alt_exchange_diff_from_settlement(
        self, other, self_residual_before, self_residual_after,
        other_residual_before, other_residual_after, rate_source, consumed=None,
    ):
        """Signed alt-currency diff from settling `self` and `other` in one
        partial: `consumed(self) + consumed(other)`, each from that line's
        OWN fixed foreign amount. Symmetric by construction, so no sign
        re-orientation is ever needed by the caller.
        Ver openspec: design-notes.md § compute_alt_exchange_diff_from_settlement
        """
        self.ensure_one()
        foreign_currency = self._alt_exchange_diff_currency()
        if not foreign_currency:
            return 0.0
        if consumed is None:
            consumed = (
                self._foreign_exposure_at_residual(self_residual_before)
                - self._foreign_exposure_at_residual(self_residual_after),
                other._foreign_exposure_at_residual(other_residual_before)
                - other._foreign_exposure_at_residual(other_residual_after),
            )
        diff = foreign_currency.round(sum(consumed))
        return 0.0 if foreign_currency.is_zero(diff) else diff

    def _compute_alt_exchange_diff_from_slice(self, residual_before, rate_source):
        """One-sided version of `_compute_alt_exchange_diff_from_settlement`,
        for a slice of THIS line's residual that core already isolated as
        "the leftover this line needs fixed" (`_inject_foreign_exchange_amounts`).
        Ver openspec: design-notes.md § compute_alt_exchange_diff_from_slice
        """
        self.ensure_one()
        foreign_currency = self._alt_exchange_diff_currency(rate_source)
        if not foreign_currency:
            return 0.0
        diff = foreign_currency.round(self._foreign_exposure_at_residual(residual_before))
        return 0.0 if foreign_currency.is_zero(diff) else diff

    def _resolve_closing_line(self, closing_vals, debit_line, credit_line):
        """Identify which of `debit_line`/`credit_line` a `closing_vals`
        dict (from core) belongs to, via its `reconciled_lines_ids`
        command -- more robust than assuming a fixed pairing order.
        Ver openspec: design-notes.md § resolve_closing_line
        """
        for command in closing_vals.get('reconciled_lines_ids') or []:
            if isinstance(command, (list, tuple)) and len(command) == 3 and command[0] == 6:
                closed_ids = set(command[2] or [])
                if debit_line.id in closed_ids:
                    return debit_line
                if credit_line.id in closed_ids:
                    return credit_line
        return None

    def _inject_foreign_exchange_amounts(self, exchange_values, rate_source, debit_line, credit_line):
        """Adds `foreign_debit`/`foreign_credit` to the lines core just
        built, deriving the base amount from what core itself put in each
        pair's `debit`/`credit` (never re-derived independently).
        Ver openspec: design-notes.md § inject_foreign_exchange_amounts
        """
        line_commands = (exchange_values.get('move_values') or {}).get('line_ids') or []
        i = 0
        while i + 1 < len(line_commands):
            closing_vals = line_commands[i][2]
            gain_vals = line_commands[i + 1][2]
            # Reconstructs core's signed `amount_residual`; falls back to
            # `amount_currency` for core's second branch
            # (`amount_residual_currency`, `debit`/`credit` both 0 there).
            # Ver openspec: design-notes.md § inject_foreign_exchange_amounts
            base_amount = closing_vals.get('credit', 0.0) - closing_vals.get('debit', 0.0)
            if not base_amount:
                base_amount = -closing_vals.get('amount_currency', 0.0)
            owning_line = self._resolve_closing_line(closing_vals, debit_line, credit_line) or rate_source
            alt_diff = owning_line._compute_alt_exchange_diff_from_slice(base_amount, rate_source)
            self._set_alt_on_exchange_pair(exchange_values, closing_vals, gain_vals, alt_diff)
            i += 2

    @api.model
    def _set_alt_on_exchange_pair(self, exchange_values, closing_vals, gain_vals, alt_diff):
        """Writes the signed alternate amount `alt_diff` on a closing/gain pair of core's native entry."""
        if not alt_diff:
            return
        closing_vals['foreign_debit'] = abs(alt_diff) if alt_diff < 0.0 else 0.0
        closing_vals['foreign_credit'] = abs(alt_diff) if alt_diff > 0.0 else 0.0
        closing_vals['not_foreign_recalculate'] = True
        gain_vals['foreign_debit'] = abs(alt_diff) if alt_diff > 0.0 else 0.0
        gain_vals['foreign_credit'] = abs(alt_diff) if alt_diff < 0.0 else 0.0
        gain_vals['not_foreign_recalculate'] = True
        exchange_values['move_values']['l10n_ve_exchange_foreign_diff_entry'] = True

    def _queue_standalone_foreign_exchange_difference(self, line, counterpart, amount_foreign, exchange_date):
        """Queues a standalone, alternate-only exchange difference entry
        on the cursor, flushed once by `_create_exchange_difference_moves`
        (the `account.partial.reconcile` for these lines doesn't exist yet
        at this point in core's flow). `amount_foreign` is already signed.
        """
        if not amount_foreign:
            return
        exchange_date = exchange_date or fields.Date.context_today(self)
        queue = getattr(self.env.cr, '_l10n_ve_foreign_exchange_pending', None)
        if queue is None:
            queue = []
            self.env.cr._l10n_ve_foreign_exchange_pending = queue
        queue.append({
            'line': line, 'counterpart': counterpart,
            'amount_foreign': amount_foreign, 'date': exchange_date,
        })

    @api.model
    def _create_exchange_difference_moves(self, exchange_diff_values_list):
        """Runs `super()` first (native entries, already carrying injected
        alternate amounts), then flushes the standalone-entry queue.
        """
        exchange_moves = super()._create_exchange_difference_moves(exchange_diff_values_list)

        # Popped BEFORE processing (plain cursor state, not ORM-
        # transactional): must not survive a savepoint rollback into the
        # next attempt on the same cursor. Same pattern as
        # `l10n_ve_exchange_difference._create_exchange_difference_moves`.
        pending = getattr(self.env.cr, '_l10n_ve_foreign_exchange_pending', None) or []
        self.env.cr._l10n_ve_foreign_exchange_pending = []
        try:
            for descriptor in pending:
                descriptor['line']._create_standalone_foreign_exchange_difference_entry(
                    descriptor['counterpart'], descriptor['amount_foreign'], descriptor['date'],
                )
        finally:
            self.env.cr._l10n_ve_foreign_exchange_pending = []

        return exchange_moves

    def _find_settlement_partial(self, counterpart):
        """The exact `account.partial.reconcile` these two LINES (not just
        moves, to stay precise across several installments) became, once
        core has created it -- available by the time this runs.
        """
        self.ensure_one()
        return self.env['account.partial.reconcile'].search([
            ('debit_move_id', 'in', (self.id, counterpart.id)),
            ('credit_move_id', 'in', (self.id, counterpart.id)),
        ], order='id desc', limit=1)

    def _create_standalone_foreign_exchange_difference_entry(self, counterpart, amount_foreign, entry_date):
        """Posts core's same two-line exchange-difference shape (same
        accounts/journal) with zero company-currency amounts and only
        `foreign_debit`/`foreign_credit` set. Idempotency and reversal ride
        on the NATIVE `exchange_move_id` field (reused if already set on
        this partial; core reverses it automatically on unlink).
        """
        self.ensure_one()
        company = self.company_id
        payment_move = counterpart.move_id if counterpart else self.env['account.move']
        partial = self._find_settlement_partial(counterpart)

        if partial and partial.exchange_move_id:
            return partial.exchange_move_id

        if not partial:
            # No `account.partial.reconcile` to hook `exchange_move_id` on
            # means no way to auto-reverse this entry later -- posting it
            # anyway would leave a real, permanent orphan in the exchange-diff
            # journal. Skip it instead; it was queued from a partial that
            # never actually settled as previewed.
            _logger.warning(
                "l10n_ve_use_foreign_exchange_diff: could not locate the "
                "settlement partial for move %s (source %s) -- skipping the "
                "standalone entry instead of posting one that could never "
                "be reversed automatically.",
                self.move_id.id, self.id,
            )
            return self.env['account.move']

        journal = self._get_exchange_journal(company)
        exchange_account = self._get_exchange_account(company, amount_foreign)
        if not journal or not exchange_account:
            raise UserError(_(
                "Configure the 'Exchange Gain or Loss Journal' and its "
                "Gain/Loss accounts in your company settings before "
                "reconciling documents with the alternate currency "
                "exchange difference enabled."
            ))

        move = self.env['account.move'].with_company(company).with_context(no_exchange_difference=True).create({
            'move_type': 'entry',
            # A branch uses its parent's exchange journal: without an explicit company the
            # entry would belong to the parent and could not point to the branch's
            # documents (`check_company`).
            'company_id': company.id,
            'journal_id': journal.id,
            'date': entry_date,
            'l10n_ve_exchange_foreign_diff_entry': True,
            'l10n_ve_exchange_foreign_source_move_id': self.move_id.id,
            'l10n_ve_exchange_foreign_payment_move_id': payment_move.id,
            'line_ids': [
                Command.create({
                    'name': _('Alternate currency exchange difference'),
                    'account_id': self.account_id.id,
                    'currency_id': self.currency_id.id,
                    'partner_id': self.partner_id.id,
                    'debit': 0.0,
                    'credit': 0.0,
                    'not_foreign_recalculate': True,
                    'foreign_debit': abs(amount_foreign) if amount_foreign < 0.0 else 0.0,
                    'foreign_credit': abs(amount_foreign) if amount_foreign > 0.0 else 0.0,
                }),
                Command.create({
                    'name': _('Alternate currency exchange difference'),
                    'account_id': exchange_account.id,
                    'currency_id': self.currency_id.id,
                    'partner_id': self.partner_id.id,
                    'debit': 0.0,
                    'credit': 0.0,
                    'not_foreign_recalculate': True,
                    'foreign_debit': abs(amount_foreign) if amount_foreign > 0.0 else 0.0,
                    'foreign_credit': abs(amount_foreign) if amount_foreign < 0.0 else 0.0,
                }),
            ],
        })
        move.with_context(validate_analytic=False)._post(soft=False)

        # Claims this move as the partial's own exchange-diff move -- from
        # here on, breaking this exact settlement (removing `partial`) makes
        # core reverse `move` automatically, the same way it already does
        # for its own native exchange entries. `partial` is guaranteed here:
        # the no-partial case returns early above instead of posting an
        # orphan.
        partial.exchange_move_id = move.id
        return move

    # ── "Reconciled Items" must surface the standalone entry too ──
    # The standalone entry never reconciles by design, so core's own
    # `open_reconcile_view` never finds it on its own.
    # Ver openspec: design-notes.md § open_reconcile_view (Reconciled Items)

    def open_reconcile_view(self):
        action = super().open_reconcile_view()

        # Parsed defensively: core builds a single `[('id', 'in', ids)]`
        # leaf today, but nothing guarantees that shape survives a patch.
        domain = action.get('domain')
        existing_ids = set()
        if isinstance(domain, (list, tuple)):
            for leaf in domain:
                if (
                    isinstance(leaf, (list, tuple)) and len(leaf) == 3
                    and leaf[0] == 'id' and leaf[1] == 'in'
                    and isinstance(leaf[2], (list, tuple, set))
                ):
                    existing_ids.update(leaf[2])

        # Every document involved in the settlement chain, not only the one
        # this view was opened from: core already walks the full chain
        # (`_all_reconciled_lines`), so the standalone entry must be matched
        # against all of it -- invoice, payment, native exchange entry --
        # and not just `self.move_id`.
        related_moves = self.move_id | self.browse(existing_ids).move_id
        # Opened FROM the standalone entry itself (it never reconciles):
        # pull in the documents it was produced by, and their chains.
        standalone = self.move_id.filtered('l10n_ve_exchange_foreign_diff_entry')
        origin_moves = (
            standalone.l10n_ve_exchange_foreign_source_move_id
            | standalone.l10n_ve_exchange_foreign_payment_move_id
        )
        if origin_moves:
            origin_lines = origin_moves.line_ids.filtered(
                lambda l: l.account_id.account_type in ('asset_receivable', 'liability_payable')
            )
            chain = origin_lines._all_reconciled_lines().filtered(
                lambda l: l.matched_debit_ids or l.matched_credit_ids
            )
            existing_ids |= set(chain.ids)
            related_moves |= origin_moves | chain.move_id

        # Matched on either linked move; only the "closing" line (the one on
        # the settled account: receivable/payable or the advance account of a
        # crossed advance, never the gain/loss counterpart) belongs here.
        # Ver openspec: design-notes.md § open_reconcile_view (Reconciled Items)
        companies = related_moves.company_id
        exchange_accounts = (
            companies.income_currency_exchange_account_id
            | companies.expense_currency_exchange_account_id
        )
        extra_lines = self.env['account.move.line'].search([
            '|',
            ('move_id.l10n_ve_exchange_foreign_source_move_id', 'in', related_moves.ids),
            ('move_id.l10n_ve_exchange_foreign_payment_move_id', 'in', related_moves.ids),
            ('account_id', 'not in', exchange_accounts.ids),
            ('parent_state', '=', 'posted'),
            # A reversed entry stays `posted` by design -- exclude it, the
            # settlement it was tracking is gone.
            ('move_id.reversal_move_ids', '=', False),
        ])
        if not extra_lines:
            if existing_ids:
                action['domain'] = [('id', 'in', list(existing_ids))]
            return action

        action['domain'] = [('id', 'in', list(existing_ids | set(extra_lines.ids)))]
        return action
