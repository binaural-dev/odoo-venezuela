import { expect, test } from "@odoo/hoot";
import { click } from "@odoo/hoot-dom";
import { animationFrame } from "@odoo/hoot-mock";
import { mountWithCleanup } from "@web/../tests/web_test_helpers";
import { setupPosEnv } from "@point_of_sale/../tests/unit/utils";
import { defineVePosModels } from "@l10n_ve_pos/../tests/unit/pos_env_utils";
import { PrintPendingOrderButton } from "@l10n_ve_pos_mf/components/PrintPendingOrderButton/PrintPendingOrderButton";

defineVePosModels();

async function mountButton(order, pos = {}) {
    const store = await setupPosEnv();
    Object.assign(store, pos);
    await mountWithCleanup(PrintPendingOrderButton, { props: { order } });
    return store;
}

test("an order without fiscal number shows the print button", async () => {
    await mountButton({ id: 1, mf_invoice_number: false });
    expect(".control-button").toHaveText("Imprimir pedido pendiente");
});

test("an order with a print to verify shows it", async () => {
    await mountButton({ id: 1, mf_invoice_number: false, mf_print_verification: "{}" });
    expect(".control-button").toHaveText("Verify print");
});

test("an order fiscalized while resolving the verifications is not printed again", async () => {
    const order = { id: 1, mf_invoice_number: false };
    await mountButton(order, {
        getFiscalPrinter: () => ({ isConnected: true }),
        _mfResolvePrintVerifications: async () => {
            order.mf_invoice_number = "00000010";
            return true;
        },
        get_data_invoice: async () => expect.step("print"),
    });
    await click(".control-button");
    await animationFrame();
    expect.verifySteps([]);
    expect(".modal").toHaveCount(0);
});

test("a print without answer is marked to verify in the server", async () => {
    const order = { id: 1, uuid: "u1", mf_invoice_number: false };
    const store = await mountButton(order, {
        getFiscalPrinter: () => ({
            isConnected: true,
            printInvoice: async () => ({ success: false, printed: null, verification: "{}" }),
        }),
        _mfResolvePrintVerifications: async () => true,
        get_data_invoice: async () => ({ valid: true, type: "out_invoice" }),
        _convertOrderForDriver: () => ({}),
        _mfQueuePrintVerification: () => {},
    });
    store.data.call = async (model, method, args) => expect.step([model, method, ...args]);
    await click(".control-button");
    await animationFrame();
    expect.verifySteps([["pos.order", "mf_set_print_verification", "u1", "{}"]]);
});
