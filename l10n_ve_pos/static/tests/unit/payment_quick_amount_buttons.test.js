import { beforeEach, describe, expect, test } from "@odoo/hoot";
import { patchWithCleanup } from "@web/../tests/web_test_helpers";
import { localization } from "@web/core/l10n/localization";
import { formatFloat } from "@web/core/utils/numbers";
import { numberBufferService } from "@point_of_sale/app/services/number_buffer_service";
import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import "@l10n_ve_pos/overrides/screens/payment_screen/payment_screen";
import { makeCurrency } from "./utils";

// Botones +10/+20/+50 sobre un pago de más de mil, con el teclado REAL del
// core: en es_VE el buffer "11.249,43" + 50 daba 1.124.993,00.

const RATE = 10;
const EUR = { id: 126, name: "EUR", ...makeCurrency(0.01) };

beforeEach(() => {
    patchWithCleanup(localization, { decimalPoint: ",", thousandsSep: ".", grouping: [3, 0] });
});

const format = (value) => formatFloat(value, { digits: [16, 2] });

function makeScreen({ due, method, hasCash = true }) {
    const line = {
        uuid: "line",
        amount: 0,
        typed: 0,
        payment_method_id: method,
        getAmount() {
            return this.amount;
        },
        setAmount(value) {
            this.amount = value;
            this.typed = value;
        },
        set_foreign_amount(value) {
            this.typed = value;
            this.amount = value * RATE;
        },
        getTenderCurrency: () => method.tender_currency_id || null,
        getTenderAmount: () => due / RATE,
        _getTenderRates: () => ({ toTender: 1 / RATE, toLocal: RATE }),
        setTenderAmount(value) {
            this.typed = value;
            this.amount = value * RATE;
        },
        getPaymentStatus: () => "pending",
    };
    const order = {
        payment_ids: [],
        get remainingDue() {
            return due - line.amount;
        },
        addPaymentline() {
            this.payment_ids.push(line);
            line.setAmount(due);
            return { status: true, data: line };
        },
        _getMainCurrency: () => null,
        _getPosConversionRate: () => RATE,
        _convertOrderAmount: (value) => value / RATE,
        _convertAtRate: (value, rate, currency) => currency.round(value * rate),
        // l10n_ve_pos_igtf, si su parche está cargado en la suite.
        update_igtf() {},
    };
    const numberBuffer = numberBufferService.start(
        {},
        { localization, overlay: { overlays: {} }, "mail.sound_effects": { play() {} } }
    );
    const deleted = [];
    const screen = {
        pos: { paymentTerminalInProgress: false, currency: makeCurrency(0.01) },
        currentOrder: order,
        paymentLines: order.payment_ids,
        selectedPaymentLine: line,
        payment_methods_from_config: [{ type: hasCash ? "cash" : "bank" }],
        numberBuffer,
        env: {
            utils: {
                formatCurrency: format,
                formatForeignCurrency: format,
                formatCurrencyById: format,
            },
        },
        _updateSelectedTenderPaymentline:
            PaymentScreen.prototype._updateSelectedTenderPaymentline,
        makeAnimation() {},
        render() {},
        showMaxValueError() {},
        deletePaymentLine: (uuid) => deleted.push(uuid),
    };
    // Lo que hace `numberBuffer.use()` al montar la pantalla.
    numberBuffer.state = { buffer: "", toStartOver: false };
    numberBuffer.config = {
        triggerAtInput: () => PaymentScreen.prototype.updateSelectedPaymentline.call(screen),
    };
    numberBuffer.decimalPoint = localization.decimalPoint;

    return {
        line,
        deleted,
        numberBuffer,
        add: () => PaymentScreen.prototype.addNewPaymentLine.call(screen, method),
        press: (...keys) => keys.forEach((key) => numberBuffer._handleInput(key)),
    };
}

const LOCAL = { id: 1, name: "Efectivo Bs", type: "cash" };
const FOREIGN = { id: 2, name: "Efectivo USD", type: "cash", is_foreign_currency: true };
const TENDER = { id: 3, name: "Efectivo EUR", type: "cash", tender_currency_id: EUR };

describe("l10n_ve_pos botones +10/+20/+50 con montos de más de mil", () => {
    test("método en Bs: suma sobre el monto propuesto", async () => {
        const { add, press, line } = makeScreen({ due: 11249.43, method: LOCAL });
        await add();
        press("+50");
        expect(line.typed).toBeCloseTo(11299.43);
        press("+20", "+10");
        expect(line.typed).toBeCloseTo(11329.43);
    });

    test("método en divisa: suma en la divisa", async () => {
        const { add, press, line } = makeScreen({ due: 12345.6, method: FOREIGN });
        await add();
        expect(line.typed).toBeCloseTo(1234.56);
        press("+10");
        expect(line.typed).toBeCloseTo(1244.56);
    });

    test("método con moneda de cobro: suma en la moneda de cobro", async () => {
        const { add, press, line } = makeScreen({ due: 12345.6, method: TENDER });
        await add();
        press("+20");
        expect(line.typed).toBeCloseTo(1254.56);
    });

    test("moneda de cobro recortada al tope sin efectivo: el tope va sin miles", async () => {
        const { add, press, line, numberBuffer } = makeScreen({
            due: 12345.6,
            method: TENDER,
            hasCash: false,
        });
        await add();
        line.setTenderAmount(0);
        press("9", "9", "9", "9");
        expect(numberBuffer.get()).toBe("1234,56");
        expect(numberBuffer.getFloat()).toBeCloseTo(1234.56);
    });

    test("monto de varios miles: se quitan todos los separadores", async () => {
        const { add, press, line } = makeScreen({ due: 1234567.89, method: LOCAL });
        await add();
        press("+50");
        expect(line.typed).toBeCloseTo(1234617.89);
    });

    test("reembolso: suma sobre el monto negativo", async () => {
        const { add, press, line } = makeScreen({ due: -11249.43, method: LOCAL });
        await add();
        press("+50");
        expect(line.typed).toBeCloseTo(-11199.43);
    });

    test("formato 1,234.56: también suma bien", async () => {
        patchWithCleanup(localization, { decimalPoint: ".", thousandsSep: "," });
        const { add, press, line } = makeScreen({ due: 11249.43, method: LOCAL });
        await add();
        press("+50");
        expect(line.typed).toBeCloseTo(11299.43);
    });
});

describe("l10n_ve_pos teclear y borrar sobre el monto propuesto", () => {
    test("teclear reemplaza el monto propuesto", async () => {
        const { add, press, line } = makeScreen({ due: 11249.43, method: LOCAL });
        await add();
        press("2", "0", "0", "0", ",", "5");
        expect(line.typed).toBeCloseTo(2000.5);
        press("+50");
        expect(line.typed).toBeCloseTo(2050.5);
    });

    test("borrar quita cifras desde la última, y después se puede sumar", async () => {
        const { add, press, line } = makeScreen({ due: 11249.43, method: LOCAL });
        await add();
        press("Backspace");
        expect(line.typed).toBeCloseTo(11249.4);
        press("Backspace", "Backspace");
        expect(line.typed).toBe(1124);
        press("+50");
        expect(line.typed).toBe(1174);
    });

    test("Suprimir vacía el monto y luego quita la línea", async () => {
        const { add, press, line, deleted } = makeScreen({ due: 11249.43, method: LOCAL });
        await add();
        press("Delete");
        expect(line.typed).toBe(0);
        press("Delete");
        expect(deleted).toEqual(["line"]);
    });
});
