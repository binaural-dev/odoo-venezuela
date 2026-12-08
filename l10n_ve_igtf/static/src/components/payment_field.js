/** @odoo-module **/

import { AccountPaymentField } from "@account/components/account_payment_field/account_payment_field";
import { patch } from "@web/core/utils/patch";

patch(AccountPaymentField.prototype, {
  setup() {
    super.setup();
  },
  async assignOutstandingCredit(moveId, id) {
    // Ticket 88205: un anticipo en Bs abre el wizard «Ajuste de Conversión de moneda alterna» en vez de aplicarse directo.
    const info = this.props.record.data[this.props.name];
    const line = ((info && info.content) || []).find((l) => l.id === id);
    if (line && line.revalorize_wizard) {
      await this.props.record.save();
      const action = await this.orm.call(
        this.props.record.resModel,
        "action_open_revalorize_wizard",
        [moveId, id],
        {},
      );
      this.action.doAction(action, {
        onClose: () => this.props.record.model.root.load(),
      });
      return;
    }
    return super.assignOutstandingCredit(moveId, id);
  },
  async removeMoveReconcile(moveId, partialId) {
    this.popover.close();
    let wizard = false;
    wizard = await this.orm.call(
      this.props.record.resModel,
      "js_remove_outstanding_partial",
      [moveId, partialId],
      {},
    );
    if (wizard && typeof wizard === "object") {
      this.action.doAction(wizard);
    }
    await this.props.record.model.root.load();
  },
});