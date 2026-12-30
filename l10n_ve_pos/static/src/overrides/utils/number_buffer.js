/** @odoo-module */

import { localization } from "@web/core/l10n/localization";

/**
 * Carga en el teclado un monto ya formateado, sin el separador de miles.
 *
 * El buffer del core es un número a medio teclear: acepta el separador decimal
 * del idioma, pero no el de miles. Con "11.249,43", los botones +10/+20/+50
 * cambian el primer "." por "," antes de sumar y leen 1124943.
 *
 * @param {Object} numberBuffer plugin `PosNumberBufferPlugin`
 * @param {string} formattedAmount monto con el formato del idioma, sin símbolo
 */
export function setBufferAmount(numberBuffer, formattedAmount) {
  const thousandsSep = localization.thousandsSep;
  numberBuffer.set(
    thousandsSep ? formattedAmount.replaceAll(thousandsSep, "") : formattedAmount
  );
}
