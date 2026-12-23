/** @odoo-module **/

import { Component, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";

export class DebitNotePopup extends Component {
    static template = "l10n_ve_pos.DebitNotePopup";
    static components = { Dialog };
    static props = {
        number: String,
        allowConcept: Boolean,
        getPayload: Function,
        close: Function,
    };

    setup() {
        this.state = useState({
            mode: this.props.allowConcept ? "concept" : "product",
            concept: "",
            amount: "",
        });
    }

    get amount() {
        return Number(String(this.state.amount).replace(",", "."));
    }

    get canConfirm() {
        return (
            this.state.mode === "product" ||
            (Boolean(this.state.concept.trim()) && this.amount > 0)
        );
    }

    confirm() {
        if (!this.canConfirm) {
            return;
        }
        this.props.getPayload({
            mode: this.state.mode,
            concept: this.state.concept.trim(),
            amount: this.amount,
        });
        this.props.close();
    }
}
