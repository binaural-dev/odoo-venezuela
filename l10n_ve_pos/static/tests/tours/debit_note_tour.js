/** @odoo-module **/
/* global posmodel */

import { registry } from "@web/core/registry";

registry.category("web_tour.tours").add("l10n_ve_pos_debit_note_tour", {
    steps: () => [
        { trigger: ".screen-login .open-register-btn", run: "click" },
        {
            trigger: ".modal button:contains(Open Register)",
            run: "click",
        },
        { trigger: "body:not(:has(.modal)) .pos .product-screen" },
        { trigger: ".product-screen:not(:has(article.product:contains(Concepto ND)))" },
        { trigger: ".product-screen .control-buttons .more-btn", run: "click" },
        { trigger: ".modal .l10n_ve_refund_debit_button:contains(Reembolso / Nota de débito)", run: "click" },
        { trigger: ".ticket-screen .order-row:contains(ND-ORIGEN)", run: "click" },
        { trigger: ".l10n_ve_debit_note_button" },
        { trigger: ".l10n_ve_debit_note_button", run: "click" },
        { trigger: ".modal input[placeholder=Concepto]", run: "edit Gasto equivocado" },
        { trigger: ".modal input[inputmode=decimal]", run: "edit 9900" },
        { trigger: ".modal-footer button:contains(Confirmar)", run: "click" },
        { trigger: ".product-screen .orderline:contains(Gasto equivocado)" },
        { trigger: ".l10n_ve_edit_debit_concept", run: "click" },
        { trigger: ".modal:contains(Editar concepto) input[placeholder=Concepto]:value(Gasto equivocado)" },
        {
            // El separador decimal depende del idioma del usuario.
            trigger: ".modal input[inputmode=decimal]",
            run: ({ anchor }) => {
                if (!/^99[.,]00$/.test(anchor?.value)) {
                    throw new Error(`Monto sin formato: ${anchor?.value}`);
                }
            },
        },
        { trigger: ".modal input[placeholder=Concepto]", run: "edit Gasto de envio" },
        { trigger: ".modal input[inputmode=decimal]", run: "edit 1000" },
        { trigger: ".modal-footer button:contains(Guardar)", run: "click" },
        { trigger: ".product-screen .orderline:contains(Gasto de envio)" },
        { trigger: ".product-screen:not(:has(.orderline:contains(Gasto equivocado)))" },
        { trigger: ".product-screen:contains(36.5)" },
        { trigger: ".product-screen .pay-order-button", run: "click" },
        { trigger: ".payment-screen .paymentmethod:contains(C Combined Cash)", run: "click" },
        { trigger: ".payment-screen .button.next.highlight, .payment-screen .validation-button.highlight", run: "click" },
        {
            // El ticket no queda como texto en pantalla: se arma y se revisa.
            trigger: ".feedback-screen .validation:not([disabled])",
            timeout: 20000,
            run: async () => {
                const order = posmodel.models["pos.order"].find((o) => o.debit_origin_order_id);
                const data = posmodel.ticketPrinter.getOrderReceiptData(order);
                const iframe = await posmodel.ticketPrinter.generateIframe(
                    "point_of_sale.pos_order_receipt",
                    data
                );
                const doc = iframe.contentDocument || iframe.contentWindow.document;
                if (!doc.getElementById("pos-receipt").textContent.includes("Afecta a Factura Nro")) {
                    throw new Error("El ticket no indica la factura afectada");
                }
            },
        },
    ],
});
