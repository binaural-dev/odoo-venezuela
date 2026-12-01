/** @odoo-module **/

import { ProductScreen } from "@point_of_sale/app/screens/product_screen/product_screen";
import { patch } from "@web/core/utils/patch";
import { ErrorPopup } from "@point_of_sale/app/errors/popups/error_popup";
import { parseFloat as oParseFloat } from "@web/views/fields/parsers";
import { localization } from "@web/core/l10n/localization";
import { _t } from "@web/core/l10n/translation";

patch(ProductScreen.prototype, {
  /**
   * Al teclear una cantidad inválida en el teclado del PdV se muestra una
   * alerta y la línea queda como estaba. Antes, teclear "0" borraba la línea
   * entera (l10n_ve_pos) y otras entradas como "0." la dejaban en 0, que la
   * máquina fiscal facturaba como una unidad (ticket 16793).
   *
   * Es inválida una cantidad menor a 1 en un producto que se vende por
   * unidades. En productos por peso, volumen, etc. sólo se alerta un "0"
   * tecleado sin decimales, para no cortar la escritura de "0,5".
   * La tecla de borrar (buffer vacío / "remove") sigue eliminando la línea, y
   * las líneas de devolución no se tocan.
   */
  async _setValue(val) {
    const selectedLine = this.currentOrder?.get_selected_orderline();
    if (
      selectedLine &&
      this.pos.numpadMode === "quantity" &&
      val !== "" &&
      val !== "remove" &&
      val !== null &&
      val !== undefined &&
      !selectedLine.refunded_orderline_id &&
      !selectedLine.comboParent
    ) {
      const text = String(val);
      let quantity = NaN;
      try {
        quantity = oParseFloat(text);
      } catch {
        // Entrada no numérica: la maneja el flujo normal.
      }
      const typingDecimals = text.includes(localization.decimalPoint) || text.includes(".");
      const invalid = Number.isFinite(quantity) && (
        this.pos._isUnitQuantityLine(selectedLine)
          ? quantity >= 0 && quantity < 1
          : this.pos.isProductQtyZero(quantity) && !typingDecimals
      );
      if (invalid) {
        this.numberBuffer.reset();
        this.popup.add(ErrorPopup, {
          title: _t("Cantidad inválida"),
          body: _t(
            "La cantidad de %s debe ser 1 o mayor (se ingresó %s). La línea se mantiene con su cantidad anterior. Para quitar el producto, elimine la línea.",
            selectedLine.get_full_product_name(),
            text
          ),
        });
        return;
      }
    }
    return await super._setValue(...arguments);
  },
});
