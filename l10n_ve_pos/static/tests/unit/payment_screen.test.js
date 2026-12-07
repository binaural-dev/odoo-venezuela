import { test, expect, describe } from "@odoo/hoot";
import { allowTranslations } from "@web/../tests/web_test_helpers";
import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import "@l10n_ve_pos/overrides/screens/payment_screen/payment_screen";
import { makeCurrency } from "./utils";

// updateSelectedPaymentline (rama foránea): validación de monto máximo en
// métodos no-efectivo, en magnitudes y con precisión de la moneda local.

function makeScreenStub({ due, lineAmount = 0, cash = false }) {
    const calls = { setAmount: [], bufferSet: [], foreign: [], maxErr: 0 };
    const stub = {
        paymentLines: [{ paid: false }],
        selectedPaymentLine: {
            payment_method_id: { is_foreign_currency: true },
            amount: lineAmount,
            uuid: "uuid-test",
            setAmount: (v) => calls.setAmount.push(v),
            set_foreign_amount: (v) => calls.foreign.push(v),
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

describe("l10n_ve_pos updateSelectedPaymentline (foránea)", () => {
    test("monto que excede lo adeudado se recorta al máximo", () => {
        const { stub, calls } = makeScreenStub({ due: 100 });
        update(stub, 150);
        expect(calls.maxErr).toBe(1);
        expect(calls.setAmount).toEqual([0]);
        expect(calls.bufferSet).toEqual(["100"]);
        expect(calls.foreign).toEqual([100]);
    });

    test("monto dentro del límite pasa directo", () => {
        const { stub, calls } = makeScreenStub({ due: 100 });
        update(stub, 80);
        expect(calls.maxErr).toBe(0);
        expect(calls.foreign).toEqual([80]);
    });

    test("exceso sub-rounding no dispara el error (comp con precisión)", () => {
        const { stub, calls } = makeScreenStub({ due: 100 });
        update(stub, 100.004);
        expect(calls.maxErr).toBe(0);
        expect(calls.foreign).toEqual([100.004]);
    });

    test("reembolso: la magnitud manda y el máximo es |deuda|", () => {
        const { stub, calls } = makeScreenStub({ due: -100 });
        update(stub, -150);
        expect(calls.maxErr).toBe(1);
        expect(calls.bufferSet).toEqual(["100"]);
        expect(calls.foreign).toEqual([100]);
    });

    test("con método efectivo disponible no se limita", () => {
        const { stub, calls } = makeScreenStub({ due: 100, cash: true });
        update(stub, 150);
        expect(calls.maxErr).toBe(0);
        expect(calls.foreign).toEqual([150]);
    });

    test("la línea previa cuenta para el límite", () => {
        const { stub, calls } = makeScreenStub({ due: 40, lineAmount: 60 });
        update(stub, 90);
        expect(calls.maxErr).toBe(0);
        expect(calls.foreign).toEqual([90]);
    });
});

// _paymentOriginLabel: etiqueta de un pago de la orden original en
// "View Payments Origin" (tarea 88776). El monto alterno es el foreign_amount
// del pago; nunca el monto local con el símbolo de la divisa.

function originLabel(payment) {
    const stub = { utils: { formatForeignCurrency: (v) => `$ ${v}` } };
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
