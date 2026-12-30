import { test, expect, describe } from "@odoo/hoot";
import { getTemplate } from "@web/core/templates";
import { PaymentScreenPaymentLines } from "@point_of_sale/app/screens/payment_screen/payment_lines/payment_lines";
import "@l10n_ve_pos/overrides/screens/payment_screen/payment_screen";

// La plantilla l10n_ve_pos.PaymentScreen mueve el nodo PaymentScreenPaymentLines
// del core (no lo recrea). Si lo recreara a mano, perdería las props que el core
// agregue después (p. ej. sendForceCancel) y OWL, en modo debug, dejaría la
// pantalla de pago en blanco. Se revisa la plantilla ya procesada, con la
// herencia aplicada, sin montar la pantalla (necesitaría todo el servicio pos).

function requiredProps() {
    return Object.entries(PaymentScreenPaymentLines.props)
        .filter(([, def]) => !(def && typeof def === "object" && def.optional))
        .map(([name]) => name);
}

function paymentLinesNodes() {
    return [...getTemplate("point_of_sale.PaymentScreen").querySelectorAll("PaymentScreenPaymentLines")];
}

describe("l10n_ve_pos PaymentScreen: props de PaymentScreenPaymentLines", () => {
    test("queda un nodo por rama (pantalla chica y grande)", () => {
        expect(paymentLinesNodes()).toHaveLength(2);
    });

    test("cada nodo recibe todas las props no opcionales del componente", () => {
        for (const node of paymentLinesNodes()) {
            const passed = new Set(
                node.getAttributeNames().map((attr) => attr.replace(/\.bind$/, ""))
            );
            for (const prop of requiredProps()) {
                expect(passed.has(prop)).toBe(true, {
                    message: `PaymentScreenPaymentLines no recibe la prop requerida "${prop}"`,
                });
            }
        }
    });

    test("cada nodo queda justo antes del t-call de PaymentScreenMethods", () => {
        for (const node of paymentLinesNodes()) {
            const next = node.nextElementSibling;
            expect(next.getAttribute("t-call")).toBe("point_of_sale.PaymentScreenMethods");
        }
    });
});
