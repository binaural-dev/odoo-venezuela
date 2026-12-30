import { describe, expect, test } from "@odoo/hoot";
import { roundPrecision } from "@web/core/utils/numbers";
import { PosOrder } from "@point_of_sale/app/models/pos_order";
import { PosPayment } from "@point_of_sale/app/models/pos_payment";
import "@l10n_ve_pos_igtf/app/overrides/models/order_model";
import "@l10n_ve_pos_igtf/app/overrides/models/payment_model";
import { makeCurrency } from "@l10n_ve_pos/../tests/unit/utils";

/**
 * IGTF of a draft order opened again (task 90229, OBS-035). The server sends
 * its payments last first, and the IGTF depends on the order they were entered:
 * each line covers the base that the previous ones leave. Invoice of 5.400 Bs,
 * IGTF 3 %.
 */

const TOTAL = 5400;
const round = (value) => roundPrecision(value, 0.01);
const OWN = { configurable: true, writable: true };

function instance(model, values) {
    const record = Object.create(model.prototype);
    for (const [key, value] of Object.entries(values)) {
        Object.defineProperty(record, key, { ...OWN, value });
    }
    return record;
}

function makePayment(id, amount, appliesIgtf) {
    return instance(PosPayment, { id, amount, appliesIgtf, isDone: () => true });
}

function makeOrder(payments) {
    const order = instance(PosOrder, {
        to_invoice: true,
        isRefund: false,
        totalDue: TOTAL,
        priceIncl: TOTAL,
        amountPaid: round(payments.reduce((sum, payment) => sum + payment.amount, 0)),
        orderIsRounded: false,
        appliedRounding: 0,
        shouldRoundChange: false,
        currency: { ...makeCurrency(0.01), id: 1, decimal_places: 2 },
        config: { igtf_percentage: 3 },
        payment_ids: payments,
        roundLocalMoney: round,
        localToForeign: round,
        _getCompanyIgtfForPayment: () => null,
    });
    order.update_igtf();
    return order;
}

function expectOrder(order, { base, igtf }) {
    expect(order.bi_igtf).toBe(base);
    expect(order.igtf_amount).toBe(igtf);
    expect(order.remainingDue).toBe(0);
    expect(order.change).toBe(0);
}

describe("l10n_ve_pos_igtf: orden reabierta con varios pagos (tarea 90229)", () => {
    test("divisas y después el IGTF en bolívares: mismo IGTF y sin vuelto", () => {
        const zelle = () => makePayment(157, 5400, true);
        const card = () => makePayment(158, 162, false);
        expectOrder(makeOrder([zelle(), card()]), { base: 5400, igtf: 162 });
        expectOrder(makeOrder([card(), zelle()]), { base: 5400, igtf: 162 });
    });

    test("bolívares y después divisas: el IGTF es solo del resto", () => {
        const card = () => makePayment(10, 2400, false);
        const zelle = () => makePayment(11, 3090, true);
        expectOrder(makeOrder([card(), zelle()]), { base: 3000, igtf: 90 });
        expectOrder(makeOrder([zelle(), card()]), { base: 3000, igtf: 90 });
    });

    test("los pagos sin guardar van después de los guardados, en su orden", () => {
        const order = makeOrder([
            makePayment(158, 162, false),
            makePayment(157, 5000, true),
            makePayment("uuid-b", 200, false),
            makePayment("uuid-a", 200, false),
        ]);
        expect(order.get_paymentlines().map((line) => line.id)).toEqual([
            157,
            158,
            "uuid-b",
            "uuid-a",
        ]);
    });

    test("no altera la lista de pagos de la orden", () => {
        const payments = [makePayment(158, 162, false), makePayment(157, 5400, true)];
        makeOrder(payments);
        expect(payments.map((line) => line.id)).toEqual([158, 157]);
    });
});
