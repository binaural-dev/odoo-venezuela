/** @odoo-module **/

import { PosOrder } from "@point_of_sale/app/models/pos_order";
import { PosOrderline } from "@point_of_sale/app/models/pos_order_line";
import { OrderSummary } from "@point_of_sale/app/screens/product_screen/order_summary/order_summary";
import { formatMonetary } from "@web/views/fields/formatters";
import { patch } from "@web/core/utils/patch";

// Toda conversión caja <-> alterna de una nota de débito (líneas, totales y
// pagos) usa la tasa de la factura afectada en vez de la del día.
patch(PosOrder.prototype, {
    // Solo mientras no se cobre: después la línea ya está en la factura.
    get debitConceptLine() {
        const concept = this.config.debit_note_product_id;
        if (!this.debit_origin_order_id || this.finalized || !concept) {
            return null;
        }
        return this.lines.find((line) => line.product_id?.id === concept.id) || null;
    },

    // Se bloquea aquí: si el servidor la rechazara, la orden quedaría trabada en la cola.
    canBeValidated() {
        if (
            this.debit_origin_order_id &&
            this.lines.some((line) => line.qty <= 0 || line.price_unit <= 0)
        ) {
            return false;
        }
        return super.canBeValidated();
    },

    _debitRate() {
        const rate = Number(this.debit_rate);
        return this.debit_origin_order_id && rate > 0 ? rate : null;
    },

    _getPosConversionRate(fromCurrency, toCurrency) {
        const rate = this._debitRate();
        const foreignId = this._currencyId(this._getForeignCurrencyRecord());
        const mainId = this._currencyId(this._getMainCurrency());
        const fromId = this._currencyId(fromCurrency);
        const toId = this._currencyId(toCurrency);
        if (rate && fromId === mainId && toId === foreignId) {
            return rate;
        }
        if (rate && fromId === foreignId && toId === mainId) {
            return 1 / rate;
        }
        return super._getPosConversionRate(fromCurrency, toCurrency);
    },
});

patch(PosOrderline.prototype, {
    // La línea del concepto se muestra con el texto que escribió el cajero.
    get orderDisplayProductName() {
        const res = super.orderDisplayProductName;
        const concept = this.order_id?.config.debit_note_product_id;
        if (this.order_id?.debit_origin_order_id && this.product_id?.id === concept?.id) {
            return { ...res, name: this.getFullProductName() };
        }
        return res;
    },

    _refundOriginalRate() {
        return this.order_id?._debitRate() || super._refundOriginalRate();
    },
});

patch(OrderSummary.prototype, {
    getConversionRateForDisplay() {
        const rate = this.currentOrder?._debitRate();
        if (!rate) {
            return super.getConversionRateForDisplay();
        }
        const dp = this.pos.models["decimal.precision"].find((p) => p.name === "Tasa");
        return formatMonetary(rate < 1 ? 1 / rate : rate, {
            digits: [false, dp?.digits ?? 6],
            noSymbol: true,
        });
    },
});
