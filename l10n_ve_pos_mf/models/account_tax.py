# -*- coding: utf-8 -*-
from odoo import api, models
from odoo.tools import float_round

# Decimales con que la MF redondea la base de cada unidad cuando el precio trae
# el IVA incluido (confirmado en papel: MF 735 a 748, ticket 17390).
# KEEP IN SYNC WITH: static/src/unit_amounts/mf_unit_amounts.js y
# l10n_ve_account_mf/models/account_move.py :: MF_UNIT_BASE_DIGITS
MF_UNIT_BASE_DIGITS = 4
# Clave de la línea base y marca en `extra_tax_data` (`pos.order.line` y
# `account.move.line`) de una línea que se valora como la MF.
MF_UNIT_BASE_KEY = "mf_unit_base"


class AccountTaxInherit(models.Model):
    _inherit = "account.tax"

    @api.model
    def _load_pos_data_fields(self, config):
        fields_list = list(super()._load_pos_data_fields(config))
        if "fiscal_code" not in fields_list:
            fields_list.append("fiscal_code")
        return fields_list

    # ---- IVA incluido como la máquina fiscal (ticket 17390) ----

    @api.model
    def _add_tax_details_in_base_lines(self, base_lines, company):
        self._mf_set_unit_amounts(base_lines, company)
        return super()._add_tax_details_in_base_lines(base_lines, company)

    @api.model
    def _mf_set_unit_amounts(self, base_lines, company):
        """Fija en las líneas base de una orden del PdV la base y el IVA que
        imprime la MF, como montos fijos del core (`manual_tax_amounts`).

        Solo actúa si todas las líneas traen `MF_UNIT_BASE_KEY` (ver
        `pos.order.line._mf_unit_base_mode`). Si la orden no tiene IVA incluido,
        o tiene algo que la MF no imprime como un ítem, no cambia nada.

        KEEP IN SYNC WITH: static/src/unit_amounts/mf_unit_amounts.js :: mfSetUnitAmounts
        """
        if not base_lines or not all(line.get(MF_UNIT_BASE_KEY) for line in base_lines):
            return
        amounts = self._mf_compute_unit_amounts(base_lines, company.currency_id)
        for base_line, (base, vat) in zip(base_lines, amounts or []):
            base_line["manual_total_excluded_currency"] = base
            base_line["manual_total_excluded"] = base
            base_line["manual_tax_amounts"] = {
                str(tax.id): {
                    "base_amount_currency": base,
                    "base_amount": base,
                    "tax_amount_currency": vat,
                    "tax_amount": vat,
                }
                for tax in base_line["tax_ids"]
            }

    @api.model
    def _mf_compute_unit_amounts(self, base_lines, currency):
        """[(base, IVA)] de cada línea base, o None si no aplica.

        La misma regla que `l10n_ve_account_mf` (`_mf_compute_unit_groups`),
        confirmada en papel:

        - la MF recibe el unitario neto de descuento a 2 decimales;
        - con IVA incluido le quita el IVA a cada unidad y redondea esa base a 4
          decimales: 4,25 al 8 % son 3,9352, y 1.000 unidades 3.935,20 + 314,82
          = 4.250,02, no 4.250,00 (MF 747);
        - la base (incluido) o el IVA (excluido) de cada alícuota se redondea una
          vez; el total es la suma exacta redondeada una vez, y el IVA incluido
          sale por diferencia.

        Los montos se reparten en céntimos entre alícuotas y líneas
        (`_mf_round_to_total`), así que las líneas suman el total de la orden.
        """
        entries_by_tax = {}
        for index, base_line in enumerate(base_lines):
            tax = base_line["tax_ids"]
            if (
                len(tax) > 1
                or (tax and (tax.amount_type != "percent" or tax.include_base_amount))
                or base_line["currency_id"] != currency
                or base_line["price_unit"] < 0
                or base_line["special_mode"]
                or base_line["special_type"]
                or base_line["computation_key"]
                or base_line["manual_tax_amounts"]
                or base_line["manual_total_excluded_currency"] is not None
            ):
                return None
            rate = tax.amount / 100.0 if tax else 0.0
            included = bool(tax and tax.price_include and rate)
            quantity = base_line["quantity"]
            net = base_line["price_unit"] * (1 - base_line["discount"] / 100.0)
            if base_line[MF_UNIT_BASE_KEY] == "line":
                # Mínimo fiscal: la línea completa vale su monto (0,01).
                total = currency.round(net * quantity)
                base = float_round(total / (1 + rate), precision_digits=8) if included else total
            elif included:
                unit_base = float_round(
                    currency.round(net) / (1 + rate), precision_digits=MF_UNIT_BASE_DIGITS
                )
                base = float_round(unit_base * quantity, precision_digits=8)
                total = float_round(base * (1 + rate), precision_digits=8)
            else:
                base = total = float_round(currency.round(net) * quantity, precision_digits=6)
            entries_by_tax.setdefault((tax, rate, included), []).append((index, base, total))
        if not any(included for _tax, _rate, included in entries_by_tax):
            return None

        groups = []
        for (_tax, rate, included), entries in entries_by_tax.items():
            exact_base = float_round(sum(base for _i, base, _t in entries), precision_digits=8)
            if included:
                exact_total = float_round(sum(total for _i, _b, total in entries), precision_digits=8)
                fixed = currency.round(exact_base)
                free = exact_total - fixed
            else:
                fixed = currency.round(exact_base * rate)
                free = exact_base
            groups.append((rate, included, entries, fixed, free))
        fixed_total = sum(fixed for *_group, fixed, _free in groups)
        doc_total = currency.round(sum(fixed + free for *_group, fixed, free in groups))
        free_amounts = self._mf_round_to_total(
            [free for *_group, free in groups], currency.round(doc_total - fixed_total), currency
        )

        result = [(0.0, 0.0)] * len(base_lines)
        for (rate, included, entries, fixed, _free), free in zip(groups, free_amounts):
            base_total, vat_total = (fixed, free) if included else (free, fixed)
            bases = self._mf_round_to_total([base for _i, base, _t in entries], base_total, currency)
            vats = self._mf_round_to_total(
                [
                    total - base if included else base * rate
                    for (_i, _b, total), base in zip(entries, bases)
                ],
                vat_total,
                currency,
            )
            for (index, _base, _total), base, vat in zip(entries, bases, vats):
                result[index] = (base, vat)
        return result

    @api.model
    def _mf_round_to_total(self, values, total, currency):
        """Lleva a céntimos los montos exactos `values` para que sumen `total`:
        cada uno a su redondeo, y lo que falta o sobra, céntimo a céntimo, a los
        de mayor residuo.

        KEEP IN SYNC WITH: static/src/unit_amounts/mf_unit_amounts.js :: mfRoundToTotal
        """
        rounded = [currency.round(value) for value in values]
        steps = round((total - sum(rounded)) / currency.rounding) if values else 0
        if steps:
            direction = 1 if steps > 0 else -1
            order = sorted(
                range(len(values)),
                key=lambda i: (direction * (values[i] - rounded[i]), abs(values[i])),
                reverse=True,
            )
            for k in range(abs(steps)):
                i = order[k % len(order)]
                rounded[i] = currency.round(rounded[i] + direction * currency.rounding)
        return rounded

    # ---- La factura de la orden lleva esos mismos montos ----

    @api.model
    def _import_base_line_extra_tax_data(self, base_line, extra_tax_data):
        """El core solo importa los montos fijos de una línea con impuestos. Los
        de una línea sin impuestos de una orden valorada como la MF también
        cuentan: su parte del redondeo del documento."""
        results = super()._import_base_line_extra_tax_data(base_line, extra_tax_data)
        if (
            extra_tax_data
            and extra_tax_data.get(MF_UNIT_BASE_KEY)
            and "manual_total_excluded" in extra_tax_data
            and not base_line["tax_ids"]
            and base_line["currency_id"].id == extra_tax_data["currency_id"]
            and all(
                base_line["currency_id"].compare_amounts(base_line[name], extra_tax_data[name]) == 0
                for name in ("price_unit", "discount", "quantity")
            )
        ):
            for name in ("manual_total_excluded_currency", "manual_total_excluded"):
                results[name] = extra_tax_data[name]
        return results
