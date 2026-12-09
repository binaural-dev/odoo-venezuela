/** @odoo-module **/
// TA-88008: al cruzar una línea del extracto con apuntes, avisar el diferencial
// cambiario antes de guardarlo. Mismo método del núcleo enterprise con una sola
// diferencia: se llama a `l10n_ve_set_line_reviewed` (que aplica, y si nace un
// diferencial lo deshace y devuelve el wizard de revisión).

import { BankRecButtonList } from "@account_accountant/components/bank_reconciliation/button_list/button_list";
import { BankRecSelectCreateDialog } from "@account_accountant/components/bank_reconciliation/search_dialog/search_dialog";
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";

patch(BankRecButtonList.prototype, {
    reconcileOnReconcileLine() {
        const context = {
            kanban_view_ref: "account_accountant.view_account_move_line_kanban_bank_rec_widget",
            list_view_ref: "account_accountant.view_account_move_line_list_bank_rec_widget",
            search_view_ref: "account_accountant.view_account_move_line_search_bank_rec_widget",
            preferred_aml_value: -this.props.suspenseAccountLine.amount_currency,
            preferred_aml_currency_id: this.props.suspenseAccountLine.currency_id.id,
            ...(this.statementLineData.partner_id
                ? { search_default_partner_id: this.statementLineData.partner_id.id }
                : {}),
        };
        const refresh = async () => {
            await this.bankReconciliation.computeReconcileLineCountPerPartnerId(
                this.env.model.root.records
            );
            this.props.statementLine.load();
            this.bankReconciliation.reloadChatter();
            this.restoreFocus();
        };

        this.addDialog(
            BankRecSelectCreateDialog,
            {
                title: _t("Search: Journal Items to Match"),
                noCreate: true,
                domain: this.getReconcileButtonDomain(),
                resModel: "account.move.line",
                size: "xl",
                context: context,
                onSelected: async (moveLines) => {
                    const result = await this.orm.call(
                        "account.bank.statement.line",
                        "l10n_ve_set_line_reviewed",
                        [this.statementLineData.id, moveLines]
                    );
                    if (result && typeof result === "object" && result.type) {
                        await this.action.doAction(result, { onClose: refresh });
                        return;
                    }
                    await refresh();
                },
                suspenseAccountLine: this.props.suspenseAccountLine,
                reference: this.statementLineData.payment_ref,
                date: this.statementLineData.date,
            },
            {
                onClose: () => {
                    this.restoreFocus();
                },
            }
        );
    },
});
