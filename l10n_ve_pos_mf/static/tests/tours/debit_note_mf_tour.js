/** @odoo-module **/

import { registry } from "@web/core/registry";

// Los pasos del recorrido de la fase 1, con una máquina fiscal simulada.
registry.category("web_tour.tours").add("l10n_ve_pos_mf_debit_note_tour", {
    steps: () => {
        const base = registry
            .category("web_tour.tours")
            .get("l10n_ve_pos_debit_note_tour")
            .steps();
        return [
            base[0],
            base[1],
            {
                trigger: "body:not(:has(.modal)) .pos .product-screen",
                run: () => {
                    window.mfDebitNotes = [];
                    window.fiscalPrinter = {
                        isConnected: true,
                        connection: {},
                        printInvoice: async () => ({ success: false, error: "Se imprimió como factura" }),
                        printDebitNote: async (data) => {
                            window.mfDebitNotes.push(data);
                            return {
                                success: true,
                                invoiceNumber: "00000007",
                                serial: "Z1B0000001",
                                reportZ: "0001",
                            };
                        },
                    };
                },
            },
            ...base.slice(3),
            {
                trigger: ".receipt-screen, .feedback-screen",
                run: () => {
                    const [note, extra] = window.mfDebitNotes;
                    if (!note || extra) {
                        throw new Error(`Notas impresas: ${window.mfDebitNotes.length}`);
                    }
                    if (note.invoice_affected?.number !== "00000015") {
                        throw new Error("Factura afectada incorrecta");
                    }
                    if (note.lines[0].product_name !== "Gasto de envio") {
                        throw new Error(`Descripción impresa: ${note.lines[0].product_name}`);
                    }
                },
            },
        ];
    },
});
