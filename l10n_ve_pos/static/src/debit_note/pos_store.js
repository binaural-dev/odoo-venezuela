/** @odoo-module **/

import { PosStore } from "@point_of_sale/app/services/pos_store";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";

patch(PosStore.prototype, {
    async addLineToOrder(vals, order, opts = {}, configure = true) {
        const concept = this.config.debit_note_product_id;
        const template = vals.product_tmpl_id?.id ?? vals.product_tmpl_id;
        // Oculto en la lista, pero un código de barras todavía lo alcanza.
        // Los reembolsos sí pueden llevarlo: devuelven una nota de débito.
        if (
            concept &&
            template === concept.product_tmpl_id?.id &&
            !order.debit_origin_order_id &&
            !vals.refunded_orderline_id
        ) {
            this.dialog.add(AlertDialog, {
                title: _t("Nota de débito"),
                body: _t("Este producto solo se usa en una nota de débito."),
            });
            return;
        }
        return super.addLineToOrder(vals, order, opts, configure);
    },
});
