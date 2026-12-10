/** @odoo-module */

import OrderPaymentValidation from "@point_of_sale/app/utils/order_payment_validation";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";

patch(OrderPaymentValidation.prototype, {
  // Un reembolso con líneas reembolsadas necesita el IGTF cobrado en la venta
  // original: sin él se calcularía con los pagos, podría pasar del tope del
  // backend y la orden quedaría sin sincronizar con el dinero ya entregado.
  // Se reintenta la carga; si sigue sin datos, no se valida.
  async isOrderValid(isForceValidate) {
    const order = this.order;
    if (
      order?.isRefund &&
      !order.refund_igtf_data &&
      (order.lines || []).some((line) => line.refunded_orderline_id || line.raw?.refunded_orderline_id)
    ) {
      await this.pos.loadRefundIgtf(order);
      if (!order.refund_igtf_data) {
        this.pos.dialog.add(AlertDialog, {
          title: _t("IGTF unavailable"),
          body: _t(
            "The IGTF charged on the original sale could not be retrieved. Please try again with a connection."
          ),
        });
        return false;
      }
    }
    return super.isOrderValid(...arguments);
  },
});
