/** @odoo-module **/

import { TicketScreen } from "@point_of_sale/app/screens/ticket_screen/ticket_screen";
import { patch } from "@web/core/utils/patch";

// Odoo 19: el core ya maneja el flujo completo de reembolso vía
// TicketScreen.onDoRefund (ver
// point_of_sale/static/src/app/screens/ticket_screen/ticket_screen.js:309).
// Los hooks _getToRefundDetail y _prepareRefundOrderlineOptions de Odoo 17
// ya no existen; el botón "Reembolso total" se reescribe aquí contra la
// API pública actual: getSelectedOrder(), getOrderlines() y
// getToRefundDetail() (todos ya expuestos por el propio TicketScreen).
patch(TicketScreen.prototype, {
  /**
   * Select the first line of a paid order when the selected one is missing, as
   * onClickOrder does. There is none when the order was already selected on
   * opening the screen (task 88776), and it is not in the order anymore when
   * the order was completed in the backend and its lines were reloaded with
   * other ids (task 90234). The core does not refund an order of one product
   * without it, and pos_loyalty fails reading its product.
   */
  _ensureOrderlineSelected(order) {
    if (!order?.finalized) {
      return;
    }
    const lines = order.getOrderlines();
    const selectedId = this.getSelectedOrderlineId();
    if (lines.length && !lines.some((line) => line.id == selectedId)) {
      this.state.selectedOrderlineIds[order.id] = lines[0].id;
    }
  },

  async onDoRefund() {
    this._ensureOrderlineSelected(this.getSelectedOrder());
    return await super.onDoRefund(...arguments);
  },

  onFullRefund() {
    this.numberBuffer.reset();
    const order = this.getSelectedOrder();
    if (!order) {
      return;
    }
    this._ensureOrderlineSelected(order);
    for (const orderline of order.getOrderlines()) {
      const toRefundDetail = this.getToRefundDetail(orderline);
      // Ya vinculada a una orden de reembolso destino: no tocar su cantidad.
      if (toRefundDetail.destinationOrder) {
        continue;
      }
      const refundableQty = orderline.qty - orderline.refundedQty;
      if (refundableQty <= 0) {
        continue;
      }
      toRefundDetail.qty = refundableQty;
    }
  },
});
