/** @odoo-module **/

import { TicketScreen } from "@point_of_sale/app/screens/ticket_screen/ticket_screen";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";

patch(TicketScreen.prototype, {
    async onCreateDebitNote() {
        const origin = this.getSelectedOrder();
        // Sin número fiscal en la factura, la ND quedaría sin poder imprimirse.
        if (origin && this.pos.useFiscalMachine() && !origin.mf_invoice_number) {
            this.dialog.add(AlertDialog, {
                title: _t("Nota de débito"),
                body: _t("Primero imprima la factura afectada en la máquina fiscal."),
            });
            return;
        }
        return super.onCreateDebitNote(...arguments);
    },
});
