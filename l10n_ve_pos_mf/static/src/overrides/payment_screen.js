/** @odoo-module **/

import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import { patch } from "@web/core/utils/patch";
import { ErrorPopup } from "@point_of_sale/app/errors/popups/error_popup";
import { _t } from "@web/core/l10n/translation";

patch(PaymentScreen.prototype, {
  /**
   * No se valida una orden con líneas en cantidad inválida: 0, o menos de 1
   * en un producto que se vende por unidades (ver PosStore._isInvalidQuantity).
   * Una línea en 0 no se cobra ni se descuenta del inventario, pero la máquina
   * fiscal la facturaba como una unidad y descuadraba el Reporte Z (ticket
   * 16793, Diesel Chacao, orden Tienda/0211). El aviso nombra cada línea para
   * que el cajero vea dónde se equivocó y la corrija.
   */
  async _isOrderValid(isForceValidate) {
    const invalidLines = this.pos._getInvalidQuantityLines(this.currentOrder);
    if (invalidLines.length) {
      this.popup.add(ErrorPopup, {
        title: _t("Cantidad inválida"),
        body: _t(
          "La orden tiene productos con una cantidad inválida: %s. La cantidad debe ser 1 o mayor. Corrija la cantidad o elimine esas líneas antes de validar.",
          invalidLines.map((line) => this.pos._formatInvalidQuantityLine(line)).join(", ")
        ),
      });
      return false;
    }
    return await super._isOrderValid(...arguments);
  },
});
