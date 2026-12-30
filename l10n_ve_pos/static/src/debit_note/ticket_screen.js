/** @odoo-module **/

import { TicketScreen } from "@point_of_sale/app/screens/ticket_screen/ticket_screen";
import { makeAwaitable } from "@point_of_sale/app/utils/make_awaitable_dialog";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { DebitNotePopup } from "./debit_note_popup";

patch(TicketScreen.prototype, {
    canCreateDebitNote(order) {
        return Boolean(
            this.pos.config.use_debit_note &&
                this.pos.config.debit_note_journal_id &&
                order?.finalized &&
                !order.debit_origin_order_id &&
                !order._hasRefundLines()
        );
    },

    async onCreateDebitNote() {
        const origin = this.getSelectedOrder();
        if (!this.canCreateDebitNote(origin)) {
            return;
        }
        let data;
        try {
            // Requiere conexión: el servidor valida el estado de la factura.
            data = await this.pos.data.call("pos.order", "get_debit_note_data", [origin.id]);
        } catch (error) {
            this.dialog.add(AlertDialog, {
                title: _t("Nota de débito"),
                body:
                    error.data?.message ||
                    _t("No se pudo consultar la factura. Revise la conexión."),
            });
            return;
        }
        const product = this.pos.config.debit_note_product_id;
        const payload = await makeAwaitable(this.dialog, DebitNotePopup, {
            number: data.number,
            allowConcept: Boolean(product),
        });
        if (!payload) {
            return;
        }
        const order = this.pos.addNewOrder();
        order.debit_origin_order_id = origin;
        order.debit_rate = data.rate;
        order.debit_affected_number = data.number;
        order.foreign_currency_rate = data.rate;
        order.setPartner(this.pos.models["res.partner"].get(data.partner_id));
        if (payload.mode === "concept") {
            const line = await this.pos.addLineToOrder(
                { product_tmpl_id: product.product_tmpl_id, price_unit: payload.amount, qty: 1 },
                order,
                {},
                false
            );
            line.full_product_name = payload.concept;
        }
        this.pos.navigate("ProductScreen", { orderUuid: order.uuid });
    },
});
