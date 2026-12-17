/** @odoo-module **/

import { AccountPaymentField } from "@account/components/account_payment_field/account_payment_field";
import { patch } from "@web/core/utils/patch";

/**
 * Passes the alternate-currency exchange block (`l10n_ve_foreign_exchange_info`, built by
 * `account.move._compute_payments_widget_reconciled_info`) to the template, which renders it
 * next to core's company-currency exchange block.
 */
patch(AccountPaymentField.prototype, {
    getInfo() {
        const info = super.getInfo();
        const value = this.props.record.data[this.props.name];
        info.l10nVeForeignExchangeInfo = (value && value.l10n_ve_foreign_exchange_info) || {};
        return info;
    },
});
