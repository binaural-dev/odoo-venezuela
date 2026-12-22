/** @odoo-module */

import { PosStore } from "@point_of_sale/app/services/pos_store";
import { patch } from "@web/core/utils/patch";

patch(PosStore.prototype, {
  // Pide al backend el IGTF cobrado en la(s) venta(s) original(es) de un
  // reembolso y se lo entrega a la orden (`refund_igtf_data`). Devuelve true
  // si la orden quedó con datos. Si la RPC falla (p. ej. sin conexión), deja
  // un aviso en consola y devuelve false: el llamador decide qué hacer.
  async loadRefundIgtf(order) {
    if (!order?.isRefund) {
      return false;
    }
    try {
      // El core carga la orden original en onMounted de la pantalla de pago,
      // DESPUÉS de su onWillStart: tras recargar la página no estaría
      // disponible. Es idempotente.
      await this.ensureRefundedOrderLoaded(order);
      // Un reembolso de Odoo 20 tiene una sola `refunded_order_id`; las
      // líneas y el dato crudo son respaldos si la relación no está resuelta.
      const originOrderIds = new Set();
      const rawId = order.refunded_order_id?.id ?? order.raw?.refunded_order_id;
      if (rawId) {
        originOrderIds.add(rawId);
      }
      for (const line of order.lines || []) {
        const id = line.refunded_orderline_id?.order_id?.id;
        if (id) {
          originOrderIds.add(id);
        }
      }
      if (!originOrderIds.size) {
        return false;
      }
      const records = await this.data.call("pos.order", "get_refund_igtf_data", [
        Array.from(originOrderIds),
      ]);
      order.refund_igtf_data = Object.fromEntries(
        (records || []).map((origin) => [origin.id, origin])
      );
      order.update_igtf();
      return true;
    } catch (error) {
      // No fatal aquí: sin datos, update_igtf() calcula el IGTF con los pagos
      // y la validación del pago lo vuelve a intentar.
      console.warn("[l10n_ve_pos_igtf] no se pudo cargar el IGTF del reembolso:", error);
      return false;
    }
  },
});
