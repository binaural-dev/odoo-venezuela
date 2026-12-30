import { describe, expect, test } from "@odoo/hoot";
import { setupPosEnv } from "@point_of_sale/../tests/unit/utils";
import { defineVePosModels } from "@l10n_ve_pos/../tests/unit/pos_env_utils";
import { mfRoundToTotal } from "@l10n_ve_pos_mf/unit_amounts/mf_unit_amounts";
import "@l10n_ve_pos_mf/unit_amounts/pos_order_unit_amounts";
import "@l10n_ve_pos_mf/overrides/PosOrderline";

// Ticket 17390: IVA incluido con los montos que imprime la máquina fiscal. Los
// montos esperados están copiados del papel (MF 735 a 748): no se calculan aquí.
//
// KEEP IN SYNC WITH: tests/test_pos_order_unit_amounts.py (los mismos casos en
// el servidor, que calcula la factura y el cierre).

defineVePosModels();

const TAX_IDS = { 16: 901, 8: 902, 31: 903, 0: 904, "16x": 905 };

// [nombre, [[impuesto, precio, cantidad]], base, IVA, total] impresos.
const PRINTED = [
    ["MF 747", [["8", 4.25, 1000]], 3935.2, 314.82, 4250.02],
    ["MF 748", [["16", 4.26, 5000]], 18362.0, 2937.92, 21299.92],
    ["MF 735", [["16", 4.26, 1000]], 3672.4, 587.58, 4259.98],
    ["MF 740", [["16", 9523610.0, 1]], 8210008.62, 1313601.38, 9523610.0],
    [
        "MF 745",
        [
            ["16", 4.26, 1000],
            ["16", 4.26, 5000],
            ["8", 4.25, 1000],
            ["31", 4.25, 1000],
            ["0", 4.25, 1000],
        ],
        33463.9,
        4846.05,
        38309.95,
    ],
];

const cents = (value) => Math.round(value * 100) / 100;

function amounts(order) {
    const total = order.currency.round(order.priceIncl);
    return [cents(total - order.amountTaxes), cents(order.amountTaxes), cents(total)];
}

async function setupStore({ mfUnitBase = true, rounding = "round_globally" } = {}) {
    const store = await setupPosEnv();
    store.config.mf_unit_base = mfUnitBase;
    store.company.tax_calculation_rounding_method = rounding;
    const group = store.models["account.tax.group"].getFirst();
    for (const [key, id] of Object.entries(TAX_IDS)) {
        store.models["account.tax"].create({
            id,
            name: key,
            amount: parseFloat(key),
            amount_type: "percent",
            price_include: key !== "16x",
            include_base_amount: false,
            is_base_affected: true,
            has_negative_factor: false,
            children_tax_ids: [],
            sequence: 1,
            tax_group_id: group,
            fiscal_position_ids: [],
        });
    }
    return store;
}

function makeOrder(store, lines, { refunded = null } = {}) {
    const order = store.addNewOrder();
    order.is_refund = Boolean(refunded);
    lines.forEach(([tax, price, qty, discount], index) => {
        store.models["pos.order.line"].create({
            order_id: order,
            product_id: store.models["product.product"].get(5),
            qty,
            price_unit: price,
            discount: discount || 0,
            tax_ids: [["link", store.models["account.tax"].get(TAX_IDS[tax])]],
            refunded_orderline_id: refunded?.lines[index],
        });
    });
    order.triggerRecomputeAllPrices();
    return order;
}

describe("orden con IVA incluido", () => {
    test("total, IVA y base son los del papel", async () => {
        const store = await setupStore();
        for (const [name, lines, base, tax, total] of PRINTED) {
            const order = makeOrder(store, lines);
            expect(amounts(order)).toEqual([base, tax, total], { message: name });
            // Lo que la caja exige cobrar.
            expect(order.totalDue).toBe(total);
            expect(order.remainingDue).toBe(total);
            // Las líneas suman la orden.
            const sum = order.lines.reduce((acc, line) => acc + line.priceIncl, 0);
            expect(cents(sum)).toBe(total);
        }
    });

    test("con redondeo por línea da lo mismo", async () => {
        const store = await setupStore({ rounding: "round_per_line" });
        const [, lines, base, tax, total] = PRINTED.at(-1);
        expect(amounts(makeOrder(store, lines))).toEqual([base, tax, total]);
    });

    test("una caja que no aplica queda como antes", async () => {
        const store = await setupStore({ mfUnitBase: false });
        expect(amounts(makeOrder(store, PRINTED[0][1]))).toEqual([3935.19, 314.81, 4250.0]);
        expect(amounts(makeOrder(store, PRINTED[1][1]))).toEqual([18362.07, 2937.93, 21300.0]);
    });

    test("una orden operativa no va a la máquina: queda como antes", async () => {
        const store = await setupStore();
        const order = makeOrder(store, PRINTED[0][1]);
        Object.defineProperty(order, "isOperative", { value: true, configurable: true });
        order.triggerRecomputeAllPrices();
        expect(order.totalDue).toBe(4250.0);
    });

    test("solo IVA excluido y exento: no cambia", async () => {
        const store = await setupStore();
        const lines = [
            ["16x", 3.33, 7],
            ["0", 1.11, 3],
        ];
        const order = makeOrder(store, lines);
        const withRule = amounts(order);
        store.config.mf_unit_base = false;
        order.triggerRecomputeAllPrices();
        expect(withRule).toEqual(amounts(order));
        expect(withRule).toEqual([26.64, 3.73, 30.37]);
    });

    test("ventas chicas: el total sigue siendo precio × cantidad", async () => {
        const store = await setupStore();
        for (const tax of ["16", "8", "31"]) {
            for (const [price, qty] of [
                [4.25, 1],
                [4.26, 12],
                [0.99, 76],
                [19.99, 7],
                [1234.56, 3],
                [7.77, 76],
            ]) {
                const order = makeOrder(store, [[tax, price, qty]]);
                expect(order.totalDue).toBe(cents(price * qty));
            }
        }
    });
});

describe("casos con descuento, cantidad y reembolso", () => {
    test("el descuento usa el unitario que recibe la máquina", async () => {
        const store = await setupStore();
        expect(amounts(makeOrder(store, [["16", 4.26, 1000, 10]]))).toEqual([
            3301.7, 528.27, 3829.97,
        ]);
    });

    test("mínimo fiscal: la línea completa vale 0,01", async () => {
        const store = await setupStore();
        const lines = [
            ["16", 0.01, 5, 80],
            ["16", 4.26, 1000],
        ];
        expect(amounts(makeOrder(store, lines))).toEqual([3672.41, 587.58, 4259.99]);
    });

    test("cantidad fraccionaria", async () => {
        const store = await setupStore();
        expect(amounts(makeOrder(store, [["16", 4.26, 1234.57]]))).toEqual([
            4533.83, 725.42, 5259.25,
        ]);
    });

    test("reembolso total y parcial", async () => {
        const store = await setupStore();
        const [, lines, base, tax, total] = PRINTED.at(-1);
        const sale = makeOrder(store, lines);
        const refund = makeOrder(
            store,
            lines.map(([key, price, qty]) => [key, price, -qty]),
            { refunded: sale }
        );
        expect(amounts(refund)).toEqual([-base, -tax, -total]);

        const small = makeOrder(store, PRINTED[0][1]);
        const partial = makeOrder(store, [["8", 4.25, -400]], { refunded: small });
        expect(amounts(partial)).toEqual([-1574.08, -125.93, -1700.01]);
    });

    test("reembolso de una línea en el mínimo fiscal", async () => {
        const store = await setupStore();
        const sale = makeOrder(store, [
            ["16", 0.01, 5, 80],
            ["16", 4.26, 1000],
        ]);
        const refund = makeOrder(
            store,
            [
                ["16", 0.01, -5, 80],
                ["16", 4.26, -1000],
            ],
            { refunded: sale }
        );
        expect(amounts(refund)).toEqual([-3672.41, -587.58, -4259.99]);
    });
});

describe("marca con la que se cobra", () => {
    test("se guarda al mandar la orden y decide después de cobrada", async () => {
        const store = await setupStore();
        const order = makeOrder(store, PRINTED[0][1]);
        order.setOrderPrices();
        expect(order.lines[0].extra_tax_data).toEqual({ mf_unit_base: true });
        expect(order.amount_total).toBe(4250.02);
        expect(order.amount_tax).toBe(314.82);
        expect(order.lines[0].price_subtotal_incl).toBe(4250.02);

        // Ya cobrada, un cambio en la caja no mueve la orden.
        order.state = "paid";
        store.config.mf_unit_base = false;
        order.triggerRecomputeAllPrices();
        expect(order.totalDue).toBe(4250.02);
    });

    test("una orden cobrada sin la marca conserva sus montos", async () => {
        const store = await setupStore();
        const order = makeOrder(store, PRINTED[0][1]);
        order.state = "paid";
        order.triggerRecomputeAllPrices();
        order.setOrderPrices();
        expect(order.amount_total).toBe(4250.0);
        expect(Boolean(order.lines[0].extra_tax_data)).toBe(false);
    });

    test("se quita si la caja deja de aplicar, sin tocar lo demás", async () => {
        const store = await setupStore({ mfUnitBase: false });
        const order = makeOrder(store, PRINTED[0][1]);
        order.lines[0].extra_tax_data = { mf_unit_base: true, otro: 1 };
        order._mfStampUnitBase();
        expect(order.lines[0].extra_tax_data).toEqual({ otro: 1 });
    });
});

describe("mfRoundToTotal", () => {
    test("reparte el céntimo al de mayor residuo", () => {
        expect(mfRoundToTotal([1.004, 1.003, 1.003], 3.01, 0.01)).toEqual([1.01, 1.0, 1.0]);
        expect(mfRoundToTotal([-1.004, -1.003, -1.003], -3.01, 0.01)).toEqual([-1.01, -1.0, -1.0]);
        expect(mfRoundToTotal([], 0, 0.01)).toEqual([]);
    });
});
