import { describe, expect, test } from "@odoo/hoot";
import { PosOrder } from "@point_of_sale/app/models/pos_order";
import "@l10n_ve_pos/overrides/models/pos_order";
import "@l10n_ve_pos_igtf/app/overrides/models/order_model";

// Tarea 88203: en una caja de otra moneda el IGTF de cada pago se calcula en
// Bs. (como la máquina fiscal). Ese cálculo lo define otro módulo
// (`_getCompanyIgtfForPayment`, binaural_pos_multicurrency); l10n_ve_pos_igtf
// solo lo consulta si existe. Mismo patrón que refund_igtf.test.js: prototipo
// REAL de PosOrder y defineProperty.

const round2 = (amount) => Math.round(amount * 100) / 100;

function makeOrderThis(props = {}) {
    const order = Object.create(PosOrder.prototype);
    for (const [key, value] of Object.entries(props)) {
        Object.defineProperty(order, key, { value, configurable: true, writable: true });
    }
    return order;
}

function makePayment(amount, { applyIgtf = true } = {}) {
    return {
        amount,
        uuid: `uuid-${amount}`,
        payment_method_id: { apply_igtf: applyIgtf },
        appliesIgtf: applyIgtf,
        include_igtf: false,
        igtf_amount: 0,
        foreign_igtf_amount: 0,
        company_igtf_amount: 0,
        set_include_igtf(value) {
            this.include_igtf = value;
        },
        set_igtf_amount(value) {
            this.igtf_amount = value;
        },
        set_foreign_igtf_amount(value) {
            this.foreign_igtf_amount = value;
        },
        set_company_igtf_amount(value) {
            this.company_igtf_amount = value;
        },
    };
}

// Venta facturada de `total` (en la moneda de la caja) con los pagos dados.
function makeSale({ total, payments, hook }) {
    const props = {
        payment_ids: payments,
        to_invoice: true,
        is_refund: false,
        totalDue: total,
        currency: { rounding: 0.01, decimal_places: 2, round: round2 },
        config: { igtf_percentage: 3 },
        localToForeign: (amount) => amount,
        igtf_amount: 0,
        bi_igtf: 0,
        foreign_igtf_amount: 0,
        foreign_bi_igtf: 0,
        company_igtf_amount: 0,
        refund_igtf_data: null,
    };
    if (hook) {
        props._getCompanyIgtfForPayment = hook;
    }
    return makeOrderThis(props);
}

describe("l10n_ve_pos_igtf: IGTF calculado en Bs. por el gancho", () => {
    test("con el gancho, el IGTF de la línea sale de él y se llena company_igtf_amount", () => {
        // Orden $ 237,63: la MF calcula 219.654,10 x 3 % = 6.589,62 Bs.
        const usd = makePayment(237.63);
        const order = makeSale({
            total: 237.63,
            payments: [usd],
            hook: () => ({ local: 7.13, company: 6589.62 }),
        });

        order.update_igtf();

        expect(usd.include_igtf).toBe(true);
        expect(usd.igtf_amount).toBe(7.13);
        expect(usd.company_igtf_amount).toBe(6589.62);
        expect(order.igtf_amount).toBe(7.13);
        expect(order.company_igtf_amount).toBe(6589.62);
    });

    test("el gancho recibe la línea, la línea excluida y su base", () => {
        const usd = makePayment(100);
        const calls = [];
        const order = makeSale({
            total: 100,
            payments: [usd],
            hook: (payment, excludeLine, base) => {
                calls.push([payment, excludeLine, base]);
                return { local: 3, company: 2772.9 };
            },
        });

        order._igtfBaseState(null);

        expect(calls.length).toBe(1);
        expect(calls[0][0]).toBe(usd);
        expect(calls[0][1]).toBe(null);
        expect(calls[0][2]).toBe(100);
    });

    test("_igtfLineAmount (total con IGTF tecleado) pasa la línea excluida al gancho", () => {
        const usd = makePayment(100);
        const calls = [];
        const order = makeSale({
            total: 100,
            payments: [usd],
            hook: (payment, excludeLine, base) => {
                calls.push([payment, excludeLine, base]);
                return { local: 3.01, company: 2780.12 };
            },
        });

        expect(order._igtfLineAmount(usd, 100, usd)).toBe(3.01);
        expect(order._igtfLineAmounts(usd, 100, usd).company).toBe(2780.12);

        expect(calls.length).toBe(2);
        expect(calls[0][0]).toBe(usd);
        expect(calls[0][1]).toBe(usd);
        expect(calls[0][2]).toBe(100);
    });

    test("sin el gancho, _igtfLineAmounts es el 3 % en la caja y 0 en Bs.", () => {
        const usd = makePayment(100);
        const order = makeSale({ total: 100, payments: [usd] });

        expect(order._igtfLineAmounts(usd, 100, usd)).toEqual({ local: 3, company: 0 });
        expect(order._igtfLineAmount(usd, 100)).toBe(3);
    });

    test("«TOTAL a Pagar con IGTF» usa el gancho sin línea (factura completa)", () => {
        // En una caja USD el IGTF de la factura completa sale de los Bs.: puede
        // diferir en un céntimo del 3 % en la caja ($ 10,50 → 0,32 en la caja,
        // 0,31 desde los Bs.).
        const calls = [];
        const order = makeSale({
            total: 10.5,
            payments: [],
            hook: (payment, excludeLine, base) => {
                calls.push([payment, excludeLine, base]);
                return { local: 0.31, company: 291.17 };
            },
        });

        // Lado foráneo con conversiones de prueba (1:1), sin l10n_ve_pos.
        for (const [key, value] of Object.entries({
            get_foreign_total_with_tax: () => 10.5,
            _convertOrderAmount: (amount) => amount,
            roundForeignMoney: round2,
        })) {
            Object.defineProperty(order, key, { value, configurable: true, writable: true });
        }

        expect(order.get_total_with_igtf()).toBe(10.81);
        expect(order.get_foreign_total_with_igtf()).toBe(10.81);
        expect(calls.length > 0).toBe(true);
        expect(calls[0][0]).toBe(null);
        expect(calls[0][1]).toBe(null);
        expect(calls[0][2]).toBe(10.5);
    });

    test("sin el gancho, «TOTAL a Pagar con IGTF» es el 3 % de siempre", () => {
        const order = makeSale({ total: 100, payments: [] });

        expect(order.get_total_with_igtf()).toBe(103);
    });

    test("varios pagos con IGTF suman local y Bs. de cada línea", () => {
        const a = makePayment(60);
        const b = makePayment(40);
        const byUuid = {
            [a.uuid]: { local: 1.8, company: 1663.74 },
            [b.uuid]: { local: 1.2, company: 1109.16 },
        };
        const order = makeSale({
            total: 100,
            payments: [a, b],
            hook: (payment) => byUuid[payment.uuid],
        });

        order.update_igtf();

        expect(order.igtf_amount).toBe(3);
        expect(order.company_igtf_amount).toBe(2772.9);
        expect(a.company_igtf_amount).toBe(1663.74);
        expect(b.company_igtf_amount).toBe(1109.16);
    });

    test("sin el gancho el IGTF es el de siempre y company_igtf_amount queda en 0", () => {
        const usd = makePayment(100);
        const order = makeSale({ total: 100, payments: [usd] });

        order.update_igtf();

        expect(usd.igtf_amount).toBe(3);
        expect(usd.company_igtf_amount).toBe(0);
        expect(order.igtf_amount).toBe(3);
        expect(order.company_igtf_amount).toBe(0);
    });

    test("si el gancho devuelve null (caja en Bs.) se calcula como siempre", () => {
        const usd = makePayment(100);
        const order = makeSale({ total: 100, payments: [usd], hook: () => null });

        order.update_igtf();

        expect(usd.igtf_amount).toBe(3);
        expect(usd.company_igtf_amount).toBe(0);
        expect(order.company_igtf_amount).toBe(0);
    });

    test("un pago sin apply_igtf no consulta el gancho ni lleva IGTF en Bs.", () => {
        const bs = makePayment(100, { applyIgtf: false });
        let called = false;
        const order = makeSale({
            total: 100,
            payments: [bs],
            hook: () => {
                called = true;
                return { local: 3, company: 2772.9 };
            },
        });

        order.update_igtf();

        expect(called).toBe(false);
        expect(bs.include_igtf).toBe(false);
        expect(order.company_igtf_amount).toBe(0);
    });
});
