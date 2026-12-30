import { beforeEach, describe, expect, test } from "@odoo/hoot";
import { patchWithCleanup } from "@web/../tests/web_test_helpers";
import { setupPosEnv } from "@point_of_sale/../tests/unit/utils";
import { defineVePosModels } from "@l10n_ve_pos/../tests/unit/pos_env_utils";
import "@l10n_ve_pos/overrides/models/pos_order";
import "@l10n_ve_pos/overrides/models/payment_model";
import "@l10n_ve_pos_mf/overrides/PosStore";
import { PrintVerificationQueue } from "@l10n_ve_pos_mf/utils/PrintVerificationQueue";

// Ticket 17095 con el PdV real: la orden, sus líneas y sus pagos son los del
// core con los parches de la localización, y la venta pasa por pushToMF como
// en la pantalla de pago. Solo la máquina fiscal es simulada: se guarda lo que
// recibiría el driver. Si cambia cómo el core calcula el vuelto o cómo se
// arman los pagos, estas pruebas fallan aunque las de fiscal_payment_validation
// (con órdenes hechas a mano) sigan en verde.
defineVePosModels();

beforeEach(() => {
    localStorage.removeItem(PrintVerificationQueue.STORAGE_KEY);
});

async function setup() {
    const store = await setupPosEnv();
    // Las cajas en Venezuela facturan en bolívares: con la moneda de la
    // compañía en VES el PdV manda a la máquina los montos de la orden.
    store.currency.name = "VES";
    const cash = store.models["pos.payment.method"].get(1);
    const card = store.models["pos.payment.method"].get(2);
    cash.code_fiscal_printer = "01";
    card.code_fiscal_printer = "02";

    const printed = [];
    patchWithCleanup(store, {
        getFiscalPrinter: () => ({
            isConnected: true,
            printInvoice: async (driverOrder) => {
                printed.push(driverOrder);
                return { success: true, invoiceNumber: "00000704", serial: "Z1A", reportZ: "1" };
            },
        }),
    });

    const order = store.addNewOrder();
    await store.addLineToOrder(
        { product_tmpl_id: store.models["product.template"].get(5), qty: 1 },
        order
    );
    return { store, order, cash, card, printed };
}

function pay(order, method, amount) {
    order.addPaymentline(method);
    const payment = order.payment_ids.at(-1);
    payment.setAmount(amount);
    return payment;
}

describe("l10n_ve_pos_mf vuelto a la máquina fiscal con el PdV real", () => {
    test("un sobrepago en efectivo llega al driver con vuelto y por lo entregado", async () => {
        const { store, order, cash, printed } = await setup();
        const total = order.totalDue;
        pay(order, cash, total + 20);

        // El core da el vuelto de una venta con signo negativo.
        expect(order.change).toBe(-20);
        const result = await store.pushToMF(order);

        expect(result.valid).toBe(true);
        expect(printed.length).toBe(1);
        expect(printed[0].has_change).toBe(true);
        expect(printed[0].payment_lines).toEqual([
            { payment_method_code: "01", amount: total + 20 },
        ]);
    });

    test("el vuelto como pago negativo en otro método (orden cuadrada) también llega", async () => {
        const { store, order, cash, card, printed } = await setup();
        const total = order.totalDue;
        pay(order, cash, total + 20);
        pay(order, card, -20);

        expect(order.change).toBe(0);
        await store.pushToMF(order);

        expect(printed[0].has_change).toBe(true);
        expect(printed[0].payment_lines).toEqual([
            { payment_method_code: "01", amount: total + 20 },
        ]);
    });

    test("un pago exacto en dos métodos llega sin vuelto", async () => {
        const { store, order, cash, card, printed } = await setup();
        const rest = store.currency.round(order.totalDue - 1);
        pay(order, card, 1);
        pay(order, cash, rest);

        expect(order.change).toBe(0);
        await store.pushToMF(order);

        expect(printed[0].has_change).toBe(false);
        expect(printed[0].payment_lines).toEqual([
            { payment_method_code: "02", amount: 1 },
            { payment_method_code: "01", amount: rest },
        ]);
    });
});
