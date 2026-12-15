import { describe, expect, test } from "@odoo/hoot";
import { roundPrecision } from "@web/core/utils/numbers";
import { PosOrder } from "@point_of_sale/app/models/pos_order";
import { PosPayment } from "@point_of_sale/app/models/pos_payment";
import "@l10n_ve_pos/overrides/models/payment_model";
import "@l10n_ve_pos_igtf/app/overrides/models/order_model";
import "@l10n_ve_pos_igtf/app/overrides/models/payment_model";
import { makeCurrency } from "@l10n_ve_pos/../tests/unit/utils";

/**
 * Change of a sale with IGTF (task 89994). The change is what the customer
 * hands over minus the invoice minus the IGTF that the handed amount
 * generates, so the line of the change that the screen preloads settles the
 * order (no remaining IGTF) in any currency. The preload of a line in a foreign
 * currency is the core's (odoo/odoo@942f41fdd4 getRemainingDueCurrency, which
 * starts from totalDue), completed by this module. Rate 258,69 Bs/$, IGTF 3 %,
 * invoice of 11.043,20 Bs ($42,69).
 */

const RATE = 258.69;
const TOTAL = 11043.2;
const round = (value) => roundPrecision(value, 0.01);
const USD = { ...makeCurrency(0.01), id: 2 };
const descriptor = (name) => Object.getOwnPropertyDescriptor(PosOrder.prototype, name).get;

function makeOrder(total = TOTAL, extra = {}) {
    const proto = PosOrder.prototype;
    const order = {
        to_invoice: true,
        igtf_amount: 0,
        totalDue: total,
        priceIncl: total,
        orderIsRounded: false,
        appliedRounding: 0,
        shouldRoundChange: false,
        currency: { ...makeCurrency(0.01), id: 1, decimal_places: 2 },
        config: { igtf_percentage: 3 },
        payment_ids: [],
        get amountPaid() {
            return round(this.payment_ids.reduce((sum, payment) => sum + payment.amount, 0));
        },
        get_paymentlines() {
            return this.payment_ids;
        },
        get_total_without_igtf: () => total,
        roundLocalMoney: round,
        roundForeignMoney: round,
        localToForeign: (value) => round(value / RATE),
        get_foreign_total_with_tax: () => round(total / RATE),
        _convertOrderAmount: (value) => round(value / RATE),
        _convertForeignOrderAmount: (value) => round(value * RATE),
        shouldRound: () => false,
        convertAmountToCurrency: (value) => round(value / RATE),
        getDefaultAmountDueToPayIn: proto.getDefaultAmountDueToPayIn,
        getRemainingDueCurrency: proto.getRemainingDueCurrency,
        ...extra,
    };
    for (const name of [
        "_igtfRoundLocal",
        "_igtfToForeign",
        "_igtfBaseState",
        "_igtfRefundShare",
        "_igtfApplyRefundShare",
        "update_igtf",
        "compute_igtf_amount",
        "get_foreign_total_with_igtf",
    ]) {
        order[name] = proto[name];
    }
    Object.defineProperty(order, "remainingDue", { get: descriptor("remainingDue") });
    Object.defineProperty(order, "change", { get: descriptor("change") });
    return order;
}

function newLine(order, { igtf, foreign }) {
    const proto = PosPayment.prototype;
    const payment = {
        pos_order_id: order,
        amount: 0,
        foreign_amount: 0,
        amount_currency: 0,
        igtf_amount: 0,
        foreign_igtf_amount: 0,
        appliesIgtf: igtf,
        usesAlternateEngine: foreign,
        currency: foreign ? USD : order.currency,
        isDone: () => true,
        getAmount() {
            return this.amount;
        },
    };
    for (const name of [
        "set_include_igtf",
        "set_igtf_amount",
        "set_foreign_igtf_amount",
        "set_foreign_amount",
        "_localToPaymentCurrency",
        "_paymentCurrencyToLocal",
        "_stampForeignAmount",
        "_recomputeForeignFromLocal",
        "_igtfShownDue",
        "_igtfPanelTotal",
        "_igtfCompare",
        "_igtfGenerates",
    ]) {
        payment[name] = proto[name];
    }
    return payment;
}

/**
 * What the payment screen does when a method is pressed: the new line takes
 * the default amount (the remaining due, or the change when nothing is due),
 * the cashier may type an amount in the currency of the line, and the IGTF is
 * computed again.
 */
function addLine(order, { currency, typed, igtf = currency === "USD" }) {
    const foreign = currency === "USD";
    const line = newLine(order, { igtf, foreign });
    const preload = order.getDefaultAmountDueToPayIn({}, line.currency);
    order.payment_ids.push(line);
    if (foreign) {
        line.set_foreign_amount(typed ?? preload);
    } else {
        line.amount = typed ?? preload;
    }
    order.update_igtf();
    return line;
}

function expectSettled(order, { igtf, change }) {
    expect(order.remainingDue).toBe(0);
    expect(order.igtf_amount).toBe(igtf);
    expect(order.amountPaid).toBe(round(order.totalDue + igtf));
    expect(order.change).toBe(change);
}

describe("l10n_ve_pos_igtf: vuelto de una venta con IGTF (tarea 89994)", () => {
    test("pago exacto en USD: la base y el IGTF son dos líneas y no hay vuelto", () => {
        const order = makeOrder();
        const base = addLine(order, { currency: "USD" });
        expect(base.amount).toBe(TOTAL);
        expect(order.remainingDue).toBe(331.3);
        const igtf = addLine(order, { currency: "USD" });
        expect(igtf.amount).toBe(331.3);
        expectSettled(order, { igtf: 331.3, change: 0 });
    });

    test("USD con vuelto en USD: la línea de vuelto es el cambio alterno, no el pago menos la factura", () => {
        const order = makeOrder();
        const paid = addLine(order, { currency: "USD", typed: 53 });
        expect(paid.amount).toBe(13710.57);
        expect(order.change).toBe(-2336.07);
        const change = addLine(order, { currency: "USD" });
        expect(change.amount).toBe(-2336.07);
        expect(round(-change.amount / RATE)).toBe(9.03);
        expectSettled(order, { igtf: 331.3, change: 0 });
    });

    test("USD con vuelto en Bs: el vuelto en Bs es lo entregado menos factura e IGTF", () => {
        const order = makeOrder();
        addLine(order, { currency: "USD", typed: 53 });
        const change = addLine(order, { currency: "VEF", igtf: false });
        expect(change.amount).toBe(-2336.07);
        expectSettled(order, { igtf: 331.3, change: 0 });
    });

    test("pago mixto Bs + USD con vuelto: el IGTF es solo de la base que cubre el USD", () => {
        const order = makeOrder();
        addLine(order, { currency: "VEF", typed: 5000, igtf: false });
        addLine(order, { currency: "USD", typed: 40 });
        expect(order.igtf_amount).toBe(181.3);
        expect(order.change).toBe(-4123.1);
        const change = addLine(order, { currency: "USD" });
        expect(change.amount).toBe(-4123.1);
        expectSettled(order, { igtf: 181.3, change: 0 });
    });

    test("venta sin IGTF: el vuelto es lo entregado menos la factura", () => {
        const order = makeOrder();
        addLine(order, { currency: "VEF", typed: 12000, igtf: false });
        expect(order.igtf_amount).toBe(0);
        const change = addLine(order, { currency: "VEF", igtf: false });
        expect(change.amount).toBe(-956.8);
        expectSettled(order, { igtf: 0, change: 0 });
    });

    test("el vuelto precargado sigue a un pago que ya trae el IGTF de una línea anterior", () => {
        const order = makeOrder();
        addLine(order, { currency: "USD" });
        addLine(order, { currency: "VEF", typed: 1000, igtf: false });
        expect(order.igtf_amount).toBe(331.3);
        expect(order.change).toBe(-668.7);
        const change = addLine(order, { currency: "VEF", igtf: false });
        expect(change.amount).toBe(-668.7);
        expectSettled(order, { igtf: 331.3, change: 0 });
    });

    test("reembolso: devuelve la factura y su IGTF, y el pago exacto no deja restante ni vuelto", () => {
        const order = makeOrder(-TOTAL, {
            isRefund: true,
            lines: [{ priceIncl: -TOTAL, refunded_orderline_id: { order_id: { id: 7 } } }],
            refund_igtf_data: {
                7: { id: 7, amount_total: TOTAL, igtf_amount: 331.3, bi_igtf: TOTAL, foreign_igtf_amount: 1.28 },
            },
        });
        order.update_igtf();
        expect(order.remainingDue).toBe(-11374.5);
        const line = addLine(order, { currency: "USD" });
        expect(line.amount).toBe(-11374.5);
        expect(order.igtf_amount).toBe(-331.3);
        expect(order.remainingDue).toBe(0);
        expect(order.change).toBe(0);
        expect(order.amountPaid).toBe(round(order.totalDue + order.igtf_amount));
    });
});
