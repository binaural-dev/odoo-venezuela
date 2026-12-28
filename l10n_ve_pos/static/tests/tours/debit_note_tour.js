/** @odoo-module **/

import { registry } from "@web/core/registry";

registry.category("web_tour.tours").add("l10n_ve_pos_debit_note_tour", {
    steps: () => [
        { trigger: ".pos button:contains(Open Register), .pos :contains(Open Register)", run: "click" },
        {
            trigger: ".modal button:contains(Open Register)",
            run: "click",
        },
        { trigger: "body:not(:has(.modal)) .pos .product-screen" },
        { trigger: ".product-screen:not(:has(article.product:contains(Concepto ND)))" },
        { trigger: ".pos-topheader button:contains(Orders), .navbar-menu button:contains(Orders)", run: "click" },
        { trigger: ".ticket-screen .search-bar, .ticket-screen" },
        { trigger: ".ticket-screen .filter button, .ticket-screen .pos-search-bar .filter", run: "click" },
        { trigger: ".dropdown-item:contains(Paid), li:contains(Paid)", run: "click" },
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
            trigger: ".receipt-screen, .feedback-screen",
            run: async () => {
                const store = odoo.__WOWL_DEBUG__.root.env.services.pos;
                const order = store.models["pos.order"].find((o) => o.debit_origin_order_id);
                const receipt = await store.env.services.renderer.toHtml(
                    store.orderReceiptComponent,
                    // l10n_ve_pos exige este dato al armar el ticket.
                    { order, formatForeignCurrency: store.env.utils.formatForeignCurrency }
                );
                if (!receipt.textContent.includes("Afecta a Factura Nro")) {
                    throw new Error("El ticket no indica la factura afectada");
                }
            },
        },
    ],
});
