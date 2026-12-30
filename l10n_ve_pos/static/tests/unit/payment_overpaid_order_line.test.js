import { beforeEach, describe, expect, test } from "@odoo/hoot";
import { patchWithCleanup } from "@web/../tests/web_test_helpers";
import { localization } from "@web/core/l10n/localization";
import { formatFloat } from "@web/core/utils/numbers";
import { numberBufferService } from "@point_of_sale/app/services/number_buffer_service";
import { PosPayment } from "@point_of_sale/app/models/pos_payment";
import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import "@l10n_ve_pos/overrides/models/payment_model";
import "@l10n_ve_pos/overrides/screens/payment_screen/payment_screen";
import { makeCurrency, makeOrderStub } from "./utils";

// Línea agregada con la orden YA sobrepagada: el core propone el vuelto y deja
// en el teclado su monto en la moneda de la caja. Caso de la caja: 11.249,43 Bs
// pagados con 25 $; la segunda línea sale en -12,77 $ / -11.746,14 Bs y +50 la
// dejaba en -11.696,14 $. Teclado del core y set_foreign_amount, los reales.

const RATE = 919.8228;
const TOTAL = 11249.43;
const PAID = 22995.57; // 25 $
const CHANGE = -11746.14; // -12,77 $

beforeEach(() => {
    patchWithCleanup(localization, { decimalPoint: ",", thousandsSep: ".", grouping: [3, 0] });
});

const format = (value) => formatFloat(value, { digits: [16, 2] });

function makeOverpaidScreen(method, { total = TOTAL, paid = PAID, change = CHANGE } = {}) {
    const payments = [{ isDone: () => true, getAmount: () => paid, amount: paid }];
    const order = makeOrderStub({ totalDue: total, payments, rate: RATE });
    const line = {
        uuid: "line",
        amount: 0,
        foreign_amount: 0,
        pos_order_id: order,
        payment_method_id: method,
        isDone: () => true,
        getAmount() {
            return this.amount;
        },
        // Lo que hace setAmount: el monto de la caja manda y se recalcula la divisa.
        setAmount(value) {
            this.amount = value;
            this.foreign_amount = order._convertOrderAmount(value);
        },
        get_foreign_amount() {
            return this.foreign_amount;
        },
        set_foreign_amount(value) {
            PosPayment.prototype.set_foreign_amount.call(this, value);
        },
        getTenderCurrency: () => null,
        getPaymentStatus: () => "pending",
    };
    Object.assign(order, {
        remainingDue: 0,
        addPaymentline() {
            payments.push(line);
            line.setAmount(change);
            return { status: true, data: line };
        },
        // l10n_ve_pos_igtf, si su parche está cargado en la suite.
        update_igtf() {},
    });
    const numberBuffer = numberBufferService.start(
        {},
        { localization, overlay: { overlays: {} }, "mail.sound_effects": { play() {} } }
    );
    const screen = {
        pos: { paymentTerminalInProgress: false, currency: makeCurrency(0.01) },
        currentOrder: order,
        paymentLines: payments,
        selectedPaymentLine: line,
        payment_methods_from_config: [{ type: "cash" }],
        numberBuffer,
        env: { utils: { formatCurrency: format, formatForeignCurrency: format } },
        render() {},
        deletePaymentLine() {},
    };
    // Lo que hace `numberBuffer.use()` al montar la pantalla.
    numberBuffer.state = { buffer: "", toStartOver: false };
    numberBuffer.config = {
        triggerAtInput: () => PaymentScreen.prototype.updateSelectedPaymentline.call(screen),
    };
    numberBuffer.decimalPoint = localization.decimalPoint;

    return {
        line,
        numberBuffer,
        add: () => PaymentScreen.prototype.addNewPaymentLine.call(screen, method),
        press: (...keys) => keys.forEach((key) => numberBuffer._handleInput(key)),
    };
}

const LOCAL = { id: 1, name: "Efectivo Bs", type: "cash" };
const FOREIGN = { id: 2, name: "Efectivo USD", type: "cash", is_foreign_currency: true };

describe("l10n_ve_pos línea en divisa con la orden ya sobrepagada", () => {
    test("propone el vuelto y el teclado queda en divisa", async () => {
        const { add, line, numberBuffer } = makeOverpaidScreen(FOREIGN);
        await add();
        expect(line.foreign_amount).toBe(-12.77);
        expect(line.amount).toBe(CHANGE);
        expect(numberBuffer.get()).toBe("-12,77");
    });

    test("+50 suma en divisa y el monto de la caja es su conversión", async () => {
        const { add, press, line } = makeOverpaidScreen(FOREIGN);
        await add();
        press("+50");
        expect(line.foreign_amount).toBeCloseTo(37.23);
        expect(line.amount).toBeCloseTo(37.23 * RATE);
    });

    test("+10 que no llega a cero deja un vuelto parcial", async () => {
        const { add, press, line } = makeOverpaidScreen(FOREIGN);
        await add();
        press("+10");
        expect(line.foreign_amount).toBeCloseTo(-2.77);
        expect(line.amount).toBeCloseTo(-2.77 * RATE);
    });

    test("teclear reemplaza el vuelto por el monto en divisa", async () => {
        const { add, press, line } = makeOverpaidScreen(FOREIGN);
        await add();
        press("2", "0", ",", "5");
        expect(line.foreign_amount).toBe(20.5);
        expect(line.amount).toBeCloseTo(20.5 * RATE);
    });

    test("borrar quita la última cifra de la divisa", async () => {
        const { add, press, line } = makeOverpaidScreen(FOREIGN);
        await add();
        press("Backspace");
        expect(line.foreign_amount).toBe(-12.7);
        expect(line.amount).toBeCloseTo(-12.7 * RATE);
    });

    test("vuelto de más de mil en divisa: se carga sin separador de miles", async () => {
        const { add, press, line, numberBuffer } = makeOverpaidScreen(FOREIGN, {
            change: -1234.56 * RATE,
            paid: TOTAL + 1234.56 * RATE,
        });
        await add();
        expect(numberBuffer.get()).toBe("-1234,56");
        press("+50");
        expect(line.foreign_amount).toBeCloseTo(-1184.56);
    });
});

describe("l10n_ve_pos línea en Bs con la orden ya sobrepagada", () => {
    test("borrar quita la última cifra: el punto del core no es separador de miles", async () => {
        const { add, press, line, numberBuffer } = makeOverpaidScreen(LOCAL);
        await add();
        expect(numberBuffer.get()).toBe("-11746,14");
        press("Backspace");
        expect(line.amount).toBeCloseTo(-11746.1);
    });

    test("+50 y teclear siguen en Bs", async () => {
        const { add, press, line } = makeOverpaidScreen(LOCAL);
        await add();
        press("+50");
        expect(line.amount).toBeCloseTo(-11696.14);
        const other = makeOverpaidScreen(LOCAL);
        await other.add();
        other.press("2", "0", "0");
        expect(other.line.amount).toBe(200);
    });
});

describe("l10n_ve_pos set_foreign_amount con la orden ya sobrepagada", () => {
    function setForeign(amount) {
        const { line } = makeOverpaidScreen(FOREIGN);
        line.set_foreign_amount(amount);
        return line;
    }

    test("el vuelto propuesto vale exactamente lo que sobra en la caja", () => {
        expect(setForeign(-12.77).amount).toBe(TOTAL - PAID);
    });

    test("un pago del mismo tamaño que el vuelto no se toma como vuelto", () => {
        const line = setForeign(12.77);
        expect(line.foreign_amount).toBe(12.77);
        expect(line.amount).toBeCloseTo(12.77 * RATE);
    });

    test("devolver más que el vuelto aumenta la salida", () => {
        // Lo que sobra más 7,23 $ convertidos, los dos negativos.
        expect(setForeign(-20).amount).toBeCloseTo(TOTAL - PAID - 7.23 * RATE);
    });
});

describe("l10n_ve_pos set_foreign_amount con la orden pendiente", () => {
    test("una salida mayor que lo adeudado es su conversión, en negativo", () => {
        const order = makeOrderStub({ totalDue: 3650 }); // 100 $
        const line = { pos_order_id: order, amount: 0, payment_method_id: FOREIGN };
        PosPayment.prototype.set_foreign_amount.call(line, -150);
        expect(line.foreign_amount).toBe(-150);
        expect(line.amount).toBe(-5475);
    });
});
