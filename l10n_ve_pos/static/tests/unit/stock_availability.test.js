import { beforeEach, describe, expect, test } from "@odoo/hoot";
import { allowTranslations } from "@web/../tests/web_test_helpers";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { ConnectionLostError } from "@web/core/network/rpc";
import { PosStore } from "@point_of_sale/app/services/pos_store";
import "@l10n_ve_pos/overrides/services/pos_store";

// "Cantidad en 0" (amount_to_zero): con el ajuste encendido, la caja consulta
// el stock antes de cobrar y no pasa al pago si falta. El cálculo del servidor
// lo cubre test_pos_config_stock_availability.py.

const SHORTAGE = [{ name: "Harina", requested: 3, available: 1 }];

function makeLine(product, qty) {
    return {
        getQuantity: () => qty,
        getProduct: () => product,
        getFullProductName: () => product.display_name,
    };
}

function makeProduct(id, values = {}) {
    return {
        id,
        display_name: `Producto ${id}`,
        is_storable: true,
        qty_available: 0,
        uom_id: { rounding: 0.01 },
        ...values,
    };
}

// `server` responde a check_stock_availability: una lista o una función.
function makeStore({ enabled = true, lines = [], server = [] }) {
    const calls = [];
    const dialogs = [];
    const screens = [];
    const products = new Map(lines.map((line) => [line.getProduct().id, line.getProduct()]));
    const order = { lines, canPay: () => screens.push("core") && false };
    const values = {
        config: { id: 7, amount_to_zero: enabled },
        env: { utils: { formatProductQty: (qty) => String(qty) } },
        dialog: { add: (component, props) => dialogs.push({ component, props }) },
        models: { "product.product": products },
        data: {
            call: async (...args) => {
                calls.push(args);
                return typeof server === "function" ? server() : server;
            },
        },
        getOrder: () => order,
        _notifySessionRateFromPreviousDay: () => {},
    };
    const store = Object.create(
        PosStore.prototype,
        Object.fromEntries(
            Object.entries(values).map(([key, value]) => [key, { value, writable: true }])
        )
    );
    return { store, order, calls, dialogs, screens };
}

describe("l10n_ve_pos Cantidad en 0", () => {
    beforeEach(() => allowTranslations());

    test("sin stock suficiente avisa y no deja cobrar", async () => {
        const { store, order, dialogs } = makeStore({
            lines: [makeLine(makeProduct(1), 3)],
            server: SHORTAGE,
        });
        expect(await store._checkOrderBeforePayment(order)).toBe(false);
        expect(dialogs).toHaveLength(1);
        expect(dialogs[0].component).toBe(AlertDialog);
        expect(String(dialogs[0].props.body)).toInclude("Harina");
    });

    test("pay() se detiene antes del core si falta stock, y sigue si alcanza", async () => {
        const lines = [makeLine(makeProduct(1), 3)];
        const blocked = makeStore({ lines, server: SHORTAGE });
        await blocked.store.pay();
        expect(blocked.screens).toEqual([]);

        const allowed = makeStore({ lines, server: [] });
        await allowed.store.pay();
        expect(allowed.screens).toEqual(["core"]);
        expect(allowed.dialogs).toEqual([]);
    });

    test("suma las líneas del mismo producto y no cuenta las devoluciones", async () => {
        const harina = makeProduct(1);
        const { store, order, calls } = makeStore({
            lines: [makeLine(harina, 2), makeLine(harina, 1.5), makeLine(makeProduct(2), -4)],
        });
        expect(await store._checkOrderBeforePayment(order)).toBe(true);
        expect(calls).toEqual([["pos.config", "check_stock_availability", [[7], { 1: 3.5 }]]]);
    });

    test("apagado no consulta el stock y deja cobrar", async () => {
        const { store, order, calls, dialogs } = makeStore({
            enabled: false,
            lines: [makeLine(makeProduct(1), 3)],
            server: SHORTAGE,
        });
        expect(await store._checkOrderBeforePayment(order)).toBe(true);
        expect(calls).toEqual([]);
        expect(dialogs).toEqual([]);
    });

    test("sin conexión usa el stock cargado al abrir la caja", async () => {
        const server = () => {
            throw new ConnectionLostError("/web/dataset/call_kw");
        };
        const { store, order } = makeStore({
            lines: [
                makeLine(makeProduct(1, { qty_available: 1 }), 3),
                makeLine(makeProduct(2, { qty_available: 5 }), 5),
                makeLine(makeProduct(3, { is_storable: false }), 1),
            ],
            server,
        });
        expect(await store._getStockShortages(order)).toEqual([
            { name: "Producto 1", requested: 3, available: 1 },
        ]);
        expect(await store._checkOrderBeforePayment(order)).toBe(false);
    });

    test("un error del servidor que no es de conexión no se oculta", async () => {
        const { store, order } = makeStore({
            lines: [makeLine(makeProduct(1), 3)],
            server: () => {
                throw new Error("falla del servidor");
            },
        });
        await expect(store._checkOrderBeforePayment(order)).rejects.toThrow("falla del servidor");
    });
});
