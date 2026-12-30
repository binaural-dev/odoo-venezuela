import { test, expect, describe } from "@odoo/hoot";
import { TicketScreen } from "@point_of_sale/app/screens/ticket_screen/ticket_screen";
import "@l10n_ve_pos/overrides/screens/ticket_screen/ticket_screen";

// «Reembolso total» (onFullRefund) en una orden de un solo producto (tarea
// 88776). Si la orden ya venía seleccionada al abrir la pantalla de órdenes
// (recién cobrada), no había línea seleccionada y el core no creaba el
// reembolso: _prepareAutoRefundOnOrder devolvía false y «Refund» no hacía nada.

function makeLine(id, { qty = 1, refundedQty = 0 } = {}) {
    return { id, qty, refundedQty };
}

function makeTicketStub({ lines, finalized = true, selectedLineId, linkedLineIds = [] }) {
    const order = { id: 34, finalized, lines, getOrderlines: () => lines };
    const details = {};
    const stub = {
        state: { selectedOrderlineIds: selectedLineId ? { [order.id]: selectedLineId } : {} },
        numberBuffer: { reset: () => {} },
        pos: { isProductQtyZero: (qty) => Math.abs(qty) < 1e-9 },
        getSelectedOrder: () => order,
        getSelectedOrderlineId: TicketScreen.prototype.getSelectedOrderlineId,
        _ensureOrderlineSelected: TicketScreen.prototype._ensureOrderlineSelected,
        getToRefundDetail(line) {
            details[line.id] ??= {
                qty: 0,
                maxQty: line.qty - line.refundedQty,
                destinationOrder: linkedLineIds.includes(line.id) ? { id: 99 } : undefined,
            };
            return details[line.id];
        },
    };
    return { stub, order, details };
}

describe("l10n_ve_pos onFullRefund (Reembolso total)", () => {
    test("orden de un producto sin línea seleccionada: la selecciona y el reembolso procede", () => {
        const line = makeLine(7);
        const { stub, order, details } = makeTicketStub({ lines: [line] });
        TicketScreen.prototype.onFullRefund.call(stub);
        expect(stub.state.selectedOrderlineIds[order.id]).toBe(7);
        expect(details[7].qty).toBe(1);
        // Lo que antes devolvía false y cortaba onDoRefund.
        expect(TicketScreen.prototype._prepareAutoRefundOnOrder.call(stub, order)).toBe(true);
    });

    test("respeta la línea que el cajero ya seleccionó", () => {
        const lines = [makeLine(7), makeLine(8, { qty: 2 })];
        const { stub, order, details } = makeTicketStub({ lines, selectedLineId: 8 });
        TicketScreen.prototype.onFullRefund.call(stub);
        expect(stub.state.selectedOrderlineIds[order.id]).toBe(8);
        expect(details[7].qty).toBe(1);
        expect(details[8].qty).toBe(2);
    });

    test("a selected line that is not in the order anymore is replaced by the first one", () => {
        const { stub, order } = makeTicketStub({ lines: [makeLine(7)], selectedLineId: 4 });
        TicketScreen.prototype.onFullRefund.call(stub);
        expect(stub.state.selectedOrderlineIds[order.id]).toBe(7);
    });

    test("solo marca lo que falta por reembolsar y no toca líneas ya vinculadas", () => {
        const lines = [makeLine(7, { qty: 3, refundedQty: 1 }), makeLine(8, { qty: 1, refundedQty: 1 }), makeLine(9)];
        const { stub, details } = makeTicketStub({ lines, linkedLineIds: [9] });
        TicketScreen.prototype.onFullRefund.call(stub);
        expect(details[7].qty).toBe(2);
        expect(details[8].qty).toBe(0);
        expect(details[9].qty).toBe(0);
    });

    test("una orden sin cobrar no cambia la línea seleccionada", () => {
        const { stub, order } = makeTicketStub({ lines: [makeLine(7)], finalized: false });
        TicketScreen.prototype.onFullRefund.call(stub);
        expect(stub.state.selectedOrderlineIds[order.id]).toBe(undefined);
    });

    test("sin orden seleccionada no hace nada", () => {
        const { stub } = makeTicketStub({ lines: [makeLine(7)] });
        stub.getSelectedOrder = () => null;
        TicketScreen.prototype.onFullRefund.call(stub);
        expect(stub.state.selectedOrderlineIds).toEqual({});
    });
});
