import { test, expect, describe } from "@odoo/hoot";
import { TicketScreen } from "@point_of_sale/app/screens/ticket_screen/ticket_screen";
import "@l10n_ve_pos/overrides/screens/ticket_screen/ticket_screen";

// Posición fiscal de un reembolso (ticket 16974).
//
// onDoRefund del core copia la posición fiscal del origen en la orden destino
// y después llama a setPartnerToRefundOrder. Si la orden destino no tiene
// cliente, setPartner -> updatePricelistAndFiscalPosition la recalcula con la
// del cliente o con la posición por defecto de la caja. El reembolso de una
// venta Fiscal quedaba Operativo en una caja cuya posición por defecto es
// Operativo.

const FISCAL = { id: 1, name: "Fiscal" };
const OPERATIVO = { id: 2, name: "Operativo" };
const CLIENTE_FP = { id: 3, name: "Posición del cliente" };

// Orden destino con el setPartner del core reducido a lo que importa aquí:
// recalcula la posición fiscal (la del cliente si la tiene, si no la de la
// caja).
function makeDestination({ fiscalPosition, partner = null, defaultFiscalPosition = OPERATIVO }) {
    return {
        partner_id: partner,
        fiscal_position_id: fiscalPosition,
        getPartner() {
            return this.partner_id;
        },
        setPartner(newPartner) {
            this.partner_id = newPartner;
            this.fiscal_position_id = newPartner.fiscal_position_id || defaultFiscalPosition;
        },
    };
}

const screen = Object.create(TicketScreen.prototype);

describe("l10n_ve_pos posición fiscal del reembolso", () => {
    test("una venta Fiscal reembolsada a una orden sin cliente sigue Fiscal", () => {
        const partner = { id: 10, name: "CLIENTE GENERICO", fiscal_position_id: false };
        const destination = makeDestination({ fiscalPosition: FISCAL });
        screen.setPartnerToRefundOrder(partner, destination);
        expect(destination.partner_id).toBe(partner);
        expect(destination.fiscal_position_id).toBe(FISCAL);
    });

    test("una venta Operativa sigue Operativa aunque la caja tenga Fiscal por defecto", () => {
        const partner = { id: 10, name: "CLIENTE GENERICO", fiscal_position_id: false };
        const destination = makeDestination({
            fiscalPosition: OPERATIVO,
            defaultFiscalPosition: FISCAL,
        });
        screen.setPartnerToRefundOrder(partner, destination);
        expect(destination.fiscal_position_id).toBe(OPERATIVO);
    });

    test("gana la posición de la venta sobre la del cliente", () => {
        const partner = { id: 11, name: "Cliente", fiscal_position_id: CLIENTE_FP };
        const destination = makeDestination({ fiscalPosition: FISCAL });
        screen.setPartnerToRefundOrder(partner, destination);
        expect(destination.fiscal_position_id).toBe(FISCAL);
    });

    test("una venta sin posición fiscal reembolsa sin posición fiscal", () => {
        const partner = { id: 10, name: "CLIENTE GENERICO", fiscal_position_id: false };
        const destination = makeDestination({ fiscalPosition: false });
        screen.setPartnerToRefundOrder(partner, destination);
        expect(destination.fiscal_position_id).toBe(false);
    });

    test("una orden destino que ya tiene el cliente no cambia", () => {
        const partner = { id: 10, name: "CLIENTE GENERICO", fiscal_position_id: false };
        const destination = makeDestination({ fiscalPosition: FISCAL, partner });
        screen.setPartnerToRefundOrder(partner, destination);
        expect(destination.fiscal_position_id).toBe(FISCAL);
    });
});
