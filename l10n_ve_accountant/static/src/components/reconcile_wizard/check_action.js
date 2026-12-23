/** @odoo-module **/
// «Conciliar» desde Apuntes contables: «Verificar» abre la simulación en una ventana encima del plan.

import { registry } from "@web/core/registry";
import { FormViewDialog } from "@web/views/view_dialogs/form_view_dialog";

// The verification windows open (at most one): their close functions.
const openChecks = new Set();

function closeChecks() {
    for (const close of [...openChecks]) {
        close();
    }
    openChecks.clear();
}

/**
 * Opens the verification of the cross on top of the reconcile window instead of replacing it, as an
 * act_window with target "new" would. Its buttons answer with the client actions below, not with `close` or
 * `special`, which would also close the window below.
 */
function openReconcileCheck(env, action) {
    const { res_model, res_id, view_id, title } = action.params;
    closeChecks();
    const close = env.services.dialog.add(
        FormViewDialog,
        {
            resModel: res_model,
            resId: res_id,
            viewId: view_id,
            title,
            context: action.context || {},
            preventCreate: true,
            canExpand: false,
            size: "xl",
        },
        { onClose: () => openChecks.delete(close) }
    );
    openChecks.add(close);
}

registry.category("actions").add("l10n_ve_reconcile_check", openReconcileCheck);
// «Volver»: closes only the verification; the plan stays as it was.
registry.category("actions").add("l10n_ve_reconcile_back", closeChecks);
// Reconciled: closes the verification, then the next action closes the plan.
registry.category("actions").add("l10n_ve_reconcile_done", (env, action) => {
    closeChecks();
    return action.params.next;
});
