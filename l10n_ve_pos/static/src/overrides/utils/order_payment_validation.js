/** @odoo-module */

import OrderPaymentValidation from "@point_of_sale/app/utils/order_payment_validation";
import { patch } from "@web/core/utils/patch";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";

patch(OrderPaymentValidation.prototype, {
    /**
     * Prevents keyboard shortcuts or fast payment validation from bypassing
     * the disabled Validate button while pending change remains.
     *
     * @returns {Promise<boolean>}
     */
    async askBeforeValidation() {
        if (this.order?.hasPendingChange()) {
            this.pos.dialog.add(AlertDialog, {
                title: _t("Pending change"),
                body: _t(
                    "You must pay the exact amount or record how the change will be given before validating the order."
                ),
            });
            return false;
        }
        return super.askBeforeValidation(...arguments);
    },
});
