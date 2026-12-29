import { describe, expect, test } from "@odoo/hoot";
import { PosPayment } from "@point_of_sale/app/models/pos_payment";
import "@l10n_ve_pos/overrides/models/payment_model";
import "@l10n_ve_pos_igtf/app/overrides/models/payment_model";

// Tarea 86066: el cobro en una tercera moneda (EUR) de l10n_ve_pos
// (setTenderAmount) parte del restante de la caja ANTES de la línea
// (_getLocalDueBefore). Con IGTF, ese restante es la base de factura pendiente
// más la deuda IGTF, sin el IGTF que la línea generará: el mismo que usa
// set_foreign_amount para la alterna.

const round2 = (amount) => Math.round(amount * 100) / 100;

// `this` hecho a mano sobre el prototipo (con getters): Object.assign no puede
// pisarlos, se definen como propiedades propias.
function makeLine(own) {
    return Object.create(
        PosPayment.prototype,
        Object.fromEntries(
            Object.entries(own).map(([key, value]) => [key, { value, writable: true }])
        )
    );
}

function makeOrder({
    toInvoice = true,
    igtfAmount = 0,
    base = { sign: 1, remainingBase: 0, unpaidIgtf: 0 },
    totalDue = 0,
    refundTarget = null,
} = {}) {
    return {
        to_invoice: toInvoice,
        igtf_amount: igtfAmount,
        totalDue,
        payment_ids: [],
        _igtfRoundLocal: round2,
        _igtfBaseState: () => base,
        // IGTF del 3% (order_model.compute_igtf_amount) e IGTF fijo de un
        // reembolso (order_model._getRefundIgtfTarget).
        compute_igtf_amount: (amount) => round2(amount * 0.03),
        _getRefundIgtfTarget: () => refundTarget,
    };
}

function makeOtherLine(amount) {
    return { isDone: () => true, is_change: false, getAmount: () => amount };
}

describe("l10n_ve_pos_igtf: restante para la moneda de cobro", () => {
    test("con un método que aplica IGTF, base pendiente más deuda IGTF", () => {
        const order = makeOrder({ base: { sign: 1, remainingBase: 100.004, unpaidIgtf: 3 } });
        const line = makeLine({ pos_order_id: order, payment_method_id: { apply_igtf: true } });
        expect(line._getLocalDueBefore()).toBe(103);
    });

    test("en un reembolso, con el signo del restante", () => {
        const order = makeOrder({ base: { sign: -1, remainingBase: 100, unpaidIgtf: 3 } });
        const line = makeLine({ pos_order_id: order, payment_method_id: { apply_igtf: true } });
        expect(line._getLocalDueBefore()).toBe(-103);
    });

    test("con deuda IGTF acumulada, aunque el método no aplique IGTF", () => {
        const order = makeOrder({
            igtfAmount: 3,
            base: { sign: 1, remainingBase: 50, unpaidIgtf: 3 },
        });
        const line = makeLine({ pos_order_id: order, payment_method_id: { apply_igtf: false } });
        expect(line._getLocalDueBefore()).toBe(53);
    });

    test("sin factura (sin contexto IGTF), el restante de l10n_ve_pos", () => {
        const order = makeOrder({
            toInvoice: false,
            totalDue: 50,
            base: { sign: 1, remainingBase: 999, unpaidIgtf: 9 },
        });
        const line = makeLine({ pos_order_id: order, payment_method_id: { apply_igtf: true } });
        order.payment_ids = [line, makeOtherLine(20)];
        expect(line._getLocalDueBefore()).toBe(30);
    });
});

// set_foreign_amount usa la misma condición (hasIgtfContext) que
// _getLocalDueBefore: si lo tecleado en la alterna cubre el restante con IGTF,
// el monto local es ese restante exacto más el excedente convertido.
describe("l10n_ve_pos_igtf: set_foreign_amount en contexto IGTF", () => {
    const BS_PER_USD = 36.5;

    function makeForeignLine() {
        const order = makeOrder({ base: { sign: 1, remainingBase: 100, unpaidIgtf: 3 } });
        Object.assign(order, {
            localToForeign: (amount) => round2(amount / BS_PER_USD),
            foreignToLocal: (amount) => round2(amount * BS_PER_USD),
            roundForeignMoney: round2,
        });
        return makeLine({
            pos_order_id: order,
            payment_method_id: { apply_igtf: true },
            amount: 0,
            foreign_amount: 0,
        });
    }

    test("lo tecleado cubre el restante: el local exacto", () => {
        const line = makeForeignLine();
        // 103 Bs = 2,82 $.
        line.set_foreign_amount(2.82);
        expect(line.amount).toBe(103);
        expect(line.foreign_amount).toBe(2.82);
    });

    test("pagado de más: el restante más el excedente convertido", () => {
        const line = makeForeignLine();
        line.set_foreign_amount(3);
        // 0,18 $ de excedente = 6,57 Bs.
        expect(line.amount).toBe(109.57);
        expect(line.foreign_amount).toBe(3);
    });
});

// Tarea 88776 (corrección del consultor): lo tecleado en la alterna o en la
// moneda de cobro con el IGTF ya sumado ("TOTAL a Pagar con IGTF" en una sola
// línea) vale en la caja la base pendiente más el IGTF del PdV, exactos. Antes
// el IGTF tecleado se convertía con la tasa ($ 0,32 = 295,79 Bs frente a
// 299,49) y quedaban Bs pendientes con "Validar" deshabilitado.
describe("l10n_ve_pos_igtf: lo tecleado con el IGTF sumado", () => {
    // Tasa de la base de pruebas funcional (Bs por $ y por €).
    const BS_PER_USD = 924.3534;
    const BS_PER_EUR = 1011.7325;

    function makeLineAtRate(
        rate,
        { base, applyIgtf = true, refundTarget = null, igtfAmount = 0, extra = {} }
    ) {
        const order = makeOrder({ base, refundTarget, igtfAmount });
        Object.assign(order, {
            localToForeign: (amount) => round2(amount / rate),
            foreignToLocal: (amount) => round2(amount * rate),
            roundForeignMoney: round2,
            ...extra,
        });
        return makeLine({
            pos_order_id: order,
            payment_method_id: { apply_igtf: applyIgtf },
            amount: 0,
            foreign_amount: 0,
        });
    }

    test("venta de 9.983,01 Bs tecleada como $ 11,12: 10.282,50 Bs exactos", () => {
        const line = makeLineAtRate(BS_PER_USD, {
            base: { sign: 1, remainingBase: 9983.01, unpaidIgtf: 0 },
        });
        line.set_foreign_amount(11.12);
        // Antes: 9.983,01 + 295,79 = 10.278,80 (3,70 Bs pendientes).
        expect(line.amount).toBe(10282.5);
        expect(line.foreign_amount).toBe(11.12);
    });

    test("vale la suma de las partes y también la conversión del total", () => {
        // 105 Bs = $ 2,88 y su IGTF 3,15 Bs = $ 0,09: el panel suma $ 2,97;
        // 108,15 Bs convertidos son $ 2,96.
        const parts = makeLineAtRate(36.5, { base: { sign: 1, remainingBase: 105, unpaidIgtf: 0 } });
        parts.set_foreign_amount(2.97);
        expect(parts.amount).toBe(108.15);

        const total = makeLineAtRate(36.5, { base: { sign: 1, remainingBase: 105, unpaidIgtf: 0 } });
        total.set_foreign_amount(2.96);
        expect(total.amount).toBe(108.15);
    });

    test("más que el total con IGTF: el excedente sobre la base, convertido", () => {
        const line = makeLineAtRate(36.5, { base: { sign: 1, remainingBase: 105, unpaidIgtf: 0 } });
        line.set_foreign_amount(2.98);
        // 105 + (2,98 - 2,88) * 36,5 = 108,65: queda un vuelto de 0,50 Bs.
        expect(line.amount).toBe(108.65);
    });

    test("con deuda IGTF acumulada, la deuda más la base más el IGTF de la línea", () => {
        // Base 100 + deuda 3 + IGTF de la línea 3 = 106 Bs = $ 2,90.
        const line = makeLineAtRate(36.5, { base: { sign: 1, remainingBase: 100, unpaidIgtf: 3 } });
        line.set_foreign_amount(2.9);
        expect(line.amount).toBe(106);
    });

    test("un método sin IGTF que salda la deuda IGTF no suma IGTF propio", () => {
        // Deuda IGTF 3 de una línea anterior: lo adeudado es 103 Bs = $ 2,82.
        const line = makeLineAtRate(36.5, {
            base: { sign: 1, remainingBase: 100, unpaidIgtf: 3 },
            applyIgtf: false,
            igtfAmount: 3,
        });
        // Sin IGTF propio: 103 + (2,90 - 2,82) * 36,5.
        line.set_foreign_amount(2.9);
        expect(line.amount).toBe(105.92);
    });

    test("en un reembolso con IGTF fijo no se suma IGTF propio: ya está en la deuda", () => {
        const line = makeLineAtRate(36.5, {
            base: { sign: -1, remainingBase: 100, unpaidIgtf: 3 },
            refundTarget: { igtf: 3, base: 100 },
        });
        line.set_foreign_amount(-2.82);
        expect(line.amount).toBe(-103);
    });

    test("en un reembolso, lo adeudado en la alterna es a la tasa de la venta original", () => {
        // Venta a 36,5 Bs/$; hoy 40 Bs/$. La pantalla muestra -$ 2,85.
        const line = makeLineAtRate(40, {
            base: { sign: -1, remainingBase: 100, unpaidIgtf: 4 },
            refundTarget: { igtf: 4, base: 100 },
            extra: {
                _convertOrderAmount: (amount) => round2(amount / 36.5),
                _convertForeignOrderAmount: (amount) => round2(amount * 36.5),
            },
        });
        line.set_foreign_amount(-2.85);
        // Con la tasa viva lo adeudado era -$ 2,60 y la línea valía -114 Bs
        // (10 Bs devueltos de más).
        expect(line.amount).toBe(-104);
    });

    test("un reembolso tecleado sin el signo sigue siendo una salida", () => {
        // El primer dígito borra la precarga "-2,85": el cajero teclea 2,85.
        const line = makeLineAtRate(40, {
            base: { sign: -1, remainingBase: 100, unpaidIgtf: 4 },
            refundTarget: { igtf: 4, base: 100 },
            extra: {
                _convertOrderAmount: (amount) => round2(amount / 36.5),
                _convertForeignOrderAmount: (amount) => round2(amount * 36.5),
            },
        });
        line.set_foreign_amount(2.85);
        expect(line.amount).toBe(-104);
        expect(line.foreign_amount).toBe(-2.85);
    });

    test("el IGTF de la línea sale del mismo cálculo que update_igtf (_igtfLineAmount)", () => {
        // Si el cálculo por línea difiere del 3% plano, el ajuste espera ese.
        const line = makeLineAtRate(36.5, {
            base: { sign: 1, remainingBase: 105, unpaidIgtf: 0 },
            extra: { _igtfLineAmount: () => 3.16 },
        });
        // 105 + 3,16 = 108,16 Bs = $ 2,96 (por partes 2,88 + 0,09 = 2,97).
        line.set_foreign_amount(2.97);
        expect(line.amount).toBe(108.16);
    });

    test("el IGTF propio se pide con la propia línea como excluida (tarea 88203)", () => {
        // En una caja de otra moneda el gancho en Bs. (binaural_pos_multicurrency)
        // calcula la base de la línea excluida sobre lo que dejan las demás.
        const calls = [];
        const line = makeLineAtRate(36.5, {
            base: { sign: 1, remainingBase: 105, unpaidIgtf: 0 },
            extra: {
                _igtfLineAmount: (payment, base, excludeLine) => {
                    calls.push({ payment, base, excludeLine });
                    return 3.16;
                },
            },
        });
        line.set_foreign_amount(2.97);
        expect(line.amount).toBe(108.16);
        expect(calls.length > 0).toBe(true);
        for (const call of calls) {
            expect(call.payment).toBe(line);
            expect(call.base).toBe(105);
            expect(call.excludeLine).toBe(line);
        }
    });

    test("en EUR, el total con IGTF tecleado vale la base más el IGTF exactos", () => {
        const currency = { round: round2 };
        const rates = { toTender: 1 / BS_PER_EUR, toLocal: BS_PER_EUR };
        const line = makeLineAtRate(BS_PER_USD, {
            base: { sign: 1, remainingBase: 9983.01, unpaidIgtf: 0 },
            extra: {
                _convertAtRate: (amount, rate) => round2(amount * rate),
                _getMainCurrency: () => ({ round: round2 }),
            },
        });
        // Lo propuesto: 9.983,01 Bs = € 9,87. Con el IGTF: € 10,17 por partes
        // (9,87 + 0,30) y € 10,16 por el total (10.282,50 Bs).
        const tenderDue = 9.87;
        const localDueBefore = 9983.01;
        expect(
            line._getOverpaidTenderLocalAmount(currency, 10.16, tenderDue, localDueBefore, rates)
        ).toBe(10282.5);
        expect(
            line._getOverpaidTenderLocalAmount(currency, 10.17, tenderDue, localDueBefore, rates)
        ).toBe(10282.5);
        // Más que eso: lo tecleado convertido (l10n_ve_pos), con vuelto.
        expect(
            line._getOverpaidTenderLocalAmount(currency, 10.19, tenderDue, localDueBefore, rates)
        ).toBe(10309.55);
    });
});
