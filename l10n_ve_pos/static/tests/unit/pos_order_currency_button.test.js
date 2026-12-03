import { test, expect, describe } from "@odoo/hoot";
import { PosOrder } from "@point_of_sale/app/models/pos_order";
import "@l10n_ve_pos/overrides/models/pos_order";
import { makeCurrency } from "./utils";

// Monto de cada botón de moneda de la pantalla de pago (tarea 88750).
//
// Odoo 20 muestra, bajo cada método de pago con varias monedas, el total en
// cada una (`formatAmountInCurrency(totalDue, currency)`), y el core lo
// convierte con la tasa de res.currency cargada en la caja, que es la del día.
// En un reembolso de una venta de otro día el botón en dólares ofrecía el
// monto a la tasa de hoy, mientras el total alterno de la pantalla y la línea
// de pago en dólares usan la tasa de la venta original.
//
// Datos de la reproducción en la copia local: venta de 41.412 Bs a 925,5
// (44,75 $) reembolsada con la tasa del día en 932,5454 (44,41 $).

const TODAY_MULTIPLIER = 1 / 932.5454;
const EUR_PER_VEF = 1 / 1055.12;

const VEF = { ...makeCurrency(0.01), id: 2, convertToDefaultCurrency: (amount) => amount };
const USD = { ...makeCurrency(0.01), id: 1 };
const EUR = {
    ...makeCurrency(0.01),
    id: 3,
    convert: (amount) => EUR.round(amount * EUR_PER_VEF),
};

function makeOrderThis(props = {}) {
    const order = Object.create(PosOrder.prototype);
    for (const [key, value] of Object.entries(props)) {
        Object.defineProperty(order, key, { value, configurable: true, writable: true });
    }
    return order;
}

const config = {
    currency_id: VEF,
    foreign_currency_id: USD,
    foreign_inverse_rate: TODAY_MULTIPLIER,
    foreign_rate: 932.5454,
};

// Línea de reembolso como la deja l10n_ve_pos: su alterno ya sale de la tasa
// congelada de la venta original (_refundOriginalRate), en magnitud positiva.
function makeRefund() {
    return makeOrderThis({
        lines: [
            {
                refunded_orderline_id: { id: 192 },
                get_foreign_price_with_tax: () => 44.75,
            },
        ],
        totalDue: -41412,
        orderSign: -1,
        refund_foreign_rate: 0,
        currency: VEF,
        config,
    });
}

function makeSale() {
    return makeOrderThis({
        lines: [{ refunded_orderline_id: false, get_foreign_price_with_tax: () => 44.41 }],
        totalDue: 41412,
        orderSign: 1,
        refund_foreign_rate: 0,
        currency: VEF,
        config,
    });
}

describe("l10n_ve_pos monto de los botones de moneda de la pantalla de pago", () => {
    test("el botón en dólares de un reembolso usa la tasa de la venta original", () => {
        const order = makeRefund();
        expect(order.convertAmountToCurrency(order.totalDue, USD)).toBe(-44.75);
        expect(order.convertAmountToCurrency(order.totalDue, USD)).toBe(
            order.get_foreign_total_with_tax()
        );
    });

    test("con un pago original en dólares usa la tasa exacta de ese pago", () => {
        const order = makeRefund();
        order.refund_foreign_rate = 41412 / 44.8;
        expect(order.convertAmountToCurrency(order.totalDue, USD)).toBe(-44.8);
    });

    test("el botón en dólares de una venta usa la tasa de la caja", () => {
        const order = makeSale();
        expect(order.convertAmountToCurrency(order.totalDue, USD)).toBe(44.41);
    });

    test("el botón en euros sigue con la conversión del core", () => {
        const order = makeRefund();
        expect(order.convertAmountToCurrency(order.totalDue, EUR)).toBe(
            EUR.round(-41412 * EUR_PER_VEF)
        );
    });

    test("la moneda de la caja no se convierte", () => {
        const order = makeRefund();
        expect(order.convertAmountToCurrency(order.totalDue, VEF)).toBe(-41412);
    });

    test("en una caja en dólares el monto en dólares no se convierte", () => {
        const order = makeSale();
        order.currency = USD;
        expect(order.convertAmountToCurrency(116, USD)).toBe(116);
    });
});
