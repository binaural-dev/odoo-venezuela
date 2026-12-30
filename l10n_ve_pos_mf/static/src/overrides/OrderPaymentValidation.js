/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import OrderPaymentValidation from "@point_of_sale/app/utils/order_payment_validation";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";

/**
 * Hook del flujo de validación de pago para la máquina fiscal.
 *
 * En Odoo 20 la validación de pago corre detrás de la pantalla de
 * retroalimentación (FeedbackScreen): `shouldHideValidationBehindFeedbackScreen`
 * lanza `finalizeValidation` y navega sin esperarla. La impresión fiscal debe
 * terminar ANTES de mostrarla (si falla, la orden queda sin validar y el
 * cajero vuelve a la pantalla de productos, como en 19), así que se hace en
 * ese punto, antes de la validación estándar:
 *
 * 1. Descuento global (Estrategia A) — se normaliza antes de validar
 * 2. Impresión fiscal (offline, no requiere internet). Si falla, la venta
 *    sigue: la orden se sincroniza sin número fiscal y queda en "Pendientes
 *    por facturar", o "por verificar" si no se supo si la máquina la
 *    emitió (ver PosStore.pushToMF). #85447
 * 3. super.shouldHideValidationBehindFeedbackScreen(): el core sincroniza (con
 *    soporte offline nativo: las órdenes pendientes se guardan y se
 *    re-sincronizan)
 */
patch(OrderPaymentValidation.prototype, {
  /**
   * Override para controlar si se debe descargar la factura PDF.
   * Si la caja tiene mf_skip_invoice_pdf activado, no descarga el PDF.
   */
  shouldDownloadInvoice() {
    if (this.pos.config.mf_skip_invoice_pdf) {
      console.info("MF:: Descarga de PDF omitida por configuración");
      return false;
    }
    return super.shouldDownloadInvoice(...arguments);
  },

  async shouldHideValidationBehindFeedbackScreen() {
    if (!(await this._mfPrintBeforeValidation())) {
      const { page, params } = this.pos.defaultPage;
      this.pos.navigate(page, params);
      return false;
    }
    return super.shouldHideValidationBehindFeedbackScreen(...arguments);
  },

  /**
   * Un pago con código fiscal de divisa (20-24) sin IGTF haría que la
   * máquina anule la factura: se frena aquí, antes de imprimir, y el cajero
   * sigue en la pantalla de pago para cobrar con otro método. En
   * finalizeValidation ya es tarde: el core navega al recibo aunque devuelva
   * false. get_data_invoice repite el chequeo para "Imprimir pedido
   * pendiente". #85447
   */
  async isOrderValid(isForceValidate) {
    if (!(await super.isOrderValid(...arguments))) {
      return false;
    }
    const pos = this.pos;
    if (!pos._mfOrderGoesToFiscalPrinter(this.order)) {
      return true;
    }
    const payment = pos._mfFindForeignCodeWithoutIgtfPayment(this.order);
    if (!payment) {
      return true;
    }
    const method = payment.payment_method_id;
    pos.dialog.add(AlertDialog, {
      title: _t("Fiscal printer error"),
      body: _t(
        "The payment method “%(method)s” has a foreign currency fiscal code (%(code)s) " +
          "without IGTF, so the fiscal printer would void the invoice. Charge it with " +
          "another payment method and ask the administrator to fix this one (local " +
          "currency code 01-19 or “Apply IGTF”): it can only be changed with the register " +
          "sessions closed.",
        { method: method.name, code: method.code_fiscal_printer }
      ),
    });
    return false;
  },

  /**
   * El core de 20 abre la gaveta con `pos.openCashbox()` al validar un pago en
   * efectivo, y ese método abre la gaveta de la máquina fiscal. La factura
   * fiscal ya la abrió con su comando de gaveta (como en 19, donde el core
   * llamaba al proxy de hardware y no a `openCashbox`), así que se omite la
   * segunda apertura. `openCashbox` es lo primero que ejecuta el core, antes
   * de su primer `await`. Si no la abrió la factura (p. ej. orden operativa),
   * `pos.openCashbox` no envía nada a la gaveta fiscal durante la validación.
   */
  async finalizeValidation() {
    const order = this.order;
    const openedByInvoice = Boolean(
      order.mf_invoice_number && this.pos.has_cashbox && order.isPaidWithCash()
    );
    this.pos._mfDrawerOpenedByInvoice = openedByInvoice;
    this.pos._mfValidatingOrder = order;
    let result;
    try {
      result = super.finalizeValidation(...arguments);
    } finally {
      this.pos._mfDrawerOpenedByInvoice = false;
      this.pos._mfValidatingOrder = null;
    }
    return result;
  },

  /**
   * Normaliza el descuento global e imprime la orden en la máquina fiscal.
   * The UI is blocked with a message while the machine prints: this runs on
   * the payment screen, before the feedback screen, so without the block the
   * cashier sees nothing during the print (in 19 the print ran inside
   * `finalizeValidation`, which the core blocked).
   * @returns {Promise<boolean>} true: si la impresión falla, la validación
   * sigue y la orden queda pendiente por facturar.
   */
  async _mfPrintBeforeValidation() {
    const order = this.order;
    const pos = this.pos;

    console.info("MF:: Iniciando validación de pago fiscal", {
      orderId: order.id,
      uuid: order.uuid,
      total: order.totalDue,
    });

    // 1. Normalizar descuento global antes de validar/imprimir
    try {
      pos._applyGlobalDiscountBeforeValidation(order);
    } catch (error) {
      console.error("MF:: Error normalizando descuento global", error);
      // No bloqueamos por este error, intentamos continuar
    }

    // 2. Imprimir en máquina fiscal (offline - no requiere internet)
    if (pos._mfOrderGoesToFiscalPrinter(order)) {
      console.info("MF:: Iniciando impresión fiscal");
      pos.env.services.ui.block({ message: _t("Imprimiendo en la máquina fiscal...") });
      try {
        const response = await pos.pushToMF(order);

        if (!response || response.valid !== true) {
          // pushToMF ya mostró el error. No se detiene el PdV: la orden se
          // sincroniza sin número fiscal y queda pendiente por facturar.
          console.error("MF:: Impresión fiscal falló, la orden queda pendiente", response);
        } else {
          console.info("MF:: Impresión fiscal exitosa", {
            mf_invoice_number: order.mf_invoice_number,
            fiscal_machine: order.fiscal_machine,
          });
        }
      } catch (error) {
        console.error("MF:: Error durante impresión fiscal, la orden queda pendiente", error);
        pos.dialog.add(AlertDialog, {
          title: _t("Error de Máquina Fiscal"),
          body: error.message || _t("Error inesperado durante la impresión fiscal"),
        });
      } finally {
        pos.env.services.ui.unblock();
      }
    } else {
      console.info("MF:: Impresión fiscal omitida", {
        useFiscalMachine: pos.useFiscalMachine(),
        hasMfNumber: Boolean(order.mf_invoice_number),
      });
    }
    return true;
  },
});
