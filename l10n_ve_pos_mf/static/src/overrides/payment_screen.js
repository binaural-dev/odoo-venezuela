/** @odoo-module **/

import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import { patch } from "@web/core/utils/patch";
import { ErrorPopup } from "@point_of_sale/app/errors/popups/error_popup";
import { _t } from "@web/core/l10n/translation";

patch(PaymentScreen.prototype, {
  /**
   * No se valida una orden con líneas en cantidad 0. Odoo no las cobra ni las
   * descuenta del inventario, pero la máquina fiscal las facturaba como una
   * unidad y descuadraba el Reporte Z (ticket Diesel Chacao, orden
   * Tienda/0211). El cajero debe eliminar la línea o corregir la cantidad.
   */
  async _isOrderValid(isForceValidate) {
    const zeroQuantityLines = this.pos._getZeroQuantityLines(this.currentOrder);
    if (zeroQuantityLines.length) {
      const products = zeroQuantityLines.map((line) => line.get_full_product_name());
      this.popup.add(ErrorPopup, {
        title: _t("Productos con cantidad 0"),
        body: _t(
          "La orden tiene productos con cantidad 0: %s. Elimine esas líneas o corrija la cantidad antes de validar.",
          products.join(", ")
        ),
      });
      return false;
    }
    return await super._isOrderValid(...arguments);
  },
});
