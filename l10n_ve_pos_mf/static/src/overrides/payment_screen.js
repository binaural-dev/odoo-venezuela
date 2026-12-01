/** @odoo-module **/

import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import { patch } from "@web/core/utils/patch";
import { ErrorPopup } from "@point_of_sale/app/errors/popups/error_popup";
import { _t } from "@web/core/l10n/translation";

patch(PaymentScreen.prototype, {
  /**
<<<<<<< HEAD
<<<<<<< HEAD
=======
>>>>>>> 1c3f80959 ([FIX] l10n_ve_pos_mf: alerta con cantidad menor a 1)
   * No se valida una orden con líneas en cantidad inválida: 0, o menos de 1
   * en un producto que se vende por unidades (ver PosStore._isInvalidQuantity).
   * Una línea en 0 no se cobra ni se descuenta del inventario, pero la máquina
   * fiscal la facturaba como una unidad y descuadraba el Reporte Z (ticket
   * 16793, Diesel Chacao, orden Tienda/0211). El aviso nombra cada línea para
   * que el cajero vea dónde se equivocó y la corrija.
<<<<<<< HEAD
   */
  async _isOrderValid(isForceValidate) {
    const invalidLines = this.pos._getInvalidQuantityLines(this.currentOrder);
    if (invalidLines.length) {
      this.popup.add(ErrorPopup, {
        title: _t("Cantidad inválida"),
        body: _t(
          "La orden tiene productos con una cantidad inválida: %s. La cantidad debe ser 1 o mayor. Corrija la cantidad o elimine esas líneas antes de validar.",
          invalidLines.map((line) => this.pos._formatInvalidQuantityLine(line)).join(", ")
=======
   * No se valida una orden con líneas en cantidad 0. Odoo no las cobra ni las
   * descuenta del inventario, pero la máquina fiscal las facturaba como una
   * unidad y descuadraba el Reporte Z (ticket Diesel Chacao, orden
   * Tienda/0211). El cajero debe eliminar la línea o corregir la cantidad.
=======
>>>>>>> 1c3f80959 ([FIX] l10n_ve_pos_mf: alerta con cantidad menor a 1)
   */
  async _isOrderValid(isForceValidate) {
    const invalidLines = this.pos._getInvalidQuantityLines(this.currentOrder);
    if (invalidLines.length) {
      this.popup.add(ErrorPopup, {
        title: _t("Cantidad inválida"),
        body: _t(
<<<<<<< HEAD
          "La orden tiene productos con cantidad 0: %s. Elimine esas líneas o corrija la cantidad antes de validar.",
          products.join(", ")
>>>>>>> 106bc410a ([FIX] l10n_ve_mf_base,l10n_ve_pos_mf: línea en cantidad 0)
=======
          "La orden tiene productos con una cantidad inválida: %s. La cantidad debe ser 1 o mayor. Corrija la cantidad o elimine esas líneas antes de validar.",
          invalidLines.map((line) => this.pos._formatInvalidQuantityLine(line)).join(", ")
>>>>>>> 1c3f80959 ([FIX] l10n_ve_pos_mf: alerta con cantidad menor a 1)
        ),
      });
      return false;
    }
    return await super._isOrderValid(...arguments);
  },
});
