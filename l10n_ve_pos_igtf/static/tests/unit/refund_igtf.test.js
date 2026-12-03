import { describe, expect, test } from "@odoo/hoot";
import { allowTranslations } from "@web/../tests/web_test_helpers";
import { PosOrder } from "@point_of_sale/app/models/pos_order";
import OrderPaymentValidation from "@point_of_sale/app/utils/order_payment_validation";
import "@l10n_ve_pos/overrides/models/pos_order";
import "@l10n_ve_pos_igtf/app/overrides/models/order_model";
import "@l10n_ve_pos_igtf/app/overrides/order_payment_validation";

// Tareas 88206 y 88207: un reembolso devuelve el IGTF COBRADO en la orden
// original, sin importar con qué métodos se reembolse. El backend entrega los
// datos (get_refund_igtf) y el modelo los fija con order.setRefundIgtfData([...]);
// aquí se llama directamente, sin RPC.
//
// Mismo patrón que pos_order_refund_sign.test.js: prototipo REAL de PosOrder y
// defineProperty (el prototipo tiene getters sin setter). Moneda local y
// foránea 1:1 para mantener los montos redondos.

const round2 = (amount) => Math.round(amount * 100) / 100;

// Moneda local de prueba (2 decimales), con lo que usan los helpers IGTF.
function makeCurrency() {
    return { rounding: 0.01, decimal_places: 2, round: round2 };
}

function makeOrderThis(props = {}) {
    const order = Object.create(PosOrder.prototype);
    for (const [key, value] of Object.entries(props)) {
        Object.defineProperty(order, key, { value, configurable: true, writable: true });
    }
    return order;
}

// Línea de pago mínima con lo que usa update_igtf().
function makePayment(amount, { applyIgtf = false } = {}) {
    return {
        amount,
        payment_method_id: { apply_igtf: applyIgtf },
        include_igtf: false,
        igtf_amount: 0,
        foreign_igtf_amount: 0,
        set_include_igtf(value) {
            this.include_igtf = value;
        },
        set_igtf_amount(value) {
            this.igtf_amount = value;
        },
        set_foreign_igtf_amount(value) {
            this.foreign_igtf_amount = value;
        },
        company_igtf_amount: 0,
        set_company_igtf_amount(value) {
            this.company_igtf_amount = value;
        },
    };
}

// Línea devuelta de la orden original `originalId`; `total` es la magnitud.
// En un reembolso real el total de la línea es NEGATIVO.
function makeRefundLine(total, originalId = 1) {
    return {
        refunded_orderline_id: { order_id: { id: originalId } },
        priceIncl: -total,
        prices: { total_included: -total },
        get_price_with_tax: () => -total,
    };
}

// Reembolso de `lines` con los pagos dados. totalDue = suma de las líneas
// (negativa), salvo que se pase `totalDue` (cambio con productos nuevos).
function makeRefund({
    lines,
    payments = [],
    toInvoice = true,
    totalDue = null,
    convertOrderAmount = (amount) => amount,
}) {
    const total = totalDue ?? round2(lines.reduce((sum, line) => sum + line.priceIncl, 0));
    const order = makeOrderThis({
        lines,
        payment_ids: payments,
        to_invoice: toInvoice,
        is_refund: true,
        // En la pantalla de pago la orden está en borrador: sin `state`, el
        // getter `finalized` del core (state !== "draft") la daría por validada
        // y update_igtf() no recalcularía tras el primer cálculo.
        state: "draft",
        orderSign: -1,
        totalDue: total,
        priceIncl: total,
        orderIsRounded: false,
        shouldRoundChange: false,
        appliedRounding: 0,
        currency: makeCurrency(),
        config: { igtf_percentage: 3 },
        localToForeign: (amount) => amount,
        // Conversión de los pagos del reembolso (tasa de la venta original).
        _convertOrderAmount: convertOrderAmount,
        igtf_amount: 0,
        bi_igtf: 0,
        foreign_igtf_amount: 0,
        foreign_bi_igtf: 0,
        refund_igtf_data: null,
    });
    Object.defineProperty(order, "amountPaid", {
        configurable: true,
        get: () => round2(order.payment_ids.reduce((sum, p) => sum + p.amount, 0)),
    });
    return order;
}

// Registro de get_refund_igtf: todo positivo (el backend devuelve abs).
function igtfRecord(overrides = {}) {
    return {
        id: 1,
        amount_total: 0,
        igtf_amount: 0,
        bi_igtf: 0,
        refunded_amount_total: 0,
        refunded_igtf_amount: 0,
        refunded_bi_igtf: 0,
        ...overrides,
    };
}

describe("l10n_ve_pos_igtf: el reembolso devuelve el IGTF cobrado", () => {
    test("88207: Efectivo Bs. primero y Efectivo $ después devuelven 2,12 exactos", () => {
        // Venta: Efectivo $ 70,50 con IGTF 2,12 saldado con Efectivo Bs.
        const bs = makePayment(-2.12, { applyIgtf: false });
        const usd = makePayment(-70.5, { applyIgtf: true });
        const order = makeRefund({ lines: [makeRefundLine(70.5)], payments: [bs, usd] });

        order.setRefundIgtfData([
            igtfRecord({ amount_total: 70.5, igtf_amount: 2.12, bi_igtf: 70.5 }),
        ]);

        // Antes el Efectivo Bs. consumía base y salía 2,05 (+ cambio foráneo).
        expect(order.igtf_amount).toBe(-2.12);
        expect(order.bi_igtf).toBe(-70.5);
        const lineIgtf = round2(
            [bs, usd].reduce((sum, p) => sum + (p.include_igtf ? p.igtf_amount : 0), 0)
        );
        expect(lineIgtf).toBe(-2.12);
        // Pagando -72,62 no hay vuelto ni restante.
        expect(order.change).toBe(0);
        expect(order.remainingDue).toBe(0);
    });

    test("88206: solo método sin apply_igtf, precarga base + IGTF (-12,31)", () => {
        const order = makeRefund({ lines: [makeRefundLine(11.95)] });
        order.setRefundIgtfData([
            igtfRecord({ amount_total: 11.95, igtf_amount: 0.36, bi_igtf: 11.95 }),
        ]);

        // Sin líneas todavía: el IGTF ya está fijado y entra en el restante.
        expect(order.igtf_amount).toBe(-0.36);
        expect(order.remainingDue).toBe(-12.31);

        // Se agrega la línea precargada con un método sin apply_igtf.
        const bs = makePayment(-12.31, { applyIgtf: false });
        order.payment_ids = [bs];
        order.update_igtf();

        expect(bs.include_igtf).toBe(true);
        expect(bs.igtf_amount).toBe(-0.36);
        expect(order.igtf_amount).toBe(-0.36);
        expect(order.change).toBe(0);
    });

    test("escenario 2-B: original sin IGTF reembolsada con Efectivo $ no genera IGTF", () => {
        const usd = makePayment(-50, { applyIgtf: true });
        const order = makeRefund({ lines: [makeRefundLine(50)], payments: [usd] });

        order.setRefundIgtfData([igtfRecord({ amount_total: 50 })]);

        expect(order.igtf_amount).toBe(0);
        expect(order.bi_igtf).toBe(0);
        expect(usd.include_igtf).toBe(false);
        expect(usd.igtf_amount).toBe(0);
    });

    test("escenario 3: orden mixta devuelve solo el IGTF de los $ cobrados con IGTF", () => {
        // Total 100: 40 con IGTF (1,20) y 60 en Bs. Reembolso todo en $.
        const usd = makePayment(-101.2, { applyIgtf: true });
        const order = makeRefund({ lines: [makeRefundLine(100)], payments: [usd] });

        order.setRefundIgtfData([
            igtfRecord({ amount_total: 100, igtf_amount: 1.2, bi_igtf: 40 }),
        ]);

        // El cálculo anterior daba -3,00 (3% de los 100).
        expect(order.igtf_amount).toBe(-1.2);
        expect(order.bi_igtf).toBe(-40);
        expect(usd.include_igtf).toBe(true);
        expect(usd.igtf_amount).toBe(-1.2);
    });

    test("parcial: 1 de 3 líneas iguales (27,61 con IGTF 0,60 sobre base 20) devuelve 0,20", () => {
        const oneThird = 27.61 / 3;
        const order = makeRefund({ lines: [makeRefundLine(oneThird)] });

        order.setRefundIgtfData([
            igtfRecord({ amount_total: 27.61, igtf_amount: 0.6, bi_igtf: 20 }),
        ]);

        // Prorrateo por monto: ratio = devuelto / total original.
        expect(order.igtf_amount).toBe(-0.2);
        expect(order.bi_igtf).toBe(-6.67);
    });

    test("último parcial: toma exactamente el resto del IGTF pendiente", () => {
        // Ya reembolsado: 2 de 3 líneas, IGTF 0,40 (base 13,33, total 18,41).
        const order = makeRefund({ lines: [makeRefundLine(9.2)] });

        order.setRefundIgtfData([
            igtfRecord({
                amount_total: 27.61,
                igtf_amount: 0.6,
                bi_igtf: 20,
                refunded_amount_total: 18.41,
                refunded_igtf_amount: 0.4,
                refunded_bi_igtf: 13.33,
            }),
        ]);

        // Agota la orden: el resto exacto, sin deriva de redondeo.
        expect(order.igtf_amount).toBe(-0.2);
        expect(order.bi_igtf).toBe(-6.67);
    });

    test("sin datos (refund_igtf_data null) se mantiene el cálculo anterior", () => {
        // Sin conexión: 3% de la base cubierta por la línea con apply_igtf.
        const usd = makePayment(-100, { applyIgtf: true });
        const order = makeRefund({ lines: [makeRefundLine(100)], payments: [usd] });
        expect(order.refund_igtf_data).toBe(null);

        order.update_igtf();

        expect(order.igtf_amount).toBe(-3);
        expect(order.bi_igtf).toBe(-100);
        expect(usd.include_igtf).toBe(true);
        expect(usd.igtf_amount).toBe(-3);
    });
});

describe("l10n_ve_pos_igtf: casos de borde del reembolso", () => {
    test("una sola original: líneas con refunded_orderline_id crudo siguen contando", () => {
        // La relación no está resuelta (solo el id crudo): igual se prorratea.
        const line = {
            raw: { refunded_orderline_id: 5 },
            priceIncl: -9.2,
            prices: { total_included: -9.2 },
        };
        const order = makeRefund({ lines: [line] });

        order.setRefundIgtfData([
            igtfRecord({ amount_total: 27.61, igtf_amount: 0.6, bi_igtf: 20 }),
        ]);

        // 9,20 / 27,61 de 0,60 = 0,20 (sin la línea contada saldría 0).
        expect(order.igtf_amount).toBe(-0.2);
    });

    test("get_total_with_igtf() en reembolso es total + IGTF fijo", () => {
        const order = makeRefund({ lines: [makeRefundLine(11.95)] });
        order.setRefundIgtfData([
            igtfRecord({ amount_total: 11.95, igtf_amount: 0.36, bi_igtf: 11.95 }),
        ]);
        expect(order.get_total_with_igtf()).toBe(-12.31);

        const mixed = makeRefund({ lines: [makeRefundLine(100)] });
        mixed.setRefundIgtfData([
            igtfRecord({ amount_total: 100, igtf_amount: 1.2, bi_igtf: 40 }),
        ]);
        // No -103,00 (3% del total).
        expect(mixed.get_total_with_igtf()).toBe(-101.2);
    });

    test("cambio con total neto positivo: sin target, cálculo de siempre", () => {
        // Se devuelve 50 pero se llevan productos nuevos por 80: neto +30.
        const usd = makePayment(30, { applyIgtf: true });
        const order = makeRefund({
            lines: [makeRefundLine(50)],
            payments: [usd],
            totalDue: 30,
        });

        order.setRefundIgtfData([
            igtfRecord({ amount_total: 50, igtf_amount: 1.5, bi_igtf: 50 }),
        ]);

        expect(order._getRefundIgtfTarget()).toBe(null);
        // 3% de la base cubierta por el pago (30), no el IGTF de la original.
        expect(order.igtf_amount).toBe(0.9);
        expect(usd.igtf_amount).toBe(0.9);
    });
});

describe("l10n_ve_pos_igtf: reparto del IGTF y datos faltantes", () => {
    test("todo el IGTF va a la línea de mayor monto que lo supera", () => {
        // 88207 con dos líneas Bs. (sin apply_igtf): la primera, de -2,12, queda
        // entera como IGTF y no puede llevarlo.
        const bs1 = makePayment(-2.12);
        const bs2 = makePayment(-70.5);
        const order = makeRefund({ lines: [makeRefundLine(70.5)], payments: [bs1, bs2] });

        order.setRefundIgtfData([
            igtfRecord({ amount_total: 70.5, igtf_amount: 2.12, bi_igtf: 70.5 }),
        ]);

        expect(bs1.include_igtf).toBe(false);
        expect(bs1.igtf_amount).toBe(0);
        expect(bs2.include_igtf).toBe(true);
        expect(bs2.igtf_amount).toBe(-2.12);
    });

    test("prefiere la primera línea apply_igtf que supera el IGTF", () => {
        const bs = makePayment(-70.5);
        const usd = makePayment(-10, { applyIgtf: true });
        const order = makeRefund({ lines: [makeRefundLine(70.5)], payments: [bs, usd] });

        order.setRefundIgtfData([
            igtfRecord({ amount_total: 70.5, igtf_amount: 2.12, bi_igtf: 70.5 }),
        ]);

        expect(usd.igtf_amount).toBe(-2.12);
        expect(bs.include_igtf).toBe(false);
    });

    test("si ninguna línea lo supera, reparto proporcional al monto", () => {
        const first = makePayment(-0.6);
        const second = makePayment(-0.4);
        const order = makeRefund({ lines: [makeRefundLine(100)], payments: [first, second] });

        order.setRefundIgtfData([
            igtfRecord({ amount_total: 100, igtf_amount: 1, bi_igtf: 33.33 }),
        ]);

        expect(first.igtf_amount).toBe(-0.6);
        expect(second.igtf_amount).toBe(-0.4);
        expect(round2(first.igtf_amount + second.igtf_amount)).toBe(-1);
    });

    test("la alterna del IGTF usa la conversión de los pagos del reembolso", () => {
        // Tasa de la venta original: 1 alterna = 2 locales.
        const bs = makePayment(-12.31);
        const order = makeRefund({
            lines: [makeRefundLine(11.95)],
            payments: [bs],
            convertOrderAmount: (amount) => round2(amount / 2),
        });

        order.setRefundIgtfData([
            igtfRecord({ amount_total: 11.95, igtf_amount: 0.36, bi_igtf: 11.95 }),
        ]);

        expect(order.foreign_igtf_amount).toBe(-0.18);
        expect(bs.foreign_igtf_amount).toBe(-0.18);
    });

    test("el TOTAL a Pagar con IGTF en la alterna usa el IGTF a la tasa de la venta original", () => {
        // Venta a 2 locales por alterna; hoy la tasa viva es 4.
        const order = makeRefund({
            lines: [makeRefundLine(12)],
            convertOrderAmount: (amount) => round2(amount / 2),
        });
        for (const [key, value] of Object.entries({
            localToForeign: (amount) => round2(amount / 4),
            get_foreign_total_with_tax: () => -6,
            roundForeignMoney: round2,
        })) {
            Object.defineProperty(order, key, { value, configurable: true, writable: true });
        }

        order.setRefundIgtfData([
            igtfRecord({ amount_total: 12, igtf_amount: 0.36, bi_igtf: 12 }),
        ]);

        // Con la tasa viva el panel mostraba -6,09 y la línea precargada valía -6,18.
        expect(order.foreign_igtf_amount).toBe(-0.18);
        expect(order.get_foreign_total_with_igtf()).toBe(-6.18);
    });

    test("volver a correr el setup (sincronización) no pierde los datos del IGTF", () => {
        const bs = makePayment(-12.31);
        const order = makeRefund({ lines: [makeRefundLine(11.95)], payments: [bs] });
        order.setRefundIgtfData([
            igtfRecord({ amount_total: 11.95, igtf_amount: 0.36, bi_igtf: 11.95 }),
        ]);

        // setup() corre de nuevo al actualizar el registro desde el servidor.
        order._initRefundIgtfData();
        order.update_igtf();

        expect(order.refund_igtf_data).not.toBe(null);
        expect(order.igtf_amount).toBe(-0.36);
        expect(order.change).toBe(0);
    });

    test("una venta finalizada con IGTF no se recalcula si los pagos cambian de orden", () => {
        // Venta: Efectivo $ para la base (apply_igtf) y Efectivo Bs. para el IGTF.
        const usd = makePayment(100, { applyIgtf: true });
        const bs = makePayment(3);
        const order = makeRefund({ lines: [makeRefundLine(100)], payments: [usd, bs], totalDue: 100 });
        order.state = "draft";
        Object.defineProperty(order, "finalized", {
            configurable: true,
            get: () => order.state !== "draft",
        });
        order.update_igtf();
        expect(order.igtf_amount).toBe(3);

        // Se valida y el servidor actualiza la orden: pagos en otro orden y setup().
        order.state = "paid";
        order.payment_ids = [bs, usd];
        order.igtf_amount ??= 0;
        order.update_igtf();

        expect(order.igtf_amount).toBe(3);
        expect(order.bi_igtf).toBe(100);
        expect(usd.igtf_amount).toBe(3);
    });

    test("sin datos del IGTF cobrado, la validación reintenta y no valida", async () => {
        // El diálogo usa _t: sin traducciones cargadas, su texto lanza error.
        allowTranslations();
        const order = makeRefund({ lines: [makeRefundLine(11.95)] });
        let retries = 0;
        const dialogs = [];
        const validation = Object.create(OrderPaymentValidation.prototype, {
            order: { value: order },
            pos: {
                value: {
                    loadRefundIgtf: async () => {
                        retries += 1;
                        return false;
                    },
                    dialog: { add: (component, props) => dialogs.push(props) },
                },
            },
        });

        expect(await validation.isOrderValid(false)).toBe(false);
        expect(retries).toBe(1);
        expect(dialogs.length).toBe(1);
        // `_t` puede devolver una cadena perezosa: se compara su texto.
        expect(String(dialogs[0].title)).toBe("IGTF unavailable");
    });
});

// Caso 8 (panel de estado con desglose en un reembolso con IGTF fijo) omitido:
// payment_status.js es un componente OWL que exige montar el PaymentScreen del
// PdV; no se puede probar de forma razonable a este nivel.

describe("l10n_ve_pos_igtf: IGTF en Bs. del reembolso (tarea 88203)", () => {
    test("reparte company_igtf de la venta a la línea y a la orden", () => {
        // Venta $ 237,63 con IGTF $ 7,13 = 6.589,62 Bs. (calculado en Bs.).
        const usd = makePayment(-244.76, { applyIgtf: true });
        const order = makeRefund({ lines: [makeRefundLine(237.63)], payments: [usd] });

        order.setRefundIgtfData([
            igtfRecord({
                amount_total: 237.63,
                igtf_amount: 7.13,
                bi_igtf: 237.63,
                company_igtf_amount: 6589.62,
                refunded_company_igtf_amount: 0,
            }),
        ]);

        expect(order.igtf_amount).toBe(-7.13);
        expect(order.company_igtf_amount).toBe(-6589.62);
        expect(usd.company_igtf_amount).toBe(-6589.62);
    });

    test("parcial: prorratea company_igtf como el IGTF de la caja", () => {
        // Se devuelve la mitad de la venta (100 de 200): IGTF 3 y 2.772,90 Bs.
        const usd = makePayment(-103, { applyIgtf: true });
        const order = makeRefund({ lines: [makeRefundLine(100)], payments: [usd] });

        order.setRefundIgtfData([
            igtfRecord({
                amount_total: 200,
                igtf_amount: 6,
                bi_igtf: 200,
                company_igtf_amount: 5545.8,
            }),
        ]);

        expect(order.igtf_amount).toBe(-3);
        expect(order.company_igtf_amount).toBe(-2772.9);
        expect(usd.company_igtf_amount).toBe(-2772.9);
    });

    test("descuenta lo ya reembolsado en Bs.", () => {
        const order = makeRefund({ lines: [makeRefundLine(100)] });

        order.setRefundIgtfData([
            igtfRecord({
                amount_total: 200,
                igtf_amount: 6,
                bi_igtf: 200,
                refunded_amount_total: 100,
                refunded_igtf_amount: 3,
                refunded_bi_igtf: 100,
                company_igtf_amount: 5545.8,
                refunded_company_igtf_amount: 2772.9,
            }),
        ]);

        expect(order.company_igtf_amount).toBe(-2772.9);
    });

    test("venta sin IGTF en Bs. guardado (órdenes viejas): company_igtf_amount en 0", () => {
        const usd = makePayment(-103, { applyIgtf: true });
        const order = makeRefund({ lines: [makeRefundLine(100)], payments: [usd] });

        order.setRefundIgtfData([
            igtfRecord({ amount_total: 100, igtf_amount: 3, bi_igtf: 100 }),
        ]);

        expect(order.igtf_amount).toBe(-3);
        expect(order._getRefundIgtfTarget().company_igtf).toBe(null);
        expect(order.company_igtf_amount).toBe(0);
        expect(usd.company_igtf_amount).toBe(0);
    });
});
