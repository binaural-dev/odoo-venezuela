/** @odoo-module **/

import { ControlButtons } from "@point_of_sale/app/screens/product_screen/control_buttons/control_buttons";
import { patch } from "@web/core/utils/patch";

patch(ControlButtons.prototype, {
    get debitNoteEnabled() {
        const { use_debit_note, debit_note_journal_id } = this.pos.config;
        return Boolean(use_debit_note && debit_note_journal_id);
    },
});
