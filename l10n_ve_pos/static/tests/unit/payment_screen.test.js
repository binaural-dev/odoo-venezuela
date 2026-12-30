import { test, expect, describe } from "@odoo/hoot";
import { allowTranslations } from "@web/../tests/web_test_helpers";
import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import "@l10n_ve_pos/overrides/screens/payment_screen/payment_screen";
import { makeCurrency } from "./utils";

// updateSelectedPaymentline (pago en divisa): validación de monto máximo sin
// método de efectivo, en magnitudes y con precisión de la moneda local. Lo
// tecleado se entrega a la línea en su propia moneda: setAmount(monto, moneda).

const CURRENCY = { id: 1 };

function makeScreenStub({ due, lineAmount = 0, cash = false }) {
    const calls = { setAmount: [], bufferSet: [], maxErr: 0 };
    const stub = {
        paymentLines: [{ paid: false }],
        selectedPaymentLine: {
            isForeignPayment: true,
            currency: CURRENCY,
            amount: lineAmount,
            uuid: "uuid-test",
            setAmount: (value, currency) => calls.setAmount.push([value, currency]),
            getPaymentStatus: () => "pending",
        },
        payment_methods_from_config: [{ type: cash ? "cash" : "bank" }],
        currentOrder: { remainingDue: due },
        pos: { currency: makeCurrency(0.01) },
        numberBuffer: { get: () => "", getFloat: () => 0, set: (v) => calls.bufferSet.push(v) },
        showMaxValueError: () => calls.maxErr++,
    };
    return { stub, calls };
}

function update(stub, amount) {
    PaymentScreen.prototype.updateSelectedPaymentline.call(stub, amount);
}

describe("l10n_ve_pos updateSelectedPaymentline (divisa)", () => {
    test("monto que excede lo adeudado se recorta al máximo", () => {
        const { stub, calls } = makeScreenStub({ due: 100 });
        update(stub, 150);
        expect(calls.maxErr).toBe(1);
        expect(calls.bufferSet).toEqual(["100"]);
        expect(calls.setAmount).toEqual([[0, undefined], [100, CURRENCY]]);
    });

    test("monto dentro del límite pasa directo", () => {
        const { stub, calls } = makeScreenStub({ due: 100 });
        update(stub, 80);
        expect(calls.maxErr).toBe(0);
        expect(calls.setAmount).toEqual([[80, CURRENCY]]);
    });

    test("exceso sub-rounding no dispara el error (comp con precisión)", () => {
        const { stub, calls } = makeScreenStub({ due: 100 });
        update(stub, 100.004);
        expect(calls.maxErr).toBe(0);
        expect(calls.setAmount).toEqual([[100.004, CURRENCY]]);
    });

    test("reembolso: la magnitud manda y el máximo es |deuda|", () => {
        const { stub, calls } = makeScreenStub({ due: -100 });
        update(stub, -150);
        expect(calls.maxErr).toBe(1);
        expect(calls.bufferSet).toEqual(["100"]);
        expect(calls.setAmount).toEqual([[0, undefined], [100, CURRENCY]]);
    });

    test("con método efectivo disponible no se limita", () => {
        const { stub, calls } = makeScreenStub({ due: 100, cash: true });
        update(stub, 150);
        expect(calls.maxErr).toBe(0);
        expect(calls.setAmount).toEqual([[150, CURRENCY]]);
    });

    test("la línea previa cuenta para el límite", () => {
        const { stub, calls } = makeScreenStub({ due: 40, lineAmount: 60 });
        update(stub, 90);
        expect(calls.maxErr).toBe(0);
        expect(calls.setAmount).toEqual([[90, CURRENCY]]);
    });
});

describe("l10n_ve_pos orderTotalDue", () => {
    test("total due in the register currency with a first payment in foreign currency", () => {
        const { get } = Object.getOwnPropertyDescriptor(PaymentScreen.prototype, "orderTotalDue");
        const currentOrder = {
            totalDue: 108318.6,
            currency: { name: "VEF" },
            orderCurrency: { name: "USD" },
            formatAmountInCurrency: (amount, currency) => `${currency.name} ${amount}`,
        };
        expect(get.call({ currentOrder })).toBe("VEF 108318.6");
    });
});

describe("l10n_ve_pos _originPaymentName", () => {
    const methods = {
        6: { availableCurrencies: [{ name: "VEF" }, { name: "EUR" }, { name: "USD" }] },
        5: { availableCurrencies: [{ name: "USD" }] },
    };
    const screen = {
        pos: {
            config: { currency_id: { name: "VEF" } },
            models: { "pos.payment.method": { get: (id) => methods[id] } },
        },
    };

    function name(payment) {
        return String(PaymentScreen.prototype._originPaymentName.call(screen, payment));
    }

    test("a method with several currencies shows the currency of the payment", () => {
        const dollars = { payment_method_id: [6, "Efectivo Bs."], foreign_currency_id: [1, "USD"] };
        const bolivares = { payment_method_id: [6, "Efectivo Bs."], foreign_currency_id: false };
        expect(name(dollars)).toBe("Efectivo Bs. USD");
        expect(name(bolivares)).toBe("Efectivo Bs. VEF");
    });

    test("a method with one currency keeps its name", () => {
        expect(name({ payment_method_id: [5, "ZELLE"], foreign_currency_id: [1, "USD"] })).toBe("ZELLE");
        expect(name({ payment_method_id: [9, "Removed method"], foreign_currency_id: false })).toBe("Removed method");
    });
});

// _paymentOriginLabel: etiqueta de un pago de la orden original en
// "View Payments Origin" (tarea 88776). El monto alterno es el foreign_amount
// del pago; nunca el monto local con el símbolo de la divisa.

function originLabel(payment) {
    const stub = {
        pos: {
            formatForeignCurrency: (v) => `$ ${v}`,
            models: { "pos.payment.method": { get: () => undefined } },
        },
        _originPaymentName: PaymentScreen.prototype._originPaymentName,
    };
    return PaymentScreen.prototype._paymentOriginLabel.call(stub, payment);
}

describe("l10n_ve_pos _paymentOriginLabel (pagos de la orden original)", () => {
    test("unos Bs. que valen $ 0,00 se muestran en 0, no con el monto en Bs.", () => {
        const label = originLabel({
            payment_method_id: [1, "Efectivo Bs."],
            display_name: "3.51 Bs.F",
            amount: 3.51,
            foreign_amount: 0,
        });
        expect(label).toBe("Efectivo Bs. 3.51 Bs.F / $ 0");
    });

    test("el vuelto de unos Bs. tampoco toma el monto en Bs.", () => {
        const label = originLabel({
            payment_method_id: [1, "Efectivo Bs."],
            display_name: "return -3.51 Bs.F",
            amount: -3.51,
            foreign_amount: 0,
        });
        expect(label).toBe("Efectivo Bs. return -3.51 Bs.F / $ 0");
    });

    test("un pago en divisas muestra su monto alterno", () => {
        const label = originLabel({
            payment_method_id: [2, "Efectivo $"],
            display_name: "10,278.89 Bs.F",
            amount: 10278.89,
            foreign_amount: 11.12,
        });
        expect(label).toBe("Efectivo $ 10,278.89 Bs.F / $ 11.12");
    });

    test("sin método ni nombre usa el texto de respaldo", () => {
        // Solo esta prueba llega a _t("Método desconocido").
        allowTranslations();
        const label = originLabel({ payment_method_id: false, amount: 5 });
        expect(label).toBe("Método desconocido  / $ 0");
    });
});

// Pagos en una moneda de cobro (EUR; Bs. en la caja USD): la etiqueta muestra
// también lo cobrado en esa moneda, que es en la que se teclea su método. Con
// solo los Bs. y el alterno, el cajero tecleaba los $ como euros (tarea 88776).
// Moneda de la caja Bs.: VEF 1; alterna USD 2; cobro EUR 126.

function tenderLabel(payment, { foreignCurrencyId = 2 } = {}) {
    const stub = {
        pos: {
            formatForeignCurrency: (v) => `$ ${v}`,
            formatCurrency: (v, id) => `${v} #${id}`,
            config: { foreign_currency_id: { id: foreignCurrencyId }, currency_id: { id: 1 } },
            models: { "pos.payment.method": { get: () => undefined } },
        },
        _originPaymentName: PaymentScreen.prototype._originPaymentName,
    };
    return PaymentScreen.prototype._paymentOriginLabel.call(stub, payment);
}

describe("l10n_ve_pos _paymentOriginLabel (moneda de cobro)", () => {
    test("un pago en euros muestra los euros cobrados además del alterno", () => {
        const label = tenderLabel({
            payment_method_id: [3, "Efectivo EUR"],
            display_name: "5,058.66 Bs.F",
            amount: 5058.66,
            foreign_amount: 5.47,
            foreign_currency_id: [126, "EUR"],
            amount_currency: 5,
        });
        expect(label).toBe("Efectivo EUR 5 #126 / 5,058.66 Bs.F / $ 5.47");
    });

    test("cifras del ticket 16941: lo cobrado en euros va primero", () => {
        const label = tenderLabel({
            payment_method_id: [3, "Efectivo EUR"],
            display_name: "203,479.69 Bs.F",
            amount: 203479.69,
            foreign_amount: 217.17,
            foreign_currency_id: [126, "EUR"],
            amount_currency: 200,
        });
        expect(label).toBe("Efectivo EUR 200 #126 / 203,479.69 Bs.F / $ 217.17");
    });

    test("el vuelto en euros muestra los euros con su signo", () => {
        const label = tenderLabel({
            payment_method_id: [3, "Efectivo EUR"],
            name: "return",
            display_name: "return -435.04 Bs.F",
            amount: -435.04,
            foreign_amount: -0.47,
            foreign_currency_id: [126, "EUR"],
            amount_currency: -0.43,
        });
        expect(label).toBe("Efectivo EUR return -0.43 #126 / -435.04 Bs.F / $ -0.47");
    });

    test("en la caja USD, un pago en Bs. muestra los Bs. cobrados", () => {
        // La alterna es la de la compañía (USD), no la de la caja: el nombre
        // del pago y el alterno salen en $ y los Bs. solo aquí.
        const label = tenderLabel({
            payment_method_id: [4, "Efectivo Bs. (USD)"],
            display_name: "0.36 $",
            amount: 0.36,
            foreign_amount: 0.36,
            foreign_currency_id: [1, "VEF"],
            amount_currency: 332.77,
        });
        expect(label).toBe("Efectivo Bs. (USD) 332.77 #1 / 0.36 $ / $ 0.36");
    });

    test("si la moneda de cobro es la alterna no repite el monto", () => {
        const label = tenderLabel(
            {
                payment_method_id: [5, "Efectivo $"],
                display_name: "10.00 €",
                amount: 10,
                foreign_amount: 10.94,
                foreign_currency_id: [2, "USD"],
                amount_currency: 10.94,
            }
        );
        expect(label).toBe("Efectivo $ 10.00 € / $ 10.94");
    });

    test("un pago con lo cobrado en 0 (sin tasa al sincronizar) muestra solo el alterno", () => {
        const label = tenderLabel({
            payment_method_id: [3, "Efectivo EUR"],
            display_name: "5,058.66 Bs.F",
            amount: 5058.66,
            foreign_amount: 5.47,
            foreign_currency_id: [126, "EUR"],
            amount_currency: 0,
        });
        expect(label).toBe("Efectivo EUR 5,058.66 Bs.F / $ 5.47");
    });
});

// _addRefundLineFromOrigin / showPaymentsOrigin: elegir un pago de la orden
// original en "View Payments Origin" lo replica en el reembolso (tarea 88776,
// escenario 88207). Antes la selección se descartaba. En 20 la moneda del pago
// es la de la línea (`line.currency`) y un método de efectivo acepta varias.

const CUR = makeCurrency(0.01);
const BS_CURRENCY = { ...CUR, id: 1 };
const USD_CURRENCY = { ...CUR, id: 2 };
const EUR_CURRENCY = { ...CUR, id: 3 };
const BS = { id: 1, availableCurrencies: [BS_CURRENCY] };
const USD = { id: 2, availableCurrencies: [USD_CURRENCY] };
const EUR = { id: 3, availableCurrencies: [EUR_CURRENCY] };

function makeOriginStub({ methods, due = -11375.5, prefill = {}, addOk = true } = {}) {
    const calls = { add: [], update: [], buffer: [], dialogs: [], notes: [] };
    const stub = {
        currentOrder: { remainingDue: due },
        pos: {
            currency: BS_CURRENCY,
            formatCurrency: (v, id) => `#${id} ${v}`,
        },
        payment_methods_from_config: methods,
        selectedPaymentLine: null,
        dialog: { add: (_comp, props) => calls.dialogs.push(props) },
        notification: { add: (msg) => calls.notes.push(msg) },
        numberBuffer: { set: (v) => calls.buffer.push(v) },
        async addNewPaymentLine(method, options = {}) {
            calls.add.push(method.id);
            if (!addOk) {
                return false;
            }
            const currency = options.currency || BS_CURRENCY;
            this.selectedPaymentLine = {
                payment_method_id: method,
                currency,
                isForeignPayment: currency.id !== BS_CURRENCY.id,
                amount: prefill.amount ?? 0,
                amount_currency: prefill.amount_currency ?? 0,
            };
            return true;
        },
        updateSelectedPaymentline(v) {
            calls.update.push(v);
            const line = this.selectedPaymentLine;
            if (line.isForeignPayment) {
                line.amount_currency = v;
            } else {
                line.amount = v;
            }
        },
        _paymentOriginInputAmounts: PaymentScreen.prototype._paymentOriginInputAmounts,
    };
    return { stub, calls };
}

function replicate(stub, payment) {
    return PaymentScreen.prototype._addRefundLineFromOrigin.call(stub, payment);
}

describe("l10n_ve_pos _addRefundLineFromOrigin (replicar un pago original)", () => {
    test("Efectivo $ con IGTF precargado: la línea queda con los $ del pago original", async () => {
        const { stub, calls } = makeOriginStub({
            methods: [BS, USD],
            prefill: { amount: -11375.5, amount_currency: -12.31 },
        });
        const ok = await replicate(stub, {
            payment_method_id: [2, "Efectivo $"],
            foreign_currency_id: [2, "USD"],
            amount: 11044.17,
            amount_currency: 11.95,
        });
        expect(ok).toBe(true);
        expect(calls.add).toEqual([2]);
        expect(calls.update).toEqual([-11.95]);
        expect(calls.buffer).toEqual(["#2 -11.95"]);
    });

    test("el IGTF en Bs. que falta coincide con el pago original: queda la precarga", async () => {
        const { stub, calls } = makeOriginStub({
            methods: [BS, USD],
            due: -331.33,
            prefill: { amount: -331.33 },
        });
        await replicate(stub, { payment_method_id: [1, "Efectivo Bs."], amount: 331.33 });
        expect(calls.add).toEqual([1]);
        expect(calls.update).toEqual([]);
    });

    test("Efectivo Bs. primero: se limita a los Bs. del pago original", async () => {
        const { stub, calls } = makeOriginStub({
            methods: [BS, USD],
            prefill: { amount: -11375.5 },
        });
        await replicate(stub, { payment_method_id: [1, "Efectivo Bs."], amount: 331.33 });
        expect(calls.update).toEqual([-331.33]);
        expect(calls.buffer).toEqual(["#1 -331.33"]);
    });

    test("un céntimo de diferencia por redondeo no recorta la línea", async () => {
        const { stub, calls } = makeOriginStub({
            methods: [BS, USD],
            prefill: { amount: -11053.4, amount_currency: -11.96 },
        });
        await replicate(stub, {
            payment_method_id: [2, "Efectivo $"],
            foreign_currency_id: [2, "USD"],
            amount: 11044.17,
            amount_currency: 11.95,
        });
        expect(calls.add).toEqual([2]);
        expect(calls.update).toEqual([]);
    });

    test("reembolso parcial: no devuelve más de lo que falta", async () => {
        const { stub, calls } = makeOriginStub({
            methods: [BS, USD],
            due: -5522.09,
            prefill: { amount: -5522.09, amount_currency: -5.98 },
        });
        await replicate(stub, {
            payment_method_id: [2, "Efectivo $"],
            foreign_currency_id: [2, "USD"],
            amount: 11044.17,
            amount_currency: 11.95,
        });
        expect(calls.add).toEqual([2]);
        expect(calls.update).toEqual([]);
    });

    test("pago en euros: usa los euros cobrados", async () => {
        const { stub, calls } = makeOriginStub({
            methods: [EUR],
            prefill: { amount: -11375.5, amount_currency: -11.24 },
        });
        await replicate(stub, {
            payment_method_id: [3, "Efectivo EUR"],
            foreign_currency_id: [3, "EUR"],
            amount: 5086.99,
            amount_currency: 5,
        });
        expect(calls.update).toEqual([-5]);
        expect(calls.buffer).toEqual(["#3 -5"]);
    });

    test("pago sin lo cobrado guardado: queda la precarga", async () => {
        const { stub, calls } = makeOriginStub({
            methods: [EUR],
            prefill: { amount_currency: -11.24 },
        });
        await replicate(stub, {
            payment_method_id: [3, "Efectivo EUR"],
            foreign_currency_id: [3, "EUR"],
            amount: 5086.99,
        });
        expect(calls.update).toEqual([]);
    });

    test("pago de otra caja en otra moneda (reembolso entre cajas): queda la precarga", async () => {
        const { stub, calls } = makeOriginStub({
            methods: [BS],
            prefill: { amount: -11375.5 },
        });
        await replicate(stub, {
            payment_method_id: [1, "Efectivo Bs."],
            amount: 12.31,
            foreign_currency_id: [2, "USD"],
            amount_currency: 12.31,
        });
        expect(calls.add).toEqual([1]);
        expect(calls.update).toEqual([]);
    });

    test("método con terminal de pago: queda la precarga", async () => {
        const CARD = { id: 7, availableCurrencies: [BS_CURRENCY], payment_terminal: "adyen" };
        const { stub, calls } = makeOriginStub({
            methods: [CARD],
            prefill: { amount: -11375.5 },
        });
        await replicate(stub, { payment_method_id: [7, "Tarjeta"], amount: 331.33 });
        expect(calls.add).toEqual([7]);
        expect(calls.update).toEqual([]);
    });

    test("método que no está en esta caja: avisa y no agrega línea", async () => {
        allowTranslations();
        const { stub, calls } = makeOriginStub({ methods: [BS] });
        const ok = await replicate(stub, {
            payment_method_id: [9, "Efectivo $ (USD)"],
            amount: 11.95,
        });
        expect(ok).toBe(false);
        expect(calls.add).toEqual([]);
        expect(calls.dialogs.length).toBe(1);
    });

    test("el vuelto de la venta no se devuelve", async () => {
        allowTranslations();
        const { stub, calls } = makeOriginStub({ methods: [BS] });
        const ok = await replicate(stub, {
            payment_method_id: [1, "Efectivo Bs."],
            amount: -3.51,
            is_change: true,
        });
        expect(ok).toBe(false);
        expect(calls.add).toEqual([]);
        expect(calls.dialogs.length).toBe(1);
    });

    test("sin nada por devolver avisa y no agrega otra línea", async () => {
        allowTranslations();
        const { stub, calls } = makeOriginStub({ methods: [BS], due: 0 });
        stub.pos.currency = { ...BS_CURRENCY, isZero: (v) => v === 0 };
        const ok = await replicate(stub, { payment_method_id: [1, "Efectivo Bs."], amount: 331.33 });
        expect(ok).toBe(false);
        expect(calls.add).toEqual([]);
        expect(calls.notes.length).toBe(1);
    });

    test("si el core no agrega la línea, no toca el monto", async () => {
        const { stub, calls } = makeOriginStub({ methods: [BS], addOk: false });
        const ok = await replicate(stub, { payment_method_id: [1, "Efectivo Bs."], amount: 331.33 });
        expect(ok).toBe(false);
        expect(calls.update).toEqual([]);
    });
});

describe("l10n_ve_pos showPaymentsOrigin (usa el pago elegido)", () => {
    function makeShowStub({ selected, rpcFails = false } = {}) {
        const replicated = [];
        const dialogs = [];
        const stub = {
            currentOrder: {
                isRefund: true,
                lines: [{ refunded_orderline_id: { order_id: { id: 7 } } }],
            },
            orm: {
                call: async () => {
                    if (rpcFails) {
                        throw new Error("rpc");
                    }
                    return [
                        { id: 53, payment_method_id: [2, "Efectivo $"], amount: 11044.17, foreign_amount: 11.95 },
                    ];
                },
            },
            // makeAwaitable(dialog, …): SelectionPopup.confirm llama a getPayload y luego cierra.
            dialog: {
                add: (_comp, props, options) => {
                    dialogs.push(props);
                    if (props.getPayload && selected !== undefined) {
                        props.getPayload(selected);
                    }
                    options?.onClose?.();
                },
            },
            _paymentOriginLabel: () => "label",
            _addRefundLineFromOrigin: async (payment) => replicated.push(payment.id),
        };
        return { stub, replicated, dialogs };
    }

    test("al elegir un pago lo replica en el reembolso", async () => {
        allowTranslations();
        const { stub, replicated } = makeShowStub({ selected: { id: 53, payment_method_id: [2, "Efectivo $"] } });
        await PaymentScreen.prototype.showPaymentsOrigin.call(stub);
        expect(replicated).toEqual([53]);
    });

    test("cerrar el popup sin elegir no agrega nada", async () => {
        allowTranslations();
        const { stub, replicated } = makeShowStub();
        await PaymentScreen.prototype.showPaymentsOrigin.call(stub);
        expect(replicated).toEqual([]);
    });

    test("si falla la consulta de pagos avisa y no replica nada", async () => {
        allowTranslations();
        const { stub, replicated, dialogs } = makeShowStub({ rpcFails: true });
        await PaymentScreen.prototype.showPaymentsOrigin.call(stub);
        expect(replicated).toEqual([]);
        expect(dialogs.length).toBe(1);
    });
});
