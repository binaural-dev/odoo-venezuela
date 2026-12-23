/** @odoo-module **/
// «Conciliar» desde Apuntes contables: vuelve a ensayar el cruce al cambiar una factura o una elección.

import { Component, xml } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useRecordObserver } from "@web/model/relational_model/utils";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";

// Row fields whose change changes the result: the editable switches and lists of each credit (apply it,
// note or entry, historic or conversion adjustment), not the texts typed in them.
const CHOICE_TYPES = ["boolean", "selection"];

function choices(record) {
    const rows = record.data.plan_ids.records.map((row) =>
        Object.entries(row.fields)
            .filter(([name, field]) => CHOICE_TYPES.includes(field.type) && !field.readonly && name in row.data)
            .map(([name]) => `${name}=${row.data[name]}`)
            .join(",")
    );
    return JSON.stringify([record.data.document_ids.currentIds, rows]);
}

/**
 * «Conciliar» from Journal Items: rehearses the cross again as soon as the user changes an invoice or a
 * choice of a credit, as the «Recalculate» button did. Nothing is saved: the rehearsal is always undone.
 */
export class ReconcileAutoRehearse extends Component {
    static template = xml``;
    static props = { ...standardWidgetProps };

    setup() {
        let shown;
        useRecordObserver(async (record) => {
            const current = choices(record);
            if (shown === undefined || current === shown) {
                shown = current;
                return;
            }
            shown = current;
            await this.env.onClickViewButton({
                clickParams: { name: "action_preview", type: "object" },
                getResParams: () => ({
                    resModel: record.resModel,
                    resId: record.resId,
                    resIds: record.resIds,
                    context: record.context,
                    evalContext: record.evalContext,
                }),
            });
        });
    }
}

registry.category("view_widgets").add("l10n_ve_reconcile_auto_rehearse", {
    component: ReconcileAutoRehearse,
});
