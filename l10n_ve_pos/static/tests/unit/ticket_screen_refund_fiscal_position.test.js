import { expect, test, describe } from "@odoo/hoot";
import { mountWithCleanup } from "@web/../tests/web_test_helpers";
import { setupPosEnv } from "@point_of_sale/../tests/unit/utils";
import { TicketScreen } from "@point_of_sale/app/screens/ticket_screen/ticket_screen";
import "@l10n_ve_pos/overrides/models/pos_order";
import { defineVePosModels } from "./pos_env_utils";

// Posición fiscal de un reembolso (ticket 16974), con el PdV real: TicketScreen
// montado, onDoRefund, setPartner y los modelos del core. Nada simulado: si el
// core cambia el orden de esas llamadas, estas pruebas fallan.
defineVePosModels();

// Datos del core: la posición 1 cambia el impuesto del 15 % por el del 25 %; la
// 2 no toca impuestos. El producto 5 vale 100 más 15 %.
async function setup({ defaultFp, partnerFp = null }) {
    const store = await setupPosEnv();
    const fps = store.models["account.fiscal.position"];
    const fiscal = fps.get(1);
    fiscal.update({ tax_map: { 1: [2] } });
    const operativo = fps.get(2);
    const byName = { fiscal, operativo };
    store.config.update({
        use_presets: false,
        fiscal_position_ids: [["link", fiscal, operativo]],
        default_fiscal_position_id: byName[defaultFp] || false,
    });
    const partner = store.models["res.partner"].get(3);
    partner.update({ fiscal_position_id: byName[partnerFp] || false });
    const screen = await mountWithCleanup(TicketScreen, { props: {} });
    return { store, screen, partner, fiscal, operativo };
}

async function makePaidOrder(store, { partner, fiscalPosition }) {
    const order = store.addNewOrder({ partner_id: partner });
    order.fiscal_position_id = fiscalPosition;
    await store.addLineToOrder(
        { product_tmpl_id: store.models["product.template"].get(5), qty: 2 },
        order
    );
    order.state = "paid";
    return order;
}

// Deja abierta una orden vacía y sin cliente: es la que reutiliza onDoRefund.
function makeEmptyOrder(store) {
    const order = store.addNewOrder();
    order.partner_id = false;
    return order;
}

async function refund(screen, order) {
    screen.setSelectedOrder(order);
    for (const line of order.lines) {
        screen.getToRefundDetail(line).qty = line.qty;
    }
    await screen.onDoRefund();
    return screen.pos.getOrder();
}

describe("l10n_ve_pos posición fiscal del reembolso", () => {
    test("venta Fiscal en una caja con Operativo por defecto", async () => {
        const { store, screen, partner, fiscal } = await setup({ defaultFp: "operativo" });
        const order = await makePaidOrder(store, { partner, fiscalPosition: fiscal });
        const empty = makeEmptyOrder(store);

        const refundOrder = await refund(screen, order);

        expect(refundOrder.uuid).toBe(empty.uuid);
        expect(refundOrder.isRefund).toBe(true);
        expect(refundOrder.partner_id.id).toBe(partner.id);
        expect(refundOrder.fiscal_position_id?.id).toBe(fiscal.id);
        expect(refundOrder.priceIncl).toBe(-order.priceIncl);
    });

    test("venta Operativa en una caja con Fiscal por defecto", async () => {
        const { store, screen, partner, operativo } = await setup({ defaultFp: "fiscal" });
        const order = await makePaidOrder(store, { partner, fiscalPosition: operativo });
        makeEmptyOrder(store);

        const refundOrder = await refund(screen, order);

        expect(refundOrder.fiscal_position_id?.id).toBe(operativo.id);
        expect(refundOrder.priceIncl).toBe(-order.priceIncl);
    });

    test("gana la posición de la venta sobre la del cliente", async () => {
        const { store, screen, partner, fiscal } = await setup({
            defaultFp: "fiscal",
            partnerFp: "operativo",
        });
        const order = await makePaidOrder(store, { partner, fiscalPosition: fiscal });
        makeEmptyOrder(store);

        const refundOrder = await refund(screen, order);

        expect(refundOrder.fiscal_position_id?.id).toBe(fiscal.id);
    });

    test("venta sin posición fiscal: el reembolso tampoco la tiene", async () => {
        const { store, screen, partner } = await setup({ defaultFp: "fiscal" });
        const order = await makePaidOrder(store, { partner, fiscalPosition: false });
        makeEmptyOrder(store);

        const refundOrder = await refund(screen, order);

        expect(refundOrder.fiscal_position_id?.id).toBe(undefined);
        expect(refundOrder.priceIncl).toBe(-order.priceIncl);
        // Va explícito: sin él, el servidor pondría la de la caja por defecto.
        expect(store.models.serializeForORM(refundOrder).fiscal_position_id).toBe(false);
    });

    // Lo que hace el «Cambio» de Sitef (updateRecord) al guardar el teléfono,
    // con el dinero ya enviado.
    test("reasignar el cliente al pagar no cambia la posición ni el total", async () => {
        const { store, screen, partner, fiscal } = await setup({ defaultFp: "operativo" });
        const order = await makePaidOrder(store, { partner, fiscalPosition: fiscal });
        makeEmptyOrder(store);
        const refundOrder = await refund(screen, order);
        const total = refundOrder.priceIncl;

        refundOrder.setPartner(store.models["res.partner"].get(partner.id));

        expect(refundOrder.fiscal_position_id?.id).toBe(fiscal.id);
        expect(refundOrder.priceIncl).toBe(total);
    });

    test("en una venta, elegir el cliente sigue recalculando la posición", async () => {
        const { store, partner, fiscal, operativo } = await setup({
            defaultFp: "fiscal",
            partnerFp: "operativo",
        });
        const order = makeEmptyOrder(store);
        expect(order.fiscal_position_id?.id).toBe(fiscal.id);

        order.setPartner(partner);

        expect(order.fiscal_position_id?.id).toBe(operativo.id);
    });
});
