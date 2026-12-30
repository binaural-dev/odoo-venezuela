from odoo.tools.float_utils import float_is_zero, float_round
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError
from odoo.tools.misc import formatLang

import logging

_logger = logging.getLogger(__name__)


class AccountTax(models.Model):
    _inherit = "account.tax"

    @api.model
    def _get_tax_group_product_lines(self, product_lines, group):
        """Líneas de producto que llevan algún impuesto de `group` (un elemento
        de `tax_groups` del resumen de `tax_totals`).

        Un impuesto 'group' deja al PADRE en `l.tax_ids`, pero el núcleo expande
        `involved_tax_ids` a sus HIJOS: se comprueban ambos."""
        involved_tax_ids = set(group.get('involved_tax_ids', []))
        return product_lines.filtered(
            lambda l: (set(l.tax_ids.ids) & involved_tax_ids)
            or (set(l.tax_ids.children_tax_ids.ids) & involved_tax_ids)
        )

    @api.model
    def _fix_tax_amount_for_round_per_line(self, res, record, company):
        """Corrige `tax_amount` para `tax_calculation_rounding_method ==
        'round_per_line'`. `account.move._sync_tax_lines` (`account_move.py`,
        `_per_line_tax_sums`) ya redondea el impuesto de cada línea de
        producto individualmente y suma los montos redondeados -- el método
        de la máquina fiscal, que es lo que realmente se postea al libro
        (`account.move.line.balance`/`amount_currency` de las líneas `tax`).
        Pero este summary se calcula de forma independiente desde
        `base_lines` a través del motor del core (`super()` en el llamador),
        que sigue sumando las bases y redondeando una sola vez sin importar
        el modo configurado. Sin esta corrección, el widget de la factura y
        el PDF impreso mostrarían un IVA distinto al que realmente se
        posteó -- las líneas de impuesto reales son la única fuente de
        verdad, una vez que existen.

        Precisamente por eso se sale temprano si `record` es un registro
        virtual (`NewId`, típico de un onchange en vivo sobre un borrador
        todavía no guardado): en ese momento no existe ningún asiento real
        que igualar todavía, y `record.line_ids` puede traer líneas de
        impuesto desactualizadas de un paso de onchange anterior (ej. el
        usuario cambió la moneda y luego el precio en el mismo borrador,
        sin guardar entre medio) -- corregir contra esas líneas pisaría el
        `tax_amount` recién calculado por el core (ya correcto para el
        precio actual) con un valor obsoleto."""
        if record._name != 'account.move' or not record.is_invoice(include_receipts=True):
            return
        if isinstance(record.id, api.NewId):
            return
        real_tax_lines = record.line_ids.filtered(lambda l: l.display_type == 'tax')
        if not real_tax_lines:
            return
        if company.tax_calculation_rounding_method != 'round_per_line' and not any(
            t.price_include and not t.include_base_amount for t in real_tax_lines.tax_line_id
        ):
            return

        cc = company.currency_id
        doc_currency = record.currency_id
        sign = record.direction_sign
        by_group = {}
        for line in real_tax_lines:
            gid = line.tax_group_id.id
            entry = by_group.setdefault(gid, {'balance': 0.0, 'amount_currency': 0.0})
            entry['balance'] += line.balance
            entry['amount_currency'] += line.amount_currency

        total_tax_diff = 0.0
        total_tax_diff_currency = 0.0
        for subtotal in res.get('subtotals', []):
            for tg in subtotal.get('tax_groups', []):
                group_totals = by_group.get(tg.get('id'))
                if group_totals is None:
                    continue
                correct_tax = cc.round(group_totals['balance'] * sign)
                correct_tax_currency = doc_currency.round(group_totals['amount_currency'] * sign)
                diff = cc.round(correct_tax - tg.get('tax_amount', 0.0))
                diff_currency = doc_currency.round(correct_tax_currency - tg.get('tax_amount_currency', 0.0))
                if cc.is_zero(diff) and doc_currency.is_zero(diff_currency):
                    continue
                tg['tax_amount'] = correct_tax
                tg['tax_amount_currency'] = correct_tax_currency
                total_tax_diff += diff
                total_tax_diff_currency += diff_currency

        if cc.is_zero(total_tax_diff) and doc_currency.is_zero(total_tax_diff_currency):
            return

        # Re-aggregate subtotal/top-level totals from the corrected
        # tax_groups, mirroring the core's own aggregation
        # (account_tax.py:2889-2893 upstream).
        for subtotal in res.get('subtotals', []):
            subtotal['tax_amount'] = sum(tg.get('tax_amount', 0.0) for tg in subtotal.get('tax_groups', []))
            subtotal['tax_amount_currency'] = sum(
                tg.get('tax_amount_currency', 0.0) for tg in subtotal.get('tax_groups', [])
            )
        res['tax_amount'] = cc.round(res.get('tax_amount', 0.0) + total_tax_diff)
        res['tax_amount_currency'] = doc_currency.round(res.get('tax_amount_currency', 0.0) + total_tax_diff_currency)
        res['total_amount'] = cc.round(res.get('total_amount', 0.0) + total_tax_diff)
        res['total_amount_currency'] = doc_currency.round(
            res.get('total_amount_currency', 0.0) + total_tax_diff_currency
        )


    # ── Global: el centavo del redondeo cae en el grupo de impuesto al que pertenece ──
    # Con `round_globally`, el núcleo agrupa las líneas por moneda, nota de crédito
    # y `computation_key`, pero NO por grupo de impuesto: la diferencia entre el
    # total redondeado de las bases y la suma de las bases redondeadas de TODA la
    # factura se reparte entre todas las líneas (cae en la de mayor base). Si esa
    # diferencia nace en el grupo IVA, puede caer en una línea exenta e inflar la
    # base del grupo Exento (y la del IVA queda un centavo por debajo) en el
    # documento fiscal. Se reparte la diferencia dentro de cada grupo de impuesto
    # (las líneas con `computation_key` siguen redondeándose juntas, como en el núcleo).
    @api.model
    def _get_base_line_rounding_key(self, base_line):
        """Clave con la que se reparte la diferencia de redondeo de una línea base.

        Las líneas con `computation_key` (combos, anticipos...) se redondean juntas
        por diseño del núcleo y se respetan. Las demás comparten la diferencia con
        las líneas de sus mismos grupos de impuesto (tupla ordenada de ids; vacía
        si la línea no lleva impuestos)."""
        if base_line.get('computation_key'):
            return ('computation_key', base_line['computation_key'])
        taxes = base_line['tax_ids'].flatten_taxes_hierarchy()
        return ('tax_groups', tuple(sorted(set(taxes.tax_group_id.ids))))

    # ── IVA incluido en el precio: base = total / (1 + tasa) ─────────────
    # Regla de la localizacion para lineas cuyos impuestos son todos
    # porcentuales e incluidos en el precio (metodo de la maquina fiscal): la
    # base se redondea por si sola y el impuesto es el total redondeado menos
    # la base. El nucleo hace lo contrario (redondea el impuesto y ajusta la
    # base). La usan los apuntes de la factura
    # (`account.move.line._price_included_split`) y las lineas de orden de
    # venta y compra (`_round_base_lines_tax_details`), para que la orden y su
    # factura den la misma base e impuesto (ticket 16962).
    def _l10n_ve_is_simple_price_included(self):
        """True si todos estos impuestos son porcentuales, incluidos en el
        precio y sin afectar la base de los siguientes."""
        return bool(self) and sum(self.mapped('amount')) > -100.0 and all(
            tax.amount_type == 'percent' and tax.price_include and not tax.include_base_amount
            for tax in self
        )

    def _l10n_ve_price_included_split(self, raw_included, currency):
        """(base, total con impuesto) redondeados en `currency` para un monto
        con estos impuestos incluidos."""
        total_rate = sum(self.mapped('amount')) / 100.0
        return currency.round(raw_included / (1 + total_rate)), currency.round(raw_included)

    def _l10n_ve_distribute_price_included_tax(self, tax_amount, currency):
        """Reparte `tax_amount` entre estos impuestos segun su porcentaje; el
        ultimo se lleva el resto para que la suma sea exacta."""
        total_rate = sum(self.mapped('amount'))
        amounts, left = [], tax_amount
        for index, tax in enumerate(self):
            if index == len(self) - 1:
                amounts.append(currency.round(left))
            else:
                amount = currency.round(tax_amount * tax.amount / total_rate) if total_rate else 0.0
                amounts.append(amount)
                left -= amount
        return amounts

    def _l10n_ve_foreign_amounts(self, price_unit, quantity, discount, currency,
                                 product=None, partner=None, is_refund=False):
        """(subtotal, total con impuestos) en la moneda alterna de una linea
        de factura, venta o compra, a partir de su precio alterno.

        Con impuestos pasa por compute_all, asi el subtotal es la base real
        (descuenta el impuesto si va incluido en el precio) redondeada a la
        moneda alterna. Sin impuestos es la multiplicacion directa."""
        price = price_unit * (1 - (discount or 0.0) / 100.0)
        if not self:
            amount = price * quantity
            return amount, amount
        res = self.compute_all(
            price, quantity=quantity, currency=currency,
            product=product, partner=partner, is_refund=is_refund,
        )
        return res["total_excluded"], res["total_included"]

    _PRICE_INCLUDED_ORDER_LINE_MODELS = ('sale.order.line', 'purchase.order.line')

    @api.model
    def _round_base_lines_tax_details(self, base_lines, company, tax_lines=None):
        super()._round_base_lines_tax_details(base_lines, company, tax_lines=tax_lines)
        doc_lines = [base_line for base_line in base_lines if self._l10n_ve_is_document_line(base_line)]
        for base_line in doc_lines:
            self._apply_price_included_line_split(base_line, company)
        # Con `tax_lines` los impuestos son los de los apuntes ya registrados
        # (o editados a mano): solo se convierte la base.
        self._apply_tax_on_company_base(doc_lines, company, convert_taxes=not tax_lines)

    @api.model
    def _l10n_ve_is_document_line(self, base_line):
        """Linea de venta, de compra o de factura en la moneda de su documento
        (no la copia en moneda alterna que arma la factura)."""
        record = base_line.get('record')
        if not isinstance(record, models.BaseModel) or base_line.get('_l10n_ve_foreign'):
            return False
        # La edicion de la conciliacion bancaria arma lineas con apuntes ya borrados.
        if not record.exists():
            return False
        if record._name == 'account.move.line':
            return record.move_id.is_invoice(include_receipts=True)
        return record._name in self._PRICE_INCLUDED_ORDER_LINE_MODELS

    @api.model
    def _apply_tax_on_company_base(self, base_lines, company, convert_taxes=True):
        """Unica regla de los importes en moneda de la compania de un documento
        en otra moneda (venta, compra y factura): la base de cada linea se
        convierte ya redondeada en la moneda del documento y el impuesto se
        calcula sobre esa base convertida. Con Global se redondea la suma de
        cada impuesto y la diferencia va a la linea de mayor base. Los
        impuestos incluidos en el precio los resuelve
        `_apply_price_included_line_split`."""
        cc = company.currency_id
        globally = company.tax_calculation_rounding_method == 'round_globally'
        fixed_in_company_currency = company.account_fiscal_country_id.code == 'VE'
        groups = {}
        for base_line in base_lines:
            record = base_line['record']
            tax_details = base_line['tax_details']
            taxes_data = tax_details['taxes_data']
            # La tasa de la factura: la de la linea puede estar desactualizada
            # mientras se recalcula.
            rate = record.move_id.invoice_currency_rate if record._name == 'account.move.line' else base_line['rate']
            if (
                base_line['currency_id'] == cc
                or not rate
                or base_line.get('manual_tax_amounts')
                or any(tax_data['is_reverse_charge'] or tax_data['tax'].price_include for tax_data in taxes_data)
            ):
                continue
            base = cc.round((
                tax_details['total_excluded_currency']
                + tax_details.get('delta_total_excluded_currency', 0.0)
            ) / rate)
            tax_details['total_excluded'] = base
            tax_details['delta_total_excluded'] = 0.0
            total = base
            chained = 0.0
            for tax_data in taxes_data:
                tax = tax_data['tax']
                tax_data['base_amount'] = cc.round(base + chained)
                if convert_taxes:
                    if tax.amount_type == 'percent':
                        amount = tax_data['base_amount'] * tax.amount / 100.0
                    elif tax.amount_type == 'fixed' and fixed_in_company_currency:
                        # A fixed tax is already in company currency (ticket
                        # #17379): it comes from the quantity, as in the entry
                        # (`account.move._l10n_ve_get_fixed_tax_amounts`). Going
                        # through the document currency loses cents.
                        sign = -1 if base_line['price_unit'] < 0.0 else 1
                        amount = sign * base_line['quantity'] * tax.amount
                    else:
                        amount = tax_data['tax_amount_currency'] / rate
                    tax_data['tax_amount'] = cc.round(amount)
                total += tax_data['tax_amount']
                if tax.include_base_amount:
                    chained += tax_data['tax_amount']
                if convert_taxes and globally and tax.amount_type == 'percent':
                    groups.setdefault(self._l10n_ve_tax_line_key(base_line, tax), []).append(
                        (tax_data['base_amount'], tax_data, tax_details))
            tax_details['total_included'] = cc.round(total)
        for items in groups.values():
            tax = items[0][1]['tax']
            expected = cc.round(sum(item[0] for item in items) * tax.amount / 100.0)
            delta = cc.round(expected - sum(item[1]['tax_amount'] for item in items))
            if not cc.is_zero(delta):
                _base, tax_data, tax_details = max(items, key=lambda item: abs(item[0]))
                tax_data['tax_amount'] = cc.round(tax_data['tax_amount'] + delta)
                tax_details['total_included'] = cc.round(tax_details['total_included'] + delta)

    @api.model
    def _l10n_ve_tax_line_key(self, base_line, tax):
        """Agrupacion del redondeo global: una por linea de impuesto de la
        factura (el nucleo las separa por analitica y por cuenta)."""
        rep_lines = tax.invoice_repartition_line_ids.filtered(lambda r: r.repartition_type == 'tax')
        analytic = tax.analytic or not all(rep_lines.mapped('use_in_tax_closing'))
        account = base_line.get('account_id')
        return (
            tax.id,
            str(base_line.get('analytic_distribution') or '') if analytic else '',
            account.id if account and not all(rep_lines.mapped('account_id')) else False,
        )

    @api.model
    def _apply_price_included_line_split(self, base_line, company):
        """Aplica la regla del IVA incluido a una linea de venta, compra o
        factura ya redondeada por el nucleo."""
        tax_details = base_line['tax_details']
        taxes_data = tax_details.get('taxes_data') or []
        if base_line.get('manual_tax_amounts') or not taxes_data or any(
            tax_data['is_reverse_charge'] for tax_data in taxes_data
        ):
            return
        taxes = self.browse([tax_data['tax'].id for tax_data in taxes_data])
        if not taxes._l10n_ve_is_simple_price_included():
            return
        # precio x cantidad sin redondeo previo, igual que
        # `account.move.line._price_included_split`: con "Por linea" el nucleo
        # entrega los `raw_*` ya redondeados en la moneda del documento.
        raw_document = (
            base_line['price_unit'] * base_line['quantity']
            * (1 - (base_line.get('discount') or 0.0) / 100.0)
        )
        record = base_line['record']
        rate = record.move_id.invoice_currency_rate if record._name == 'account.move.line' else base_line['rate']
        rate = rate or 1.0
        if base_line['currency_id'] == company.currency_id:
            rate = 1.0
        for suffix, currency, raw_included in (
            ('_currency', base_line['currency_id'], raw_document),
            ('', company.currency_id, raw_document / rate),
        ):
            base, included = taxes._l10n_ve_price_included_split(raw_included, currency)
            tax_details[f'total_excluded{suffix}'] = base
            tax_details[f'delta_total_excluded{suffix}'] = 0.0
            tax_details[f'total_included{suffix}'] = included
            amounts = taxes._l10n_ve_distribute_price_included_tax(included - base, currency)
            for tax_data, amount in zip(taxes_data, amounts):
                tax_data[f'base_amount{suffix}'] = base
                tax_data[f'tax_amount{suffix}'] = amount

    @api.model
    def _round_tax_details_base_lines(self, base_lines, company, mode='mixed'):
        if company.tax_calculation_rounding_method != 'round_globally' or len(base_lines) < 2:
            return super()._round_tax_details_base_lines(base_lines, company, mode=mode)
        lines_by_key = {}
        for base_line in base_lines:
            lines_by_key.setdefault(self._get_base_line_rounding_key(base_line), []).append(base_line)
        for lines in lines_by_key.values():
            super()._round_tax_details_base_lines(lines, company, mode=mode)

    # ── Global + impuestos incluidos en el precio ────────────────────────
    # Con `round_globally`, el núcleo compensa el centavo del redondeo global en
    # la línea de IVA. `_sync_tax_lines` reemplaza luego el IVA incluido por la
    # suma línea por línea, así que esa compensación se pierde y el total del
    # asiento queda 0,01 distinto de lo digitado. Se fija la base de cada línea
    # con IVA incluido a su valor individual, igual que
    # `account.move.line._price_included_split` ya hace con el saldo VEF, tanto en
    # la moneda del documento como en la alterna. Los saldos y el IVA en la moneda
    # de la compañía siguen saliendo de `_sync_tax_lines`, que calcula el impuesto
    # sobre los saldos VEF. Las demás líneas conservan lo que calcula el núcleo
    # (la diferencia de su grupo la reparte `_round_tax_details_base_lines`).
    @api.model
    def _prepare_tax_lines(self, base_lines, company, **kwargs):
        res = super()._prepare_tax_lines(base_lines, company, **kwargs)
        if company.tax_calculation_rounding_method == 'round_globally' and base_lines:
            self._apply_price_included_per_line(res, base_lines)
        return res

    @api.model
    def _apply_price_included_per_line(self, res, base_lines):
        """Deja cada línea con IVA incluido y el IVA incluido con su valor
        individual (ver el comentario de `_prepare_tax_lines`). Solo actúa en
        facturas con al menos una línea con impuestos porcentuales incluidos en
        el precio."""
        first_line = base_lines[0].get('record')
        if first_line is None or first_line._name != 'account.move.line':
            return
        move = first_line.move_id
        if not move.is_invoice(include_receipts=True):
            return
        product_lines = move.line_ids.filtered(lambda l: l.display_type == 'product')
        included_lines = product_lines.filtered(lambda l: l._price_included_split())
        if not included_lines:
            return
        sign = move.direction_sign
        tax_amount_by_tax = {}
        for base_line, to_update in res['base_lines_to_update']:
            line = base_line['record']
            if line.display_type != 'product':
                continue
            if line not in included_lines:
                # Las demás líneas conservan lo que calcula el núcleo: la diferencia de
                # redondeo de su grupo la reparte `_round_tax_details_base_lines`.
                continue
            currency = base_line['currency_id']
            raw = (
                base_line['price_unit'] * base_line['quantity']
                * (1 - (base_line.get('discount') or 0.0) / 100.0) * sign
            )
            taxes = line.tax_ids
            total_rate = sum(taxes.mapped('amount'))
            base = currency.round(raw / (1 + total_rate / 100.0))
            included = currency.round(raw)
            to_update['amount_currency'] = base
            if float_is_zero(total_rate, precision_digits=4):
                # Exento incluido en el precio (0 %): no hay impuesto que repartir.
                continue
            for tax in taxes:
                tax_amount_by_tax[tax.id] = tax_amount_by_tax.get(tax.id, 0.0) + currency.round(
                    (included - base) * tax.amount / total_rate
                )
        RepartitionLine = self.env['account.tax.repartition.line']

        def _set_tax_amount(repartition_value, target):
            repartition_line = (
                repartition_value if hasattr(repartition_value, 'tax_id')
                else RepartitionLine.browse(repartition_value)
            )
            if (
                repartition_line
                and repartition_line.repartition_type == 'tax'
                and repartition_line.tax_id.id in tax_amount_by_tax
            ):
                target['amount_currency'] = (
                    tax_amount_by_tax[repartition_line.tax_id.id] * repartition_line.factor_percent / 100.0
                )

        for vals in res['tax_lines_to_add']:
            _set_tax_amount(vals.get('tax_repartition_line_id'), vals)
        for vals, _key, to_update in res['tax_lines_to_update']:
            _set_tax_amount(vals.get('tax_repartition_line_id'), to_update)

    @api.model
    def _fix_foreign_summary_from_lines(self, foreign_res, record):
        """El alterno del widget se calculaba por separado con el motor del
        núcleo sobre `foreign_price`, mientras que los apuntes toman el alterno
        de `foreign_balance` (y, en una tercera moneda, el total agregado). Los
        apuntes son lo que se publica al libro: el widget los refleja."""
        if record._name != 'account.move' or not record.is_invoice(include_receipts=True):
            return
        if isinstance(record.id, api.NewId) or not record.foreign_currency_id:
            return
        fc, ds = record.foreign_currency_id, record.direction_sign
        products = record.line_ids.filtered(lambda l: l.display_type == 'product' and not l.tax_repartition_line_id)
        tax_lines = record.line_ids.filtered(lambda l: l.display_type == 'tax')
        if not products:
            return

        def value(lines):
            return fc.round(sum(l.foreign_debit - l.foreign_credit for l in lines) * ds)

        base, tax = value(products), value(tax_lines)
        foreign_res['base_amount_currency'] = base
        foreign_res['tax_amount_currency'] = tax
        foreign_res['total_amount_currency'] = fc.round(base + tax)
        running = base
        for subtotal in foreign_res.get('subtotals', []):
            subtotal_tax = 0.0
            for group in subtotal.get('tax_groups', []):
                group_lines = self._get_tax_group_product_lines(products, group)
                if group_lines:
                    group['base_amount_currency'] = group['display_base_amount_currency'] = value(group_lines)
                group['tax_amount_currency'] = value(
                    tax_lines.filtered(lambda l: l.tax_group_id.id == group.get('id'))
                )
                subtotal_tax += group['tax_amount_currency']
            subtotal['base_amount_currency'] = running
            subtotal['tax_amount_currency'] = fc.round(subtotal_tax)
            running = fc.round(running + subtotal_tax)
            subtotal['total_amount_currency'] = running

    @api.model
    def _l10n_ve_foreign_summary_from_document(self, foreign_res, res):
        """Documento en la moneda alterna: sus montos alternos son los del
        propio documento (el monto alterno de sus apuntes es su
        `amount_currency`)."""
        keys = ('base_amount_currency', 'tax_amount_currency')
        for key in (*keys, 'total_amount_currency'):
            foreign_res[key] = res[key]
        for foreign_subtotal, subtotal in zip(foreign_res.get('subtotals', []), res.get('subtotals', [])):
            for key in keys:
                foreign_subtotal[key] = subtotal[key]
            foreign_subtotal['total_amount_currency'] = (
                subtotal['base_amount_currency'] + subtotal['tax_amount_currency'])
            for foreign_group, group in zip(foreign_subtotal.get('tax_groups', []), subtotal.get('tax_groups', [])):
                for key in (*keys, 'display_base_amount_currency'):
                    foreign_group[key] = group[key]

    @api.model
    def _l10n_ve_converted_foreign_taxes(self, company, base_lines, foreign_lines, date):
        """IVA alterno por grupo que el asiento toma de la moneda de la compania.

        `account.move._sync_tax_lines` usa, por cada apunte de impuesto, el
        calculo alterno. Con redondeo por linea, si este da cero no genera linea
        y entonces convierte el impuesto de ese apunte en moneda de la compania.
        Con redondeo global la linea existe (el cero se conserva).
        """
        if company.tax_calculation_rounding_method == 'round_globally':
            return {}

        def totals(lines, field):
            amounts = {}
            for base_line in lines:
                tax_details = base_line.get('tax_details') or {}
                for tax_data in tax_details.get('taxes_data') or []:
                    key = self._l10n_ve_tax_line_key(base_line, tax_data['tax'])
                    amounts[key] = amounts.get(key, 0.0) + tax_data[field]
            return amounts

        fc, cc = company.foreign_currency_id, company.currency_id
        foreign = totals(foreign_lines, 'tax_amount_currency')
        converted = {}
        for key, amount in totals(base_lines, 'tax_amount').items():
            if fc.is_zero(foreign.get(key, 0.0)):
                group_id = self.browse(key[0]).tax_group_id.id
                converted[group_id] = converted.get(group_id, 0.0) + cc._convert(amount, fc, company, date)
        return converted

    @api.model
    def _l10n_ve_foreign_summary_from_base_lines(
        self, foreign_res, res, record, company, base_lines, foreign_lines, date
    ):
        """Montos alternos de una orden, o de una factura sin guardar, armados
        como los de la factura guardada: la base se suma linea por linea (sin repartir el centavo del
        redondeo global), no hay impuesto alterno donde el documento no tiene
        impuesto y, en una tercera moneda, el total es la conversion del total
        del documento (`account.move._distribute_foreign_pt_residual`)."""
        fc = company.foreign_currency_id
        lines = [
            (
                set(line['tax_ids'].flatten_taxes_hierarchy().tax_group_id.ids),
                line['tax_details']['total_excluded_currency'],
            )
            for line in foreign_lines
        ]
        base_total = fc.round(sum(base for _groups, base in lines))
        converted = self._l10n_ve_converted_foreign_taxes(company, base_lines, foreign_lines, date)
        groups = []
        for foreign_subtotal, subtotal in zip(foreign_res.get('subtotals', []), res.get('subtotals', [])):
            for foreign_group, group in zip(foreign_subtotal.get('tax_groups', []), subtotal.get('tax_groups', [])):
                base = fc.round(sum(base for ids, base in lines if foreign_group['id'] in ids))
                foreign_group['base_amount_currency'] = foreign_group['display_base_amount_currency'] = base
                if not group['tax_amount_currency'] and not group['tax_amount']:
                    foreign_group['tax_amount_currency'] = 0.0
                else:
                    foreign_group['tax_amount_currency'] = fc.round(
                        foreign_group['tax_amount_currency'] + converted.get(foreign_group['id'], 0.0))
                groups.append(foreign_group)
        tax_total = fc.round(sum(group['tax_amount_currency'] for group in groups))
        if record.currency_id != company.currency_id and lines:
            difference = fc.round(record.currency_id._convert(
                res['total_amount_currency'], fc, company, date
            ) - base_total - tax_total)
            if not fc.is_zero(difference):
                # Como en la factura: al apunte (base o impuesto) de mayor monto.
                largest_ids, largest_base = max(lines, key=lambda line: abs(line[1]))
                largest_tax = max(groups, key=lambda g: abs(g['tax_amount_currency']), default=None)
                if largest_tax and abs(largest_tax['tax_amount_currency']) > abs(largest_base):
                    largest_tax['tax_amount_currency'] = fc.round(largest_tax['tax_amount_currency'] + difference)
                    tax_total = fc.round(tax_total + difference)
                else:
                    for group in groups:
                        if group['id'] in largest_ids:
                            group['base_amount_currency'] = group['display_base_amount_currency'] = fc.round(
                                group['base_amount_currency'] + difference)
                    base_total = fc.round(base_total + difference)
        running = base_total
        for subtotal in foreign_res.get('subtotals', []):
            subtotal_tax = fc.round(sum(g['tax_amount_currency'] for g in subtotal.get('tax_groups', [])))
            subtotal['base_amount_currency'] = running
            subtotal['tax_amount_currency'] = subtotal_tax
            running = fc.round(running + subtotal_tax)
            subtotal['total_amount_currency'] = running
        foreign_res['base_amount_currency'] = base_total
        foreign_res['tax_amount_currency'] = tax_total
        foreign_res['total_amount_currency'] = fc.round(base_total + tax_total)

    @api.model
    def _get_tax_totals_summary(
        self, base_lines, currency, company, cash_rounding=None
    ):
        res = super()._get_tax_totals_summary(
            base_lines, currency, company, cash_rounding
        )

        # `company` es un parámetro EXPLÍCITO de este método -- se usa
        # acá y en el resto del método en vez de `self.env.company`
        # (la compañía ACTIVA del entorno, que puede no coincidir: un
        # cron, un usuario multi-compañía, o cualquier llamador que
        # arme este summary explícitamente `with_company(otra_compañía)`,
        # como hace `l10n_ve_exchange_difference._create_exchange_difference_note`
        # al crear sus notas). El `or self.env.company` es solo un
        # fallback defensivo por si algún llamador legado pasara
        # `company=False`; en el camino normal `company` siempre viene
        # seteado por el núcleo (`account.tax._get_tax_totals_summary`
        # lo exige como posicional, no `Optional`).
        company = company or self.env.company
        ves_currency = company.currency_id

        # `base_lines` es el documento REAL para el que se está armando
        # este summary -- se intenta derivar `record` de ahí PRIMERO.
        # `active_model`/`active_id` del contexto son AMBIENTE de la UI
        # (el registro que el usuario tenía abierto cuando se disparó
        # este cómputo, no necesariamente el que se está calculando
        # ahora): un wizard de pago en lote, o un recompute encadenado
        # de otro documento distinto, pueden dejar un `active_id` ajeno
        # en el contexto mientras `base_lines` sigue apuntando al
        # documento correcto -- si el contexto ganara, TODAS las
        # facturas de ese lote heredarían la tasa/moneda de una sola.
        record = False
        if base_lines:
            try:
                first_line = base_lines[0].get('record')
                if first_line and isinstance(first_line, models.Model):
                    if hasattr(first_line, 'move_id'):
                        record = first_line.move_id
                    elif hasattr(first_line, 'order_id'):
                        record = first_line.order_id
                    else:
                        record = first_line
            except Exception as e:
                _logger.warning("Error deduciendo el record al generar summary tax base %s", e)

        if not record:
            active_model = self.env.context.get('active_model')
            active_id = self.env.context.get('active_id')
            if active_model and active_id:
                if isinstance(active_id, api.NewId):
                    active_id = active_id.origin
                if active_id:
                    record = self.env[active_model].browse(active_id)

        if not record:
            return res

        self._fix_tax_amount_for_round_per_line(res, record, company)

        currency_id = company.currency_id or False
        foreign_currency_id = company.foreign_currency_id or False
        company_rate = 1.0
        has_discount= False
        if record._name == "account.move" and record.move_type in ("out_invoice", "in_invoice", "out_refund", "in_refund"):
            company_rate = record.company_currency_rate
            currency_id = record.currency_id
            foreign_currency_id =record.foreign_currency_id
            has_discount = any(
                line.discount > 0
                for line in record.invoice_line_ids
            )
        else: 
            if hasattr(record, 'company_id'):
                currency_id = record.company_id.currency_id
            else:
                currency_id = company.currency_id
            foreign_currency_id = company.foreign_currency_id

        # FIXME: Evaluar escenarios en los que hay descuentos.
        res_without_discount = res.copy()
        #? QUESTION do i need to put the amount without discount? 
        #total amount discount 
        formatted_total_discount = 0.0
        formatted_total_discount_ves = 0.0
        if has_discount:
            exchange_rate = company_rate
            total_discount_amount = sum([
                (line.get("price_unit", 0.0) * line.get("quantity", 0.0) * line.get("discount", 0.0) / 100)
                for line in base_lines
            ])
            total_discount_amount_ves = total_discount_amount * exchange_rate
            formatted_total_discount = formatLang(
                env=self.env,
                value=total_discount_amount,
                currency_obj=currency_id
            )
            #discount only en VEF
            formatted_total_discount_ves = formatLang(
                env=self.env,
                value=total_discount_amount_ves,
                currency_obj=ves_currency
            )
        foreign_lines = []
        if record._name == 'account.move':
            foreign_lines, _foreign_tax_lines = record._get_rounded_foreign_base_and_tax_lines()
        elif record._name in ('sale.order','purchase.order'):
            company_id = (record.company_id or company)
            foreign_lines = [
                line._prepare_foreign_base_line_for_taxes_computation()
                for line in record.order_line
                if hasattr(line, '_prepare_foreign_base_line_for_taxes_computation')
            ]
            for base_line in foreign_lines:
                base_line['_l10n_ve_foreign'] = True

            self._add_tax_details_in_base_lines(foreign_lines, company_id)
            self._round_base_lines_tax_details(foreign_lines, company_id)
        # Sin asiento todavia (orden, o factura en el formulario sin guardar):
        # el alterno se arma como quedara al guardar.
        is_order = record._name in ('sale.order', 'purchase.order')
        is_unsaved_invoice = (
            record._name == 'account.move'
            and isinstance(record.id, api.NewId)
            and record.is_invoice(include_receipts=True)
        )
        # Igual que el asiento: el IVA incluido alterno solo se separa linea por
        # linea con redondeo global (`_prepare_tax_lines`).
        if (is_order or is_unsaved_invoice) and company.tax_calculation_rounding_method == 'round_globally':
            for base_line in foreign_lines:
                self._apply_price_included_line_split(base_line, company)
        foreign_res = super()._get_tax_totals_summary(
            foreign_lines,
            foreign_currency_id,
            company,
            cash_rounding
        )
        self._fix_foreign_summary_from_lines(foreign_res, record)
        if (is_order or is_unsaved_invoice) and company.foreign_currency_id:
            if record.currency_id == company.foreign_currency_id:
                self._l10n_ve_foreign_summary_from_document(foreign_res, res)
            else:
                date = (
                    (
                        ('foreign_rate_date' in record._fields and record.foreign_rate_date)
                        or fields.Date.context_today(record, record.date_order)
                    )
                    if is_order
                    else record.invoice_date or fields.Date.context_today(record)
                )
                self._l10n_ve_foreign_summary_from_base_lines(
                    foreign_res, res, record, company, base_lines, foreign_lines, date)
        #amounts in foreign currency
        res['foreign_currency_id'] = foreign_res['currency_id']
        res['ves_currency_id'] = company.currency_id.id
        res['base_amount_foreign_currency'] = foreign_res['base_amount_currency']
        res['tax_amount_foreign_currency'] = foreign_res['tax_amount_currency']
        res['total_amount_foreign_currency'] = foreign_res['total_amount_currency']
        #discount amount 
        res['formatted_total_discount'] = formatted_total_discount
        res['formatted_total_discount_ves'] = formatted_total_discount_ves
        # Moneda Base
        res['formatted_base_amount_currency'] = formatLang(
            env=self.env,
            value=res.get('base_amount_currency', 0.0),
            currency_obj=currency_id
        )
        res['formatted_tax_amount_currency'] = formatLang(
            env=self.env,
            value=res.get('tax_amount_currency', 0.0),
            currency_obj=currency_id
        )
        res['formatted_total_amount_currency'] = formatLang(
            env=self.env,
            value=res.get('total_amount_currency', 0.0),
            currency_obj=currency_id
        )

        #only VES amounts
        res['formatted_base_amount_currency_ves'] = formatLang(
            env=self.env,
            value=res.get('base_amount', 0.0),
            currency_obj=ves_currency
        )
        res['formatted_tax_amount_currency_ves'] = formatLang(
            env=self.env,
            value=res.get('tax_amount', 0.0),
            currency_obj=ves_currency
        )
        # No se lee `record.amount_total_signed`: es un campo almacenado que se
        # calcula en `_compute_amount`, y en un borrador `_compute_amount` lee
        # `tax_totals`. Si esos montos estaban pendientes de recalcular, leerlos
        # desde aqui (dentro del calculo de `tax_totals`, que queda protegido)
        # dispara `_compute_amount` en reentrada, que lee `tax_totals` vacio y
        # deja `amount_residual` en 0 (el borrador pasa a "pagado"). El total
        # asentado se obtiene directo de los balances de las lineas, que es lo
        # mismo que `amount_total_signed` sin pasar por el calculo de montos.
        if record._name == 'account.move':
            total_ves = abs(sum(
                record.line_ids.filtered(
                    lambda line: line.display_type in (
                        'product', 'tax', 'rounding',
                        'non_deductible_tax', 'non_deductible_product',
                        'non_deductible_product_total',
                    )
                ).mapped('balance')
            ))
        else:
            total_ves = abs(res.get('total_amount', 0.0))
        res['formatted_total_amount_currency_ves'] = formatLang(
            env=self.env,
            value=total_ves,
            currency_obj=ves_currency
        )
    
        # Foraneos
        res['formatted_base_amount_foreign_currency'] = formatLang(
            env=self.env,
            value=res.get('base_amount_foreign_currency', 0.0),
            currency_obj=foreign_currency_id
        )
        res['formatted_tax_amount_foreign_currency'] = formatLang(
            env=self.env,
            value=res.get('tax_amount_foreign_currency', 0.0),
            currency_obj=foreign_currency_id
        )
        res['formatted_total_amount_foreign_currency'] = formatLang(
            env=self.env,
            value=res.get('total_amount_foreign_currency', 0.0),
            currency_obj=foreign_currency_id
        )

        for res_subtotal, foreign_subtotal in zip(res.get("subtotals", []), foreign_res.get("subtotals", [])):
            res_subtotal["tax_amount_foreign_currency"] = foreign_subtotal.get("tax_amount_currency", 0.0)
            res_subtotal["base_amount_foreign_currency"] = foreign_subtotal.get("base_amount_currency", 0.0)
            res_subtotal["total_amount_foreign_currency"] = foreign_subtotal.get("total_amount_currency", 0.0)

            #Foraneo
            res_subtotal['formatted_base_amount_foreign_currency'] = formatLang(
                env=self.env,
                value=res_subtotal.get('base_amount_foreign_currency', 0.0),
                currency_obj=foreign_currency_id
            )
            res_subtotal['formatted_tax_amount_foreign_currency'] = formatLang(
                env=self.env,
                value=res_subtotal.get('tax_amount_foreign_currency', 0.0),
                currency_obj=foreign_currency_id
            )
            res_subtotal['formatted_total_amount_foreign_currency'] = formatLang(
                env=self.env,
                value=res_subtotal.get('total_amount_foreign_currency', 0.0),
                currency_obj=foreign_currency_id
            )
            #ONLY VES
            res_subtotal['formatted_base_amount_currency_ves'] = formatLang(
                env=self.env,
                value=res_subtotal.get('base_amount', 0.0),
                currency_obj=ves_currency
            )
            res_subtotal['formatted_tax_amount_currency_ves'] = formatLang(
                env=self.env,
                value=res_subtotal.get('tax_amount', 0.0),
                currency_obj=ves_currency
            )
            res_subtotal['formatted_total_amount_currency_ves'] = formatLang(
                env=self.env,
                value=res_subtotal.get('total_amount', 0.0),
                currency_obj=ves_currency
            )
            #Base sistema
            res_subtotal['formatted_base_amount_currency'] = formatLang(
                env=self.env,
                value=res_subtotal.get('base_amount_currency', 0.0),
                currency_obj=currency_id
            )
            res_subtotal['formatted_tax_amount_currency'] = formatLang(
                env=self.env,
                value=res_subtotal.get('tax_amount_currency', 0.0),
                currency_obj=currency_id
            )
            res_subtotal['formatted_total_amount_currency'] = formatLang(
                env=self.env,
                value=res_subtotal.get('total_amount_currency', 0.0),
                currency_obj=currency_id
            )

            #Amount discount
            for res_tax_group, foreign_tax_group in zip(res_subtotal.get("tax_groups", []), foreign_subtotal.get("tax_groups", [])):
                res_tax_group["tax_amount_foreign_currency"] = foreign_tax_group.get("tax_amount_currency", 0.0)
                res_tax_group["base_amount_foreign_currency"] = foreign_tax_group.get("base_amount_currency", 0.0)
                res_tax_group["display_base_amount_foreign_currency"] = foreign_tax_group.get("display_base_amount_currency", 0.0)
                # Moneda base
                res_tax_group['formatted_base_amount_currency'] = formatLang(
                    env=self.env,
                    value=res_tax_group.get('base_amount_currency', 0.0),
                    currency_obj=currency_id
                )
                res_tax_group['formatted_tax_amount_currency'] = formatLang(
                    env=self.env,
                    value=res_tax_group.get('tax_amount_currency', 0.0),
                    currency_obj=currency_id
                )
                # Display
                res_tax_group['formatted_display_base_amount_currency'] = formatLang(
                    env=self.env,
                    value=res_tax_group.get('display_base_amount_currency', 0.0),
                    currency_obj=currency_id
                )
                #ONLY VES
                res_tax_group['formatted_base_amount_currency_ves'] = formatLang(
                    env=self.env,
                    value=res_tax_group.get('base_amount', 0.0),
                    currency_obj=ves_currency
                )
                res_tax_group['formatted_tax_amount_currency_ves'] = formatLang(
                    env=self.env,
                    value=res_tax_group.get('tax_amount', 0.0),
                    currency_obj=ves_currency
                )
                res_tax_group['formatted_total_amount_currency_ves'] = formatLang(
                    env=self.env,
                    value=res_tax_group.get('total_amount', 0.0),
                    currency_obj=ves_currency
                )
                # Foranea
                res_tax_group['formatted_base_amount_foreign_currency'] = formatLang(
                    env=self.env,
                    value=res_tax_group.get('base_amount_foreign_currency', 0.0),
                    currency_obj=foreign_currency_id
                )
                res_tax_group['formatted_tax_amount_foreign_currency'] = formatLang(
                    env=self.env,
                    value=res_tax_group.get('tax_amount_foreign_currency', 0.0),
                    currency_obj=foreign_currency_id
                )
                res_tax_group['formatted_display_base_amount_foreign_currency'] = formatLang(
                    env=self.env,
                    value=res_tax_group.get('display_base_amount_foreign_currency', 0.0),
                    currency_obj=foreign_currency_id
                )
        return res
    
    @api.model
    def _prepare_base_line_for_taxes_computation(self, record, **kwargs):
        """The discount of an invoice line is its effective discount, so a
        module that discounts through a field of its own only extends
        `_get_effective_discount_percent()`."""
        res = super()._prepare_base_line_for_taxes_computation(record, **kwargs)
        if record and not isinstance(record, dict) and record._name == "account.move.line":
            res["discount"] = record._get_effective_discount_percent()
        return res

    # ------------------------------------------------------------------
    # Fixed taxes: the amount is always expressed in the company currency
    # ------------------------------------------------------------------

    def _eval_tax_amount_fixed_amount(self, batch, raw_base, evaluation_context):
        # EXTENDS 'account'
        amount = super()._eval_tax_amount_fixed_amount(batch, raw_base, evaluation_context)
        if self.amount_type != "fixed" or amount is None:
            return amount
        return amount * self.env.context.get("l10n_ve_fixed_tax_rate", 1.0)

    @api.model
    def _add_tax_details_in_base_line(self, base_line, company, rounding_method=None):
        # EXTENDS 'account'
        # Core reads the amount of a fixed tax as expressed in the currency of
        # the base line. Here it is always in the company currency, so it is
        # converted with the rate of the document (ticket #17379).
        if company.account_fiscal_country_id.code != "VE":
            return super()._add_tax_details_in_base_line(base_line, company, rounding_method=rounding_method)

        if base_line["currency_id"] == company.currency_id:
            rate = 1.0
        else:
            # Alternate currency base lines give the rate explicitly, because
            # their 'rate' is not relative to the company currency.
            rate = (
                base_line.get("l10n_ve_fixed_tax_rate")
                or self.env.context.get("l10n_ve_fixed_tax_rate")
                or base_line["rate"]
            )
        taxes = base_line["tax_ids"]
        base_line["tax_ids"] = taxes.with_context(l10n_ve_fixed_tax_rate=rate)
        try:
            return super()._add_tax_details_in_base_line(base_line, company, rounding_method=rounding_method)
        finally:
            base_line["tax_ids"] = taxes

    @api.model
    def _l10n_ve_get_foreign_fixed_tax_rate(self, company, currency, rate, date):
        """Units of alternate currency per unit of company currency, used to
        express a fixed tax in the alternate currency.

        :param company:  The company of the document.
        :param currency: The currency of the document.
        :param rate:     Units of `currency` per unit of company currency.
        :param date:     The date of the alternate rate of the document.
        """
        foreign_currency = company.foreign_currency_id
        if not foreign_currency:
            return 1.0
        if currency == foreign_currency:
            # The document rate, which may have been set by hand.
            return rate or 1.0
        # Same conversion as the alternate price of the line.
        return company.currency_id._convert(
            1.0, foreign_currency, company, date or fields.Date.context_today(self), round=False
        )

    @api.model
    def _prepare_foreign_base_line_for_taxes_computation(self, record, **kwargs):
        """ Convert any representation of a business object ('record') into a base line being a python
        dictionary that will be used to use the generic helpers for the taxes computation.

        The whole method is designed to ease the conversion from a business record.
        For example, when passing either account.move.line, either sale.order.line or purchase.order.line,
        providing explicitely a 'product_id' in kwargs is not necessary since all those records already have
        an `product_id` field.

        :param record:  A representation of a business object a.k.a a record or a dictionary.
        :param kwargs:  The extra values to override some values that will be taken from the record.
        :return:        A dictionary representing a base line.
        """
        def load(field, fallback, from_base_line=False):
            return self._get_base_line_field_value_from_record(record, field, kwargs, fallback, from_base_line=from_base_line)

        # Sale and purchase order lines: `currency_id` and `rate` come with the
        # values of the order currency.
        order = getattr(record, 'order_id', None)
        if order and 'l10n_ve_fixed_tax_rate' not in kwargs:
            kwargs['l10n_ve_fixed_tax_rate'] = self._l10n_ve_get_foreign_fixed_tax_rate(
                order.company_id,
                kwargs.get('currency_id') or order.currency_id,
                kwargs.get('rate'),
                ('foreign_rate_date' in order._fields and order.foreign_rate_date)
                or (order.date_order and fields.Date.context_today(order, order.date_order)),
            )

        currency = (
            load('foreign_currency_id', None)
            or self.env.company.foreign_currency_id)
        base_line = {
            **kwargs,
            'record': record,
            'id': load('id', 0),

            # Basic fields:
            'product_id': load('product_id', self.env['product.product']),
            'product_uom_id': load('product_uom_id', self.env['uom.uom']),
            'tax_ids': load('tax_ids', self.env['account.tax']),
            'price_unit': load('price_unit', 0.0),
            'quantity': load('quantity', 0.0),
            'discount': load('discount', 0.0),
            'currency_id': currency,
            'deferred_start_date': self._get_base_line_field_value_from_record(record, 'deferred_start_date', kwargs, False),
            'deferred_end_date': self._get_base_line_field_value_from_record(record, 'deferred_end_date', kwargs, False),

            # The special_mode for the taxes computation:
            'special_mode': load('special_mode', False, from_base_line=True),

            # A special typing of base line for some custom behavior:
            'special_type': load('special_type', False, from_base_line=True),

            # All computation are managing the foreign currency and the local one.
            'rate': load('rate', 1.0),

            # For all computation that are inferring a base amount in order to reach a total you know in advance, you have to force some
            # base/tax amounts for the computation (E.g. down payment, combo products, global discounts etc).
            'manual_tax_amounts': load('manual_tax_amounts', None, from_base_line=True),
            'manual_total_excluded_currency': load('manual_total_excluded_currency', None, from_base_line=True),
            # Add a function allowing to filter out some taxes during the evaluation. Those taxes can't be removed from the base_line
            'filter_tax_function': load('filter_tax_function', None, from_base_line=True),
            'manual_total_excluded' : load('manual_total_excluded', None, from_base_line=True),
            # ===== Accounting stuff =====
            'sign': load('sign', 1.0),
            'is_refund': load('is_refund', False),
            'tax_tag_invert': load('tax_tag_invert', False),
            'partner_id': load('partner_id', self.env['res.partner']),
            'account_id': load('account_id', self.env['account.account']),
            'analytic_distribution': load('analytic_distribution', None),
        }

        # --- Lógica extra inspirada en la función base ---
        extra_tax_data = self._import_base_line_extra_tax_data(base_line, load('extra_tax_data', {}) or {})
        base_line.update({
            'computation_key': load('computation_key', extra_tax_data.get('computation_key'), from_base_line=True),
            'manual_tax_amounts': load('manual_tax_amounts', extra_tax_data.get('manual_tax_amounts'), from_base_line=True),
        })
        if 'price_unit' in extra_tax_data:
            base_line['price_unit'] = extra_tax_data['price_unit']

        # Propagar valores personalizados del record si es dict
        if record and isinstance(record, dict):
            for k, v in record.items():
                if k.startswith('_') and k not in base_line:
                    base_line[k] = v

        manual_fields = (
            'manual_total_excluded',
            'manual_total_excluded_currency',
            'manual_total_included',
            'manual_total_included_currency',
        )
        for field in manual_fields:
            base_line.setdefault(field, None)
        return base_line
