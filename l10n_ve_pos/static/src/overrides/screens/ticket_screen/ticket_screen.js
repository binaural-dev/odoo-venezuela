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
  onFullRefund() {
    this.numberBuffer.reset();
    const order = this.getSelectedOrder();
    if (!order) {
      return;
    }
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

  // Un reembolso lleva la posición fiscal de la orden que reembolsa (ticket
  // 16974). onDoRefund del core la copia del origen y justo después llama a
  // este método: si la orden destino no tiene cliente, setPartner ->
  // updatePricelistAndFiscalPosition la recalcula con la del cliente o con la
  // posición por defecto de la caja, y la NC sale con otra posición fiscal.
  // Se restaura la del origen (también `false`, si el origen no tenía).
  setPartnerToRefundOrder(partner, destinationOrder) {
    const fiscalPosition = destinationOrder.fiscal_position_id;
    const result = super.setPartnerToRefundOrder(...arguments);
    if (destinationOrder.fiscal_position_id !== fiscalPosition) {
      destinationOrder.fiscal_position_id = fiscalPosition;
    }
    return result;
  },
});
