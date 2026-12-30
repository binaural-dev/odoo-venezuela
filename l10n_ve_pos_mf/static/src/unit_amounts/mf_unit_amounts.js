/** @odoo-module **/

import { roundDecimals, roundPrecision } from "@web/core/utils/numbers";

/**
 * Montos de una orden con IVA incluido como los imprime la máquina fiscal
 * (ticket 17390). Regla confirmada en papel (MF 735 a 748):
 *
 * - la MF recibe el unitario neto de descuento a 2 decimales;
 * - con IVA incluido le quita el IVA a cada unidad y redondea esa base a 4
 *   decimales: 4,25 al 8 % son 3,9352, y 1.000 unidades 3.935,20 + 314,82 =
 *   4.250,02, no 4.250,00 (MF 747);
 * - la base (incluido) o el IVA (excluido) de cada alícuota se redondea una
 *   vez; el total es la suma exacta redondeada una vez, y el IVA incluido sale
 *   por diferencia.
 *
 * KEEP IN SYNC WITH: models/account_tax.py
 */

// Decimales con que la MF redondea la base de cada unidad.
export const MF_UNIT_BASE_DIGITS = 4;
// Clave de la línea base y marca en `extra_tax_data` de la línea de la orden.
export const MF_UNIT_BASE_KEY = "mf_unit_base";

const sum = (values) => values.reduce((total, value) => total + value, 0);

/**
 * Lleva a céntimos los montos exactos `values` para que sumen `total`: cada uno
 * a su redondeo, y lo que falta o sobra, céntimo a céntimo, a los de mayor
 * residuo.
 *
 * KEEP IN SYNC WITH: models/account_tax.py :: _mf_round_to_total
 */
export function mfRoundToTotal(values, total, rounding) {
    const rounded = values.map((value) => roundPrecision(value, rounding));
    const steps = values.length ? Math.round((total - sum(rounded)) / rounding) : 0;
    if (steps) {
        const direction = steps > 0 ? 1 : -1;
        const residual = values.map((value, i) => direction * (value - rounded[i]));
        const order = values
            .map((_value, i) => i)
            .sort((a, b) => residual[b] - residual[a] || Math.abs(values[b]) - Math.abs(values[a]));
        for (let k = 0; k < Math.abs(steps); k++) {
            const i = order[k % order.length];
            rounded[i] = roundPrecision(rounded[i] + direction * rounding, rounding);
        }
    }
    return rounded;
}

/**
 * `[{ base, vat }]` de cada línea base, o null si la orden no tiene IVA incluido
 * o tiene algo que la MF no imprime como un ítem.
 *
 * KEEP IN SYNC WITH: models/account_tax.py :: _mf_compute_unit_amounts
 */
export function mfComputeUnitAmounts(baseLines, currency) {
    const rounding = currency.rounding;
    const round = (value) => roundPrecision(value, rounding);
    const groups = new Map();
    for (const [index, baseLine] of baseLines.entries()) {
        const taxes = baseLine.tax_ids || [];
        const tax = taxes[0];
        if (
            taxes.length > 1 ||
            (tax && (tax.amount_type !== "percent" || tax.include_base_amount)) ||
            baseLine.currency_id?.id !== currency.id ||
            baseLine.price_unit < 0 ||
            baseLine.special_mode ||
            baseLine.special_type ||
            baseLine.computation_key ||
            baseLine.manual_tax_amounts ||
            baseLine.manual_total_excluded_currency !== null
        ) {
            return null;
        }
        const rate = tax ? tax.amount / 100 : 0;
        const included = Boolean(tax && tax.price_include && rate);
        const quantity = baseLine.quantity;
        const net = baseLine.price_unit * (1 - baseLine.discount / 100);
        let base, total;
        if (baseLine[MF_UNIT_BASE_KEY] === "line") {
            // Mínimo fiscal: la línea completa vale su monto (0,01).
            total = round(net * quantity);
            base = included ? roundDecimals(total / (1 + rate), 8) : total;
        } else if (included) {
            const unitBase = roundDecimals(round(net) / (1 + rate), MF_UNIT_BASE_DIGITS);
            base = roundDecimals(unitBase * quantity, 8);
            total = roundDecimals(base * (1 + rate), 8);
        } else {
            base = total = roundDecimals(round(net) * quantity, 6);
        }
        const key = tax ? tax.id : false;
        if (!groups.has(key)) {
            groups.set(key, { rate, included, entries: [] });
        }
        groups.get(key).entries.push({ index, base, total });
    }
    const allGroups = [...groups.values()];
    if (!allGroups.some((group) => group.included)) {
        return null;
    }

    for (const group of allGroups) {
        const exactBase = roundDecimals(sum(group.entries.map((entry) => entry.base)), 8);
        if (group.included) {
            const exactTotal = roundDecimals(sum(group.entries.map((entry) => entry.total)), 8);
            group.fixed = round(exactBase);
            group.free = exactTotal - group.fixed;
        } else {
            group.fixed = round(exactBase * group.rate);
            group.free = exactBase;
        }
    }
    const fixedTotal = sum(allGroups.map((group) => group.fixed));
    const docTotal = round(sum(allGroups.map((group) => group.fixed + group.free)));
    const freeAmounts = mfRoundToTotal(
        allGroups.map((group) => group.free),
        round(docTotal - fixedTotal),
        rounding
    );

    const result = new Array(baseLines.length);
    allGroups.forEach((group, i) => {
        const { rate, included, entries, fixed } = group;
        const [baseTotal, vatTotal] = included ? [fixed, freeAmounts[i]] : [freeAmounts[i], fixed];
        const bases = mfRoundToTotal(
            entries.map((entry) => entry.base),
            baseTotal,
            rounding
        );
        const vats = mfRoundToTotal(
            entries.map((entry, j) => (included ? entry.total - bases[j] : bases[j] * rate)),
            vatTotal,
            rounding
        );
        entries.forEach((entry, j) => {
            result[entry.index] = { base: bases[j], vat: vats[j] };
        });
    });
    return result;
}

/**
 * Fija en las líneas base la base y el IVA que imprime la MF, como montos fijos
 * del core. Solo si todas las líneas traen `MF_UNIT_BASE_KEY`.
 *
 * KEEP IN SYNC WITH: models/account_tax.py :: _mf_set_unit_amounts
 */
export function mfSetUnitAmounts(baseLines, company) {
    if (!baseLines.length || !baseLines.every((line) => line[MF_UNIT_BASE_KEY])) {
        return;
    }
    const amounts = mfComputeUnitAmounts(baseLines, company.currency_id);
    if (!amounts) {
        return;
    }
    baseLines.forEach((baseLine, index) => {
        const { base, vat } = amounts[index];
        baseLine.manual_total_excluded_currency = base;
        baseLine.manual_total_excluded = base;
        baseLine.manual_tax_amounts = Object.fromEntries(
            (baseLine.tax_ids || []).map((tax) => [
                String(tax.id),
                {
                    base_amount_currency: base,
                    base_amount: base,
                    tax_amount_currency: vat,
                    tax_amount: vat,
                },
            ])
        );
    });
}
