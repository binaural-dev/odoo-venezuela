/** @odoo-module **/

import { ProductScreen } from "@point_of_sale/app/screens/product_screen/product_screen";
import { makeAwaitable } from "@point_of_sale/app/utils/make_awaitable_dialog";
import { patch } from "@web/core/utils/patch";
import { DebitNotePopup } from "./debit_note_popup";

// Corrige el concepto sin pedir el permiso de precio: solo alcanza a esa línea.
patch(ProductScreen.prototype, {
    async onEditDebitConcept() {
        const order = this.pos.getOrder();
        const line = order?.debitConceptLine;
        if (!line) {
            return;
        }
        const payload = await makeAwaitable(this.dialog, DebitNotePopup, {
            number: order.debit_affected_number || "",
            allowConcept: true,
            initial: {
                concept: line.full_product_name || "",
                amount: line.price_unit,
            },
        });
        if (!payload) {
            return;
        }
        line.setUnitPrice(payload.amount);
        line.full_product_name = payload.concept;
    },
});
