/** @odoo-module **/

import { Component, proxy, useProps, t } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { formatFloat } from "@web/views/fields/formatters";

export class DebitNotePopup extends Component {
    static template = "l10n_ve_pos.DebitNotePopup";
    static components = { Dialog };
    props = useProps({
        number: t.string(),
        allowConcept: t.boolean(),
        // Presente al corregir un concepto ya agregado.
        initial: t.object().optional(),
        getPayload: t.function(),
        close: t.function(),
    });

    setup() {
        this.state = proxy({
            mode: this.props.initial || this.props.allowConcept ? "concept" : "product",
            concept: this.props.initial?.concept || "",
            // Monto en céntimos, solo dígitos: se llena de derecha a izquierda.
            cents: String(Math.round((this.props.initial?.amount || 0) * 100) || ""),
        });
    }

    get amount() {
        return Number(this.state.cents) / 100;
    }

    get formattedAmount() {
        return this.state.cents ? formatFloat(this.amount, { digits: [false, 2] }) : "";
    }

    // Los dígitos siempre entran por la derecha, aunque se toque en medio.
    moveCaretToEnd(ev) {
        const { value, selectionStart, selectionEnd } = ev.target;
        if (selectionStart === selectionEnd) {
            ev.target.setSelectionRange(value.length, value.length);
        }
    }

    onAmountInput(ev) {
        this.state.cents = ev.target.value.replace(/\D/g, "").replace(/^0+/, "").slice(0, 13);
        // Se reescribe a mano: si los dígitos no cambian, OWL no repinta.
        ev.target.value = this.formattedAmount;
        ev.target.setSelectionRange(ev.target.value.length, ev.target.value.length);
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
