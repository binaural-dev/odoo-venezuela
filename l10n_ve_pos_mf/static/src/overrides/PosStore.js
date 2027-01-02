/** @odoo-module **/

import { PosStore } from "@point_of_sale/app/services/pos_store";
import { patch } from "@web/core/utils/patch";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";
import { floatIsZero, roundPrecision as round_pr } from "@web/core/utils/numbers";
import { LocalOrderHistory } from "../utils/LocalOrderHistory";
import { PrintVerificationQueue } from "../utils/PrintVerificationQueue";

/**
 * Hand-off del puerto COM entre la máquina fiscal (Web Serial) y procesos
 * externos que necesitan el mismo puerto (p.ej. el VPOS de Megasoft, un
 * proceso Windows separado). Web Serial abre el puerto UNA vez y lo mantiene
 * con lock exclusivo toda la sesión, así que mientras el navegador lo tenga
 * abierto ningún otro proceso puede usarlo. Este módulo (dueño de la MF)
 * expone `withFiscalPrinterReleased()`: cede el puerto (disconnect), corre la
 * sección crítica externa y luego lo reclama con reintentos silenciosos.
 * Antes esta lógica vivía duplicada en binaural_megasoft/PosState.js.
 */
const MF_PORT_HANDOFF_GRACE_MS = 1000;
const MF_PORT_RECLAIM_MAX_ATTEMPTS = 3;
const MF_PORT_RECLAIM_RETRY_DELAY_MS = 750;

// Resolución en curso de los pedidos por verificar (una sola a la vez).
let mfResolvingVerifications = null;

/**
 * Override del PosStore para integrar la máquina fiscal vía Web Serial API.
 *
 * Migración Odoo 19 → 20:
 * - Cajero actual: pos.getCashier() → pos.accessRight.loggedCashier
 * - Descuento global (pos_discount): applyDiscount(value, type, order)
 * - Código fiscal del pago: por método y moneda del pago (payment.fiscalPrinterCode)
 *
 * Migración Odoo 17 → 19:
 * - Imports: @point_of_sale/app/store/pos_store → app/services/pos_store
 * - Popups: ErrorPopup → dialog service + AlertDialog
 * - Orden: order.uid → order.uuid, orderlines → lines,
 *   paymentlines → payment_ids, get_total_with_tax() → totalDue
 * - Refunds: toRefundLines → line.refunded_orderline_id (relación directa)
 * - Offline: el core 19 ya persiste órdenes pendientes (IndexedDB) y las
 *   re-sincroniza; se eliminó LocalOrderBuffer. LocalOrderHistory se mantiene
 *   para recuperar datos fiscales de la factura original en NC offline.
 * - El hook de flujo de validación vive en overrides/OrderPaymentValidation.js
 */
patch(PosStore.prototype, {
  /**
   * Abre la gaveta usando el comando directo a la máquina fiscal.
   * En 19 la firma es openCashbox(action) (cash in/out manual).
   * Durante la validación de una orden (`_mfValidatingOrder`) no se envía
   * nada a la gaveta fiscal: en 19 la validación no pasaba por aquí.
   */
  async openCashbox(action) {
    if (this._mfDrawerOpenedByInvoice) {
      return;
    }
    if (this._mfValidatingOrder && !this.mfOpensDrawerOnValidation(this._mfValidatingOrder)) {
      return super.openCashbox(...arguments);
    }
    const fiscalPrinter = this.getFiscalPrinter();

    if (fiscalPrinter && fiscalPrinter.isConnected && this.config.has_cashbox) {
      try {
        const result = await fiscalPrinter.openDrawer();
        if (!result.success) {
          console.error("FiscalPrinter:: Error abriendo gaveta", result.error);
        }
        return;
      } catch (error) {
        console.error("FiscalPrinter:: Error abriendo gaveta", error);
        return super.openCashbox(...arguments);
      }
    }
    return super.openCashbox(...arguments);
  },

  /**
   * Indica si validar la orden abre la gaveta por la máquina fiscal. Como en
   * 19 es falso: la gaveta la abre el comando de la factura fiscal o el
   * cash in/out manual, nunca la validación.
   * @param {PosOrder} order
   * @returns {boolean}
   */
  mfOpensDrawerOnValidation(order) {
    return false;
  },

  /**
   * Antes de pasar a la pantalla de pago, sustituye por el mínimo fiscal
   * (0,01) cualquier línea cuyo descuento (de línea o global) la haya dejado
   * en 0, para que el total y el pago ya reflejen 0,01 y la MF pueda imprimir
   * la línea (no acepta 0,00). El caso normal ya lo resuelve el override de
   * `PosOrderline.setDiscount` al aplicar el descuento; este respaldo cubre
   * órdenes cargadas/reanudadas cuyas líneas ya venían al 100%. Ticket #15105.
   */
  async pay() {
    const order = this.getOrder();
    if (order) {
      for (const line of [...(order.lines || [])]) {
        line.mfEnsureNonZeroFiscalPrice?.();
      }
    }
    return super.pay(...arguments);
  },

  /**
   * Obtiene la instancia del driver de la máquina fiscal
   * @returns {TfhkaDriver|null}
   */
  getFiscalPrinter() {
    return window.fiscalPrinter || null;
  },

  /**
   * Verifica si se debe usar la máquina fiscal
   * @returns {boolean}
   */
  useFiscalMachine() {
    const fiscalPrinter = this.getFiscalPrinter();
    return Boolean(fiscalPrinter && fiscalPrinter.isConnected);
  },

  /**
   * Si la orden va a la máquina fiscal al validar el pago. Gancho para los
   * módulos que sacan órdenes de la impresión fiscal (por ejemplo, las
   * órdenes operativas de binaural_operative_pos_mf). #85447
   */
  _mfOrderGoesToFiscalPrinter(order) {
    return this.useFiscalMachine() && !order.mf_invoice_number;
  },

  _sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  },

  /**
   * Ejecuta `criticalSection` cediendo temporalmente el puerto de la máquina
   * fiscal a un proceso externo (p.ej. el VPOS de Megasoft) que necesita el
   * mismo COM. Si la MF está conectada: la desconecta antes, corre la
   * sección, y la reclama después (reconexión silenciosa con reintentos). Si
   * la MF no está instalada/conectada, simplemente corre la sección.
   *
   * El resultado devuelto y las excepciones lanzadas por `criticalSection`
   * se propagan intactos; el reclamo del puerto ocurre siempre (finally).
   *
   * @param {() => Promise<any>} criticalSection
   * @returns {Promise<any>}
   */
  async withFiscalPrinterReleased(criticalSection) {
    const fiscalPrinter = this.getFiscalPrinter();
    // Gestionar el puerto si el driver se dice conectado O si la conexión
    // todavía retiene el puerto físico (caso: autoConnect abrió pero getStatus
    // falló → driver.isConnected=false pero el COM sigue tomado con lock). Sin
    // esto, el proceso externo (Megasoft) no podría abrir el COM ocupado.
    const shouldManagePort = Boolean(
      fiscalPrinter && (fiscalPrinter.isConnected || fiscalPrinter.connection?.port)
    );

    if (shouldManagePort) {
      try {
        await fiscalPrinter.disconnect();
      } catch (e) {
        // No abortar la sección crítica solo porque nuestra propia
        // desconexión falló; el proceso externo puede necesitar el puerto
        // igual y seguiremos intentando reclamarlo después.
        console.warn(
          "[l10n_ve_pos_mf] falló la desconexión de la máquina fiscal antes de ceder el puerto, se continúa igual",
          e
        );
      }
    }

    try {
      return await criticalSection();
    } finally {
      if (shouldManagePort) {
        const reclaimed = await this._reclaimFiscalPrinterPort(fiscalPrinter);
        if (!reclaimed) {
          this._notifyFiscalPrinterReclaimFailed();
        }
        // Reflejar el estado real en el botón de la MF (que no observa el
        // driver directamente): tras un reclaim fallido no debe seguir verde.
        this._broadcastFiscalStatus(Boolean(fiscalPrinter.isConnected));
      }
    }
  },

  /**
   * Notifica el estado de conexión de la máquina fiscal a componentes que no
   * observan el driver directamente (p.ej. FiscalPrinterButton), vía evento
   * de ventana.
   * @param {boolean} connected
   */
  _broadcastFiscalStatus(connected) {
    try {
      window.dispatchEvent(
        new CustomEvent("mf-fiscal-status", { detail: { connected: Boolean(connected) } })
      );
    } catch (_e) {
      // dispatch no debe tirar por sí mismo
    }
  },

  /**
   * Espera el margen de gracia y reintenta reconectar la máquina fiscal
   * (autoConnect silencioso, sin gesto de usuario) hasta
   * MF_PORT_RECLAIM_MAX_ATTEMPTS veces.
   * @param {Object} fiscalPrinter
   * @returns {Promise<boolean>}
   */
  async _reclaimFiscalPrinterPort(fiscalPrinter) {
    await this._sleep(MF_PORT_HANDOFF_GRACE_MS);
    for (let attempt = 1; attempt <= MF_PORT_RECLAIM_MAX_ATTEMPTS; attempt++) {
      try {
        await fiscalPrinter.connect();
        if (fiscalPrinter.isConnected) {
          return true;
        }
      } catch (e) {
        console.warn(
          `[l10n_ve_pos_mf] intento ${attempt}/${MF_PORT_RECLAIM_MAX_ATTEMPTS} de reclamar la máquina fiscal falló`,
          e
        );
      }
      if (attempt < MF_PORT_RECLAIM_MAX_ATTEMPTS) {
        await this._sleep(MF_PORT_RECLAIM_RETRY_DELAY_MS);
      }
    }
    return false;
  },

  _notifyFiscalPrinterReclaimFailed() {
    try {
      this.env.services.notification.add(
        _t(
          "No se pudo reconectar automáticamente la máquina fiscal tras la operación externa. " +
            "Verifique la conexión desde el botón de máquina fiscal antes de validar la próxima orden."
        ),
        { type: "warning", sticky: true }
      );
    } catch (_e) {
      console.warn(
        "[l10n_ve_pos_mf] no se pudo mostrar el aviso de reconexión de la máquina fiscal",
        _e
      );
    }
  },

  async applyDiscount(percent, type = "percent", order = this.getOrder(), options = {}) {
    if (!order || order.state !== "draft") {
      return;
    }

    if (order._mf_applying_global_discount) {
      return;
    }

    const discountPercent = Number(percent || 0);
    const isManualTrigger = Boolean(
      options?.mfManualTrigger || this._mf_manual_discount_trigger
    );
    const hasPendingDiscountLines = [...(order.lines || [])].some(
      (line) =>
        this._isGlobalDiscountProductLine(line) &&
        Number(line.getUnitPrice?.() ?? line.price_unit ?? 0) < 0
    );

    // Evita loops por re-disparos debounced del pos_discount cuando
    // ya normalizamos la orden al modo descuento por línea.
    if (!isManualTrigger && !hasPendingDiscountLines) {
      return;
    }

    order._mf_applying_global_discount = true;
    try {
      const result = await super.applyDiscount(percent, type, order);

      if (discountPercent <= 0) {
        this._resetGlobalDiscountOnLines(order);
        order._mf_global_discount_applied = false;
        order._mf_global_discount_meta = null;
        order._mf_last_applied_discount_percent = 0;
        return result;
      }

      this._applyGlobalDiscountBeforeValidation(order, {
        force: true,
        expectedPercent: type === "percent" ? discountPercent : null,
      });
      return result;
    } finally {
      order._mf_applying_global_discount = false;
    }
  },

  aditionalInfo(order) {
    const res = [];
    const cashier = this.accessRight.loggedCashier;
    if (cashier?.name) {
      res.push(`OPERADOR: ${cashier.name}`);
    }
    const reference = order?.pos_reference || order?.uuid || this.getOrder()?.uuid;
    if (reference) {
      res.push(`PEDIDO: ${reference}`);
    }
    return res;
  },

  get get_flag_21() {
    return this.config.flag_21;
  },

  get get_traditional_line() {
    return this.config.traditional_line;
  },

  get has_cashbox() {
    return this.config.has_cashbox;
  },

  is_same_mf(serial) {
    return true;
  },

  _mfShowError(title, body) {
    this.dialog.add(AlertDialog, { title, body });
  },

  /**
   * Devuelve las líneas de devolución de la orden (relación directa en 19)
   */
  _mfGetRefundLines(order) {
    return [...(order.lines || [])].filter((line) => line.refunded_orderline_id);
  },

  /**
   * Recupera los datos fiscales de la orden original afectada por una NC.
   * Prioridad: registro cargado en memoria → historial local (offline) →
   * RPC get_order_by_uid.
   */
  async _mfGetAffectedOrderData(order, refundLines) {
    const originalLine = refundLines[0]?.refunded_orderline_id;
    const originalOrder = originalLine?.order_id;

    if (originalOrder?.mf_invoice_number) {
      return {
        pos_reference: originalOrder.pos_reference,
        date_order: originalOrder.date_order,
        fiscal_machine: originalOrder.fiscal_machine,
        mf_invoice_number: originalOrder.mf_invoice_number,
        mf_reportz: originalOrder.mf_reportz,
        payment_lines: (originalOrder.payment_ids || []).map((p) => ({
          payment_method_code: p.fiscalPrinterCode,
          payment_method_name: p.payment_method_id?.name || "",
          amount: p.amount,
        })),
      };
    }

    const originalUid = originalOrder?.uuid || originalOrder?.pos_reference;
    if (originalUid) {
      const localOrder = LocalOrderHistory.getByUid(originalUid);
      if (localOrder) {
        return localOrder;
      }

      try {
        const response = await this.data.call("pos.order", "get_order_by_uid", [
          [],
          originalUid,
        ]);
        if (response.length > 0) {
          return response[0];
        }
      } catch (err) {
        console.error("MF error: ", err);
      }
    }

    return null;
  },

  /**
   * Indica si el método tiene un código fiscal de divisa (20-24) sin
   * apply_igtf. Con el Flag 50 en 00 la máquina rechaza el pago y anula la
   * factura; con 01 cobra un IGTF que el PdV no cobró. Sin l10n_ve_pos_igtf,
   * apply_igtf llega undefined y cuenta como inactivo. El código se lee igual
   * que en TfhkaDriver._isDivisaPaymentMethod (solo los dígitos).
   */
  _mfIsForeignCodeWithoutIgtf(paymentMethod, payment = null) {
    const code = parseInt(
      String(
        payment?.fiscalPrinterCode ?? paymentMethod?.code_fiscal_printer ?? ""
      ).replace(/\D/g, ""),
      10
    );
    const appliesIgtf = payment ? payment.appliesIgtf : paymentMethod?.apply_igtf;
    return code >= 20 && code <= 24 && !appliesIgtf;
  },

  /**
   * Primer pago de la orden que iría a la máquina con un código de divisa sin
   * IGTF. Cuenta como el filtro de payment_lines de get_data_invoice: monto
   * distinto de cero y con el signo del documento (positivo en factura,
   * negativo en nota de crédito). #85447
   */
  _mfFindForeignCodeWithoutIgtfPayment(order) {
    const isRefund = order.totalDue < 0 || this._mfGetRefundLines(order).length > 0;
    return [...(order.payment_ids || [])].find((payment) => {
      const amount = Number(payment.amount || 0);
      const wrongSign = isRefund ? amount > 0 : amount < 0;
      if (wrongSign || floatIsZero(amount, this.currency.decimal_places)) {
        return false;
      }
      return this._mfIsForeignCodeWithoutIgtf(
        payment.payment_method_id,
        "fiscalPrinterCode" in payment || "appliesIgtf" in payment ? payment : null
      );
    });
  },

  /**
   * Construye el objeto de datos de la factura para enviar a la máquina fiscal
   * @param {Object} order - Orden del POS (registro pos.order del modelo 19)
   * @returns {Promise<Object>}
   */
  async get_data_invoice(order) {
    const invoice = {
      company_id: {
        name: this.company.name,
      },
      flag_21: this.get_flag_21,
      traditional_line: this.get_traditional_line,
      has_cashbox: this.has_cashbox && order.isPaidWithCash(),
      time: Date.now(),
    };

    const client = order.getPartner();
    if (client) {
      invoice["partner_id"] = {
        vat: `${client.prefix_vat || ""}${client.vat || ""}`,
        name: this.normalizeProductName(client.name),
        address: client.street || false,
        phone: client.phone || client.mobile || false,
      };
    }

    invoice["info"] = this.aditionalInfo(order);

    // Se corta antes de hablar con la máquina: no sale FACTURA ANULADA ni se
    // consume el número fiscal. Vale para la validación del pago y para la
    // impresión de pedidos pendientes. #85447
    const foreignWithoutIgtf = this._mfFindForeignCodeWithoutIgtfPayment(order);
    if (foreignWithoutIgtf) {
      const method = foreignWithoutIgtf.payment_method_id;
      return {
        valid: false,
        message: _t(
          "The payment method “%(method)s” has a foreign currency fiscal code " +
            "(%(code)s) without IGTF, so the fiscal printer would void the invoice. " +
            "The order stays pending. Ask the administrator to fix the payment method " +
            "(local currency code 01-19 or “Apply IGTF”): it can only be changed " +
            "with the register sessions closed.",
          { method: method.name, code: method.code_fiscal_printer }
        ),
      };
    }

    const refundLines = this._mfGetRefundLines(order);
    const hasRefundLines = refundLines.length > 0;
    const total = order.totalDue;
    let affectedOrderData = null;

    if (total >= 0 && !hasRefundLines) {
      invoice["type"] = "out_invoice";
    } else {
      invoice["type"] = "out_refund";
    }

    if (invoice["type"] === "out_refund") {
      affectedOrderData = await this._mfGetAffectedOrderData(order, refundLines);

      if (!affectedOrderData) {
        return {
          valid: false,
          message: _t(
            "No se pudo recuperar la factura original para emitir la nota de credito"
          ),
        };
      }

      if (!affectedOrderData.mf_invoice_number) {
        return {
          valid: false,
          message: _t(
            "La orden original no tiene número de factura fiscal registrado"
          ),
        };
      }

      if (!this.is_same_mf(affectedOrderData.fiscal_machine)) {
        return {
          valid: false,
          message: `El documento fue impreso desde la Maquina ${affectedOrderData.fiscal_machine}`,
        };
      }

      const date = new Date(affectedOrderData.date_order);
      const format_date = date.toLocaleDateString("es-ES");

      invoice["invoice_affected"] = {
        number: affectedOrderData.mf_invoice_number,
        serial_machine: affectedOrderData.fiscal_machine,
        date: format_date,
      };
    }

    const orderLines = [...(order.lines || [])];
    if (orderLines.length > 0) {
      const vef_base = this.currency.name === "VEF" || this.currency.name === "VES";
      const foreignCurrency = this.config.foreign_currency_id;
      const decimalPlaces = vef_base
        ? this.currency.decimal_places
        : foreignCurrency?.decimal_places || this.currency.decimal_places;
      const rounding = vef_base
        ? this.currency.rounding
        : foreignCurrency?.rounding || this.currency.rounding;
      const roundAmount = (amount) => round_pr(amount, rounding);
      const isPositive = (amount) => {
        const rounded = roundAmount(amount);
        return !floatIsZero(rounded, decimalPlaces) && rounded > 0;
      };
      const isNegative = (amount) => {
        const rounded = roundAmount(amount);
        return !floatIsZero(rounded, decimalPlaces) && rounded < 0;
      };

      invoice["invoice_lines"] = orderLines.map((line) => {
        const note = line.customer_note || line.getCustomerNote?.() || "";
        if (note) {
          for (const noteLine of String(note).split("\n")) {
            invoice["info"].push(`${noteLine}`);
          }
        }

        const amount = vef_base
          ? line.price_unit
          : line.get_foreign_unit_price?.() ?? line.price_unit;

        const isFiscalMin = Boolean(line.mfIsFiscalMinLine?.());
        const taxes = line.tax_ids || [];
        const fiscalCode =
          taxes.length > 0
            ? String(taxes[0]?.fiscal_code ?? "").replace(/^t/i, "") || "0"
            : "0";

        return {
          price_unit: amount,
          discount: line.getDiscount(),
          quantity: Math.abs(line.qty),
          name: this.normalizeProductName(
            String(line.product_id?.display_name || "").replace(/^\[[^\]]*\]\s*/, "")
          ),
          code: line.product_id?.default_code,
          tax: fiscalCode,
          // Línea facturada en el mínimo fiscal (descuento 100% → subtotal 0,01),
          // reconocida por la marca o por sus datos, que sobreviven a recargar
          // la caja y a reimprimir pedidos pendientes. Ver
          // _convertOrderForDriver. #15105
          _mf_fiscal_min: isFiscalMin,
          // Unidad de los productos pesados, para imprimir la cantidad real en
          // la descripción de las líneas de mínimo fiscal. #15105
          _mf_uom_name:
            isFiscalMin && line.product_id?.to_weight
              ? this.normalizeProductName(line.product_id?.uom_id?.name || "")
              : "",
        };
      });

      invoice["payment_lines"] = [...(order.payment_ids || [])]
        .map((payment) => {
          const amount = vef_base
            ? payment.amount
            : payment.get_foreign_amount?.() ?? payment.amount;
          return {
            payment_method: payment.fiscalPrinterCode,
            amount: roundAmount(amount),
          };
        })
        .filter((line) => {
          if (!line.payment_method) {
            return false;
          }
          if (invoice.type === "out_refund") {
            return isNegative(line.amount);
          }
          return isPositive(line.amount);
        });

      // Venta con vuelto: la orden lo calcula (`change`) o el cajero lo
      // registró como un pago negativo (orden cuadrada, o el `is_change` que
      // crea el servidor). El driver consulta entonces el monto a pagar y
      // manda los pagos por lo entregado para que la máquina imprima el
      // cambio. #17095
      const posDecimals = this.currency.decimal_places;
      const hasNegativePayment = [...(order.payment_ids || [])].some((payment) => {
        const amount = Number(payment.amount || 0);
        return amount < 0 && !floatIsZero(amount, posDecimals);
      });
      invoice["has_change"] =
        invoice.type === "out_invoice" &&
        (hasNegativePayment || !floatIsZero(Number(order.change || 0), posDecimals));

      if (
        invoice.type === "out_refund" &&
        !invoice["payment_lines"].length &&
        affectedOrderData?.payment_lines?.length
      ) {
        const sourcePayments = affectedOrderData.payment_lines
          .map((line) => ({
            payment_method: line.payment_method_code || line.payment_method || false,
            amount: Math.abs(Number(line.amount || 0)),
          }))
          .filter((line) => !!line.payment_method && isPositive(line.amount));

        const refundTotal = Math.abs(
          roundAmount(
            vef_base
              ? order.totalDue
              : typeof order.get_foreign_total_with_tax === "function"
              ? order.get_foreign_total_with_tax()
              : order.totalDue
          )
        );

        if (sourcePayments.length && isPositive(refundTotal)) {
          const totalSource = sourcePayments.reduce((acc, line) => acc + line.amount, 0);
          let remaining = refundTotal;

          invoice["payment_lines"] = sourcePayments
            .map((line, index) => {
              const isLastLine = index === sourcePayments.length - 1;
              let amount =
                isLastLine || floatIsZero(totalSource, decimalPlaces)
                  ? remaining
                  : roundAmount((refundTotal * line.amount) / totalSource);

              if (amount > remaining) {
                amount = remaining;
              }

              remaining = roundAmount(remaining - amount);

              return {
                payment_method: line.payment_method,
                amount: -Math.abs(amount),
              };
            })
            .filter((line) => isNegative(line.amount));
        }
      }

      if (!invoice["payment_lines"].length) {
        return {
          valid: false,
          message: "No hay líneas de pago válidas para enviar a la máquina fiscal",
        };
      }
    }

    invoice["valid"] = true;
    return invoice;
  },

  normalizeProductName(text) {
    if (!text) return "";

    const normalized = text.normalize("NFKD");
    const noSpecialChars = normalized
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/[^\w\s]/g, " ")
      .replace(/\s+/g, " ")
      .trim();

    return noSpecialChars;
  },

  _stripHtml(text) {
    return String(text || "").replace(/<[^>]*>/g, " ");
  },

  _extractReceiptLines(fieldName) {
    const source = this._stripHtml(this.config?.[fieldName] || "")
      .split("\n")
      .map((line) => line.replace(/\r/g, "").trim())
      .filter((line) => line.length > 0);

    const lines = [];
    for (const line of source) {
      if (lines.length >= 10) {
        break;
      }
      lines.push(line.substring(0, 127));
    }
    return lines;
  },

  /**
   * Guarda los datos de la máquina fiscal en la orden
   * @param {Object} order
   * @param {Object} response - Respuesta del driver
   */
  set_data_from_fiscal_machine(order, response) {
    order.fiscal_machine = response.serial || response.serial_machine || "TFHKA-LOCAL";
    order.mf_invoice_number = response.invoiceNumber || response.invoice_number || "";
    order.mf_reportz = String(response.reportZ || response.mf_reportz || "");
  },

  /**
   * Marca la orden como "por verificar": la impresión no confirmó si la
   * máquina emitió el documento. Se guarda en la orden (se sincroniza) y en
   * la cola local que se resuelve antes de la siguiente impresión. #85447
   */
  _mfQueuePrintVerification(order, verification) {
    order.mf_print_verification = verification;
    PrintVerificationQueue.add(order.uuid, verification);
  },

  /**
   * Resuelve con la máquina los pedidos que quedaron "por verificar". Se
   * llama antes de imprimir cualquier documento, porque la verificación
   * compara los contadores de la máquina con los de antes de esa impresión.
   * Una sola resolución a la vez: una segunda llamada espera la que está en
   * curso. #85447
   *
   * Por cada pedido, según la máquina:
   * - impreso / no impreso: se aplica en el pedido y en el servidor;
   * - no respondió: el pedido sigue en la cola y se devuelve false, para no
   *   imprimir otro documento (su verificación dejaría de servir);
   * - es otra máquina: sigue en la cola hasta que vuelva a conectarse la suya;
   * - no se puede atribuir (o falló la verificación): sale de la cola, se
   *   avisa y queda para revisión manual desde el backend (asistente del
   *   pedido).
   *
   * @returns {Promise<boolean>} false si no se debe imprimir todavía
   */
  async _mfResolvePrintVerifications() {
    if (!mfResolvingVerifications) {
      mfResolvingVerifications = this._mfResolvePrintVerificationQueue()
        .catch((error) => {
          // Un error inesperado no debe frenar las ventas: los pedidos
          // marcados siguen sin reimprimirse por su marca.
          console.error("MF:: Error resolviendo los pedidos por verificar", error);
          return true;
        })
        .finally(() => {
          mfResolvingVerifications = null;
        });
    }
    return mfResolvingVerifications;
  },

  async _mfResolvePrintVerificationQueue() {
    // Por qué se frenó la última impresión (ver _mfVerificationBlockedMessage).
    this._mfVerificationBlockReason = null;
    const fiscalPrinter = this.getFiscalPrinter();
    const entries = PrintVerificationQueue.getAll();
    if (!entries.length || !fiscalPrinter?.isConnected || !fiscalPrinter.verifyDocument) {
      return true;
    }
    for (const entry of entries) {
      if (!entry.verification?.before) {
        console.error("MF:: Entrada inválida en la cola de verificación, se descarta", entry);
        PrintVerificationQueue.remove(entry.uuid);
        continue;
      }
      let resolved = entry.resolved;
      if (!resolved) {
        let result;
        try {
          result = await fiscalPrinter.verifyDocument(entry.verification);
        } catch (error) {
          console.error("MF:: Falló la verificación de la impresión", entry.uuid, error);
          result = { printed: null, reason: "unattributable" };
        }
        if (result?.printed !== true && result?.printed !== false) {
          // Sin respuesta, o con una NC/ND abierta que el "7" no cerró: la
          // máquina tampoco podría imprimir el documento nuevo.
          if (result?.reason === "no_response" || result?.reason === "document_open") {
            this._mfVerificationBlockReason = result.reason;
            return false;
          }
          if (result?.reason === "other_printer") {
            continue;
          }
          PrintVerificationQueue.remove(entry.uuid);
          this._mfShowError(
            _t("Fiscal print to verify"),
            _t(
              "The fiscal printer could not confirm whether order %(order)s was printed. " +
                "Check it on the fiscal printer and resolve it from the order in the backend.",
              { order: this._mfOrderLabel(entry.uuid) }
            )
          );
          continue;
        }
        resolved = {
          printed: result.printed,
          invoiceNumber: result.invoiceNumber || "",
          serial: result.serial || "",
          reportZ: result.reportZ || "",
        };
        PrintVerificationQueue.markResolved(entry.uuid, resolved);
      }
      if (await this._mfApplyPrintVerification(entry.uuid, resolved)) {
        PrintVerificationQueue.remove(entry.uuid);
      }
    }
    return true;
  },

  /**
   * Aviso cuando la verificación de un pedido anterior frena la impresión:
   * con un documento abierto hay que reiniciar la máquina, no revisar el
   * cable. #85447
   * @param {boolean} [retry] - Botón de pedidos pendientes: se reintenta a mano
   */
  _mfVerificationBlockedMessage(retry = false) {
    if (this._mfVerificationBlockReason === "document_open") {
      return retry
        ? _t(
            "The fiscal printer has a document open that it could not close while verifying " +
              "a previous order. Restart the fiscal printer and try again."
          )
        : _t(
            "The fiscal printer has a document open that it could not close while verifying " +
              "a previous order. Restart the fiscal printer. This order was not printed and " +
              "stays pending."
          );
    }
    return retry
      ? _t(
          "The fiscal printer did not respond while verifying a previous order. Try again when it responds."
        )
      : _t(
          "The fiscal printer did not respond while verifying a previous order. " +
            "This order was not printed and stays pending."
        );
  },

  _mfOrderLabel(uuid) {
    const order = this.models["pos.order"].getBy("uuid", uuid);
    return order?.pos_reference || order?.name || uuid;
  },

  /**
   * Aplica el resultado de la verificación a la orden local (si está
   * cargada) y en el servidor. Devuelve false si el servidor no lo pudo
   * guardar (sin conexión, o la orden aún no se sincronizó): la entrada
   * queda con el resultado para reintentar sin volver a verificar.
   */
  async _mfApplyPrintVerification(uuid, resolved) {
    const order = this.models["pos.order"].getBy("uuid", uuid);
    const previous = order && {
      fiscal_machine: order.fiscal_machine,
      mf_invoice_number: order.mf_invoice_number,
      mf_reportz: order.mf_reportz,
      mf_print_verification: order.mf_print_verification,
    };
    if (order) {
      if (resolved.printed && !order.mf_invoice_number) {
        this.set_data_from_fiscal_machine(order, resolved);
      }
      order.mf_print_verification = false;
    }
    let saved;
    try {
      saved = await this.data.call("pos.order", "mf_resolve_print_verification", [
        uuid,
        resolved,
      ]);
    } catch (error) {
      console.warn("MF:: No se pudo guardar la verificación de la impresión", uuid, error);
      return false;
    }
    if (saved?.manual_review) {
      // El servidor no aceptó el número (otra máquina, anterior a la foto o
      // de otro documento): el pedido sigue por verificar y sin número, y lo
      // resuelve el gerente con el asistente. Sale de la cola. #85447
      if (order) {
        order.fiscal_machine = previous.fiscal_machine;
        order.mf_invoice_number = previous.mf_invoice_number;
        order.mf_reportz = previous.mf_reportz;
        order.mf_print_verification = previous.mf_print_verification;
      }
      this._mfShowError(
        _t("Fiscal print to verify"),
        _t(
          "The fiscal printer reported order %(order)s as printed, but its fiscal number was " +
            "not applied: %(reason)s It stays to verify: resolve it from the order in the backend.",
          { order: this._mfOrderLabel(uuid), reason: saved.reason || "" }
        )
      );
      return true;
    }
    return saved;
  },

  /**
   * Envía la orden a la máquina fiscal
   * @param {Object} order
   * @returns {Promise<Object>}
   */
  async pushToMF(order) {
    try {
      const fiscalPrinter = this.getFiscalPrinter();

      if (!fiscalPrinter || !fiscalPrinter.isConnected) {
        throw {
          valid: false,
          message:
            "Máquina fiscal no conectada. Haz clic en el botón de impresora para conectar.",
          printer_connection: false,
        };
      }

      // Antes de emitir otro documento, resolver los que quedaron sin
      // confirmar: su verificación compara contadores de la máquina. Puede
      // ser esta misma orden, si se vuelve a validar después de que el
      // servidor rechazó la sincronización. #85447
      const canPrint = await this._mfResolvePrintVerifications();
      if (order.mf_invoice_number) {
        // Era esta orden y la máquina la emitió: no se reimprime.
        return { valid: true, message: "", printer_connection: true };
      }
      if (order.mf_print_verification) {
        throw {
          valid: false,
          message: _t(
            "It is not known whether the fiscal printer printed this order, so it is not " +
              "printed again: it stays pending until it is verified."
          ),
          printer_connection: true,
        };
      }
      if (!canPrint) {
        throw {
          valid: false,
          message: this._mfVerificationBlockedMessage(),
          printer_connection: true,
        };
      }

      // Construir datos de la factura
      const data = await this.get_data_invoice(order);
      if (!data["valid"]) {
        throw { valid: false, message: data["message"] };
      }

      // Convertir formato de Odoo a formato del driver
      const driverOrder = this._convertOrderForDriver(order, data);

      // Enviar a imprimir según tipo de documento
      let response;
      if (data.type === "out_invoice") {
        response = await fiscalPrinter.printInvoice(driverOrder);
      } else if (data.type === "out_refund") {
        response = await fiscalPrinter.printCreditNote(driverOrder);
      } else if (data.type === "out_debit") {
        response = await fiscalPrinter.printDebitNote(driverOrder);
      } else {
        response = {
          success: false,
          error: `Tipo de documento no soportado: ${data.type}`,
        };
      }

      if (!response.success) {
        if (response.printed === null && response.verification) {
          // No se sabe si la máquina lo emitió: queda por verificar y no se
          // debe volver a imprimir hasta resolverlo.
          this._mfQueuePrintVerification(order, response.verification);
        }
        throw {
          valid: false,
          message: response.error || "Error al imprimir en la máquina fiscal",
          printer_connection: true,
        };
      }

      // Aviso: descuento global POS excedió subtotal y fue clampeado a 100%
      if (response.global_clamped) {
        const amount = Number(response.global_discount_amount || 0);
        const appliedRate = Number(response.global_discount_rate || 0).toFixed(2);
        this._mfShowError(
          _t("Aviso de descuento"),
          _t(
            `El descuento global (${amount.toFixed(2)} Bs) excede el subtotal de las líneas. ` +
              `Se aplicó el máximo permitido (${appliedRate}%) en el comprobante.`
          )
        );
      }

      // Guardar datos de la MF en la orden
      this.set_data_from_fiscal_machine(order, response);
      LocalOrderHistory.add({
        uid: order.uuid,
        pos_reference: order.pos_reference,
        date_order: order.date_order,
        fiscal_machine: order.fiscal_machine,
        mf_invoice_number: order.mf_invoice_number,
        mf_reportz: order.mf_reportz,
        payment_lines: [...(order.payment_ids || [])].map((p) => ({
          payment_method_code: p.fiscalPrinterCode,
          payment_method_name: p.payment_method_id?.name || "",
          amount: p.amount,
        })),
      });

      return {
        valid: true,
        message: "",
        printer_connection: true,
      };
    } catch (err) {
      console.error("MF error: ", err);

      if (err?.valid === false) {
        this._mfShowError(
          _t("Error de Máquina Fiscal"),
          _t(err.message || "Error interno de la máquina fiscal")
        );
        return err;
      }

      // Un error inesperado (por ejemplo, al armar los datos de la factura)
      // también se avisa: la venta sigue y queda pendiente por facturar, y
      // el cajero tiene que saberlo antes del cierre. #85447
      const message = _t(
        "Unexpected error while printing on the fiscal printer. The order stays pending " +
          "to invoice. Detail: %(error)s",
        { error: err?.message || String(err) }
      );
      this._mfShowError(_t("Error de Máquina Fiscal"), message);
      return { valid: false, message, printer_connection: true };
    }
  },

  /**
   * Aplica un descuento porcentual a un precio base.
   * (Estrategia A del documento DISCOUNT_STRATEGY.md)
   *
   * @param {number} unitPrice - Precio base antes del descuento
   * @param {number} percent - Porcentaje a descontar (0-100)
   * @returns {number} Precio neto redondeado
   */
  _applyDiscount(unitPrice, percent) {
    const value = Number(unitPrice || 0) * (1 - Number(percent || 0) / 100);
    return round_pr(value, this.currency?.rounding || 0.01);
  },

  /**
   * Descripción para la MF de una línea de mínimo fiscal con cantidad
   * fraccionaria. La MF la recibe como 1 × 0,01, así que la cantidad real de
   * la orden se antepone al nombre para que quede impresa:
   * "CANT 1,25 KG - PRODUCTO". Va al inicio para que, si el nombre es largo,
   * se trunque el nombre y no la cantidad. Ticket #15105.
   */
  _mfFiscalMinProductName(line) {
    const qty = Math.abs(Number(line.quantity || 0));
    const qtyText = qty
      .toFixed(3)
      .replace(/\.?0+$/, "")
      .replace(".", ",");
    const uom = line._mf_uom_name ? ` ${String(line._mf_uom_name).toUpperCase()}` : "";
    return `CANT ${qtyText}${uom} - ${line.name || ""}`.trim();
  },

  _isGlobalDiscountProductLine(line) {
    const discountProduct = this.config?.discount_product_id;
    const discountProductId = Array.isArray(discountProduct)
      ? discountProduct[0]
      : discountProduct?.id;
    if (!discountProductId) {
      return false;
    }
    return Number(line.product_id?.id || 0) === Number(discountProductId);
  },

  /**
   * Resetea el descuento de TODAS las líneas positivas a 0%.
   */
  _resetGlobalDiscountOnLines(order) {
    for (const line of [...(order.lines || [])]) {
      if (this._isGlobalDiscountProductLine(line)) {
        continue;
      }
      if (typeof line.setDiscount === "function") {
        line.setDiscount(0);
      } else {
        line.discount = 0;
      }
    }
  },

  /**
   * Infiere el porcentaje de descuento global tecleado por el usuario.
   * Ver DISCOUNT_STRATEGY.md (Estrategia A).
   *
   * @returns {{ discountLines: Array, pendingDiscountAmount: number, inferredPercent: number, clamped: boolean }|null}
   */
  _inferGlobalDiscountPercent(order) {
    const allLines = [...(order.lines || [])];
    const discountLines = [];
    let pendingDiscountAmount = 0;
    let currentDiscountedTotal = 0;

    for (const line of allLines) {
      const quantity = Math.abs(Number(line.getQuantity?.() ?? line.qty ?? 0));
      if (!quantity) {
        continue;
      }

      const unitPrice = Number(line.getUnitPrice?.() ?? line.price_unit ?? 0);

      if (this._isGlobalDiscountProductLine(line)) {
        if (unitPrice < 0) {
          pendingDiscountAmount += Math.abs(unitPrice * quantity);
          discountLines.push(line);
        }
        continue;
      }

      const lineDiscount = Number(line.getDiscount?.() ?? line.discount ?? 0);
      const netAfterLineDiscount = this._applyDiscount(unitPrice, lineDiscount);
      currentDiscountedTotal += Math.abs(netAfterLineDiscount * quantity);
    }

    if (pendingDiscountAmount <= 0) {
      return null;
    }

    let inferredPercent = 100;
    let clamped = true;
    if (currentDiscountedTotal > 0) {
      const rawRate = (pendingDiscountAmount / currentDiscountedTotal) * 100;
      inferredPercent = rawRate > 100 ? 100 : round_pr(rawRate, 0.01);
      clamped = rawRate > 100;
    }

    return { discountLines, pendingDiscountAmount, inferredPercent, clamped };
  },

  _applyGlobalDiscountBeforeValidation(order, { force = false, expectedPercent = null } = {}) {
    if (!order || order.state !== "draft") {
      return order?._mf_global_discount_meta || null;
    }

    const hasPendingDiscountLines = [...(order.lines || [])].some(
      (line) =>
        this._isGlobalDiscountProductLine(line) &&
        Number(line.getUnitPrice?.() ?? line.price_unit ?? 0) < 0
    );

    if (!force && order._mf_global_discount_applied && !hasPendingDiscountLines) {
      return order._mf_global_discount_meta || null;
    }

    if (!hasPendingDiscountLines) {
      return order._mf_global_discount_meta || null;
    }

    // Inferir el % real ANTES de tocar ninguna línea
    const inference = this._inferGlobalDiscountPercent(order);
    if (!inference) {
      return order._mf_global_discount_meta || null;
    }

    // En la aplicación manual se usa el % que tecleó el cajero. Inferirlo del
    // monto de pos_discount falla si hay líneas en el mínimo fiscal: el monto
    // se calcula sobre su subtotal de 0,01 y la base de la inferencia no
    // coincide (p.ej. un 50% tras un global de 100% salía 0,01%). #15105
    const appliedPercent =
      expectedPercent != null
        ? Math.min(Math.max(Number(expectedPercent) || 0, 0), 100)
        : inference.inferredPercent;
    const appliedClamped = expectedPercent != null ? false : inference.clamped;

    // Remover primero las líneas de descuento global para que
    // globalDiscountPc sea 0 antes de modificar líneas y evitar
    // re-disparos del debounce de pos_discount.
    //
    // Se usa `line.delete()` (borrado síncrono, igual que hace el propio
    // `pos_discount` con sus líneas de descuento) y NO `order.removeOrderline()`:
    // este último lo sobreescribe `binaural_pos_hr` como método ASYNC que, con
    // `pos_remove_orderline_require_supervisor_key`, abre un popup de supervisor
    // y sólo elimina la línea tras el PIN. Como aquí no se espera esa promesa,
    // la línea de descuento nunca se eliminaba: `globalDiscountPc` seguía ≠ 0 y
    // el `setDiscount()` de más abajo re-disparaba el debounce de `pos_discount`
    // → re-entrada infinita en applyDiscount → popups de supervisor apilados que
    // congelaban la caja (pantalla negra). Estas líneas son gestionadas por el
    // sistema, no por el cajero, así que su borrado no debe pasar por el gate.
    for (const line of inference.discountLines) {
      line.delete();
    }

    // Resetear todas las líneas a 0% para aplicar la tasa sobre precios crudos
    this._resetGlobalDiscountOnLines(order);

    const positiveLines = [...(order.lines || [])].filter((line) => {
      const quantity = Math.abs(Number(line.getQuantity?.() ?? line.qty ?? 0));
      const unitPrice = Number(line.getUnitPrice?.() ?? line.price_unit ?? 0);
      return quantity > 0 && unitPrice >= 0;
    });

    // Base del descuento con el precio real, ANTES de aplicarlo: con un global
    // del 100% `setDiscount` sustituye el precio por el mínimo fiscal (0,01) y
    // el monto informativo (DESC. GLOBAL) saldría como Σ 0,01 × cantidad.
    // Ticket #15105.
    let rawTotal = 0;
    for (const line of positiveLines) {
      const quantity = Math.abs(Number(line.getQuantity?.() ?? line.qty ?? 0));
      const unitPrice = Number(line.getUnitPrice?.() ?? line.price_unit ?? 0);
      rawTotal += Math.abs(unitPrice * quantity);
    }

    for (const line of positiveLines) {
      if (typeof line.setDiscount === "function") {
        line.setDiscount(appliedPercent);
      } else {
        line.discount = appliedPercent;
      }
    }

    const correctedAmount = round_pr(
      (rawTotal * appliedPercent) / 100,
      this.currency?.rounding || 0.01
    );

    order._mf_global_discount_applied = true;
    order._mf_global_discount_meta = {
      global_discount_amount: correctedAmount,
      global_discount_rate: appliedPercent,
      global_clamped: appliedClamped,
    };
    order._mf_last_applied_discount_percent = Number(
      appliedPercent ?? 0
    );

    return order._mf_global_discount_meta;
  },

  /**
   * Convierte la orden de Odoo al formato esperado por el driver.
   * (Estrategia A: ver DISCOUNT_STRATEGY.md)
   *
   * @param {Object} order
   * @param {Object} invoiceData
   * @returns {Object}
   */
  _convertOrderForDriver(order, invoiceData) {
    const preAppliedMeta = order?._mf_global_discount_meta || null;
    let globalDiscountAmount = Number(preAppliedMeta?.global_discount_amount || 0);
    let globalRate = Number(preAppliedMeta?.global_discount_rate || 0);
    let globalClamped = Boolean(preAppliedMeta?.global_clamped);
    const POSITIVE_LINES = [];
    const allLines = invoiceData.invoice_lines || [];

    for (const line of allLines) {
      const priceUnit = Number(line.price_unit || 0);
      if (priceUnit < 0) {
        if (!preAppliedMeta) {
          globalDiscountAmount += Math.abs(priceUnit);
        }
        continue;
      }
      POSITIVE_LINES.push(line);
    }

    if (!preAppliedMeta) {
      let positiveBaseSum = 0;
      for (const line of POSITIVE_LINES) {
        const priceUnit = Number(line.price_unit || 0);
        const quantity = Math.abs(Number(line.quantity || 1));
        const lineDiscount = Number(line.discount || 0);
        const netAfterLineDiscount = this._applyDiscount(priceUnit, lineDiscount);
        positiveBaseSum += Math.abs(netAfterLineDiscount * quantity);
      }

      globalRate = 0;
      globalClamped = false;
      if (globalDiscountAmount > 0 && positiveBaseSum > 0) {
        const rawRate = (globalDiscountAmount / positiveBaseSum) * 100;
        if (rawRate > 100) {
          globalRate = 100;
          globalClamped = true;
        } else {
          globalRate = rawRate;
        }
      }
    }

    const lines = POSITIVE_LINES.map((line) => {
      // Línea de mínimo fiscal (descuento 100% → subtotal de línea 0,01 en
      // Odoo con la cantidad intacta): la MF arma cada línea como
      // precio × cantidad con 2 decimales y no puede repartir 0,01 entre N
      // unidades. Con cantidad entera se manda N × 0,01 más un descuento por
      // monto sobre el ítem de (N − 1) × 0,01 (`q-` en el driver): la línea
      // fiscal suma 0,01, el cierre 199 cuadra y la MF imprime la cantidad
      // real. Ticket #15105.
      if (line._mf_fiscal_min) {
        const qty = Math.abs(Number(line.quantity || 0));
        const wholeQty = Math.round(qty);
        if (wholeQty >= 1 && Math.abs(qty - wholeQty) < 1e-9) {
          return {
            product_name: line.name,
            product_code: line.code || line.default_code,
            price_unit: 0.01,
            quantity: wholeQty,
            fiscal_code: line.tax,
            discount: 0,
            discount_amount: round_pr((wholeQty - 1) * 0.01, 0.01),
          };
        }
        // Cantidad fraccionaria (productos pesados): no se sabe cómo redondea
        // la MF 0,01 × cantidad, así que va como 1 × 0,01 con la cantidad
        // real en la descripción.
        return {
          product_name: this._mfFiscalMinProductName(line),
          product_code: line.code || line.default_code,
          price_unit: 0.01,
          quantity: 1,
          fiscal_code: line.tax,
          discount: 0,
        };
      }
      const priceUnit = Number(line.price_unit || 0);
      const lineDiscount = Number(line.discount || 0);
      const netAfterLineDiscount = this._applyDiscount(priceUnit, lineDiscount);
      const finalUnitPrice = preAppliedMeta
        ? netAfterLineDiscount
        : this._applyDiscount(netAfterLineDiscount, globalRate);
      return {
        product_name: line.name,
        product_code: line.code || line.default_code,
        price_unit: finalUnitPrice,
        quantity: line.quantity,
        fiscal_code: line.tax, // 0=Exento, 1=General, 2=Reducido, 3=Adicional
        discount: 0,
      };
    });

    const payment_lines = (invoiceData.payment_lines || []).map((payment) => ({
      payment_method_code: payment.payment_method,
      amount: Math.abs(payment.amount),
    }));

    return {
      partner: invoiceData.partner_id || null,
      lines: lines,
      payment_lines: payment_lines,
      flag_21: invoiceData.flag_21 || this.get_flag_21 || "00",
      has_cashbox: invoiceData.has_cashbox || false,
      has_change: Boolean(invoiceData.has_change),
      additional_lines: invoiceData.info || [],
      invoice_affected: invoiceData.invoice_affected || null,
      global_discount_amount: globalDiscountAmount,
      global_discount_rate: globalRate,
      global_clamped: globalClamped,
      header_lines: this._extractReceiptLines("receipt_header"),
      footer_lines: this._extractReceiptLines("receipt_footer"),
    };
  },
});
