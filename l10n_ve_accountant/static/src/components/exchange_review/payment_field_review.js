/** @odoo-module **/
// TA-88008: «Agregar» en la factura avisa el diferencial cambiario antes de cruzar.
// El servidor aplica el crédito de verdad; si nace un diferencial lo deshace y
// devuelve la acción del wizard de revisión, si no lo deja aplicado.

import { AccountPaymentField } from "@account/components/account_payment_field/account_payment_field";
import { patch } from "@web/core/utils/patch";

patch(AccountPaymentField.prototype, {
    async assignOutstandingCredit(moveId, id) {
        await this.props.record.save();
        const result = await this.orm.call(
            this.props.record.resModel,
            "l10n_ve_assign_outstanding_reviewed",
            [moveId, id],
            {},
        );
        if (result && typeof result === "object" && result.type) {
            await this.action.doAction(result, {
                onClose: () => this.props.record.model.root.load(),
            });
            return;
        }
        await this.props.record.model.root.load();
    },
});
