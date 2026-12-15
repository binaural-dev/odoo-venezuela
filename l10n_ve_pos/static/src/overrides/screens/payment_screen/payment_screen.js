/** @odoo-module */

import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { useService } from "@web/core/utils/hooks";
import { SelectionPopup } from "@point_of_sale/app/components/popups/selection_popup/selection_popup";
import { useEnv, onWillStart } from "@odoo/owl";
import { makeAwaitable } from "@point_of_sale/app/utils/make_awaitable_dialog";
import { GT } from "@point_of_sale/app/utils/numbers";
import { setBufferAmount } from "@l10n_ve_pos/overrides/utils/number_buffer";

// New orders are now associated with the current table, if any.
patch(PaymentScreen.prototype, {

  setup(){
    super.setup(...arguments)
    this.utils = useEnv().utils;
    this.dialog = useService("dialog");
    this.orm = useService("orm");
    // For a refund, prefetch (before the screen renders) the exact rate the
    // original order's foreign tender used, so foreign refund payment lines
    // mirror the original payment to the cent (see pos_order.getRefundForeignRate).
    onWillStart(async () => {
      await this._prefetchRefundForeignRate();
    });
  },
  async _prefetchRefundForeignRate() {
    const order = this.currentOrder;
    if (!order || !order.isRefund) {
      return;
    }
    const originOrderIds = new Set();
    for (const line of order.lines || []) {
      const id = line.refunded_orderline_id?.order_id?.id;
      if (id) {
        originOrderIds.add(id);
      }
    }
    if (!originOrderIds.size) {
      return;
    }
    try {
      const rate = await this.orm.call("pos.order", "get_refund_foreign_rate", [
        Array.from(originOrderIds),
      ]);
      const numericRate = Number(rate);
      if (Number.isFinite(numericRate) && numericRate > 0) {
        // Cached on the order; the sync conversion helpers read it.
        order.refund_foreign_rate = numericRate;
      }
      // Same for the tender currencies (EUR...): the refund gives back the
      // same euros at the rate they were collected (getRefundTenderRate).
      if (this.pos.config.payment_method_ids.some((method) => method.tender_currency_id)) {
        const tenderRates = await this.orm.call("pos.order", "get_refund_tender_rates", [
          Array.from(originOrderIds),
        ]);
        if (tenderRates && typeof tenderRates === "object") {
          order.refund_tender_rates = tenderRates;
        }
      }
    } catch (error) {
      // Non-fatal: fall back to the aggregate-rate conversion.
      console.warn("[l10n_ve_pos] no se pudo prefetch la tasa de reembolso:", error);
    }
  },
  get foreignTotalDueText() {
    // Delegates to pos.order.get_foreign_total_with_tax (single source of
    // truth for foreign totals; see rounding-rule engram memory).
    const order = this.currentOrder;
    const amount = order && typeof order.get_foreign_total_with_tax === "function"
      ? Number(order.get_foreign_total_with_tax()) || 0
      : 0;
    return this.env.utils.formatForeignCurrency(amount);
  },
  async addNewPaymentLine(method) {
    // Snapshot the local due BEFORE super attaches the new payment line
    // (after attachment remainingDue drops to zero).
    // Odoo 19: remainingDue getter replaces get_due().
    const order = this.currentOrder;
    const localDueBefore = Number(
      order?.remainingDue ??
      (typeof order?.get_due === "function" ? order.get_due() : 0)
    ) || 0;
    const result = await super.addNewPaymentLine(method);

    const tenderLine = this.selectedPaymentLine;
    const tenderCurrency =
      result && tenderLine?.payment_method_id === method ? tenderLine.getTenderCurrency?.() : null;
    if (tenderCurrency) {
      // Método en una tercera moneda (EUR): sin la tasa del día la línea
      // valdría 0 en la caja. Se quita y se avisa en vez de cobrar mal.
      const main = order._getMainCurrency();
      if (
        !order._getPosConversionRate(main, tenderCurrency) ||
        !order._getPosConversionRate(tenderCurrency, main)
      ) {
        this.deletePaymentLine(tenderLine.uuid);
        this.dialog.add(AlertDialog, {
          title: _t("No exchange rate"),
          body: _t(
            "There is no exchange rate of the day for %(currency)s: the payment method %(method)s cannot be used. Load the rate and reload the Point of Sale data.",
            { currency: tenderCurrency.name, method: method.name }
          ),
        });
        return false;
      }
      // El core propuso lo adeudado en la moneda de la caja (setAmount →
      // tender_amount, su conversión). El teclado trabaja en la moneda de
      // cobro: se muestra ese monto en euros, con formato local (nunca
      // toFixed: en es_VE el "." es separador de miles).
      setBufferAmount(
        this.numberBuffer,
        this.env.utils.formatCurrencyById(tenderLine.getTenderAmount(), tenderCurrency.id, false)
      );
      return result;
    }

    // Orden ya sobrepagada: remainingDue vale 0 y el core propone el vuelto, que
    // deja en el teclado en la moneda de la caja y con toString(). La línea ya
    // nació con su equivalente en divisa (setAmount): solo falta el teclado, en
    // la moneda en que se teclea.
    if (
      result && localDueBefore === 0 &&
      tenderLine?.payment_method_id === method && tenderLine.getAmount?.()
    ) {
      setBufferAmount(
        this.numberBuffer,
        method.is_foreign_currency
          ? this.env.utils.formatForeignCurrency(tenderLine.get_foreign_amount(), false)
          : this.env.utils.formatCurrency(tenderLine.getAmount(), false)
      );
      return result;
    }

    if (method?.is_foreign_currency && localDueBefore !== 0) {
      const line = this.selectedPaymentLine;
      const order = this.currentOrder;
      if (line && order && typeof line.set_foreign_amount === "function" &&
          typeof order._convertOrderAmount === "function") {
        // Convert the LOCAL remaining due to foreign using the same
        // rounding as get_foreign_total_with_tax() (foreign_currency.round).
        // No manual floor: the "covers the due" branch in set_foreign_amount
        // handles fx-noise and prevents real overpayment by clamping the
        // local amount to the exact remainingDue. Truncating here would
        // steal a cent whenever the natural round is up.
        //
        // _convertOrderAmount (not raw localToForeign) so a REFUND prefills
        // the foreign amount at the frozen original-sale rate — the value
        // that matches the original payment shown in "ver pagos de origen".
        const foreignDue = order._convertOrderAmount(localDueBefore);
        line.set_foreign_amount(foreignDue);
        // Use locale-aware formatting (e.g. "-0,01" in es_VE) for the
        // number buffer. NEVER use toFixed() which produces "." decimal
        // separators — Odoo's oParseFloat in es_VE locale treats "." as
        // a thousands separator, turning "3.88" into 388.
        setBufferAmount(
          this.numberBuffer,
          this.env.utils.formatForeignCurrency(foreignDue, false)
        );
      }
    } else {
      // For LOCAL (non-foreign) methods, the core auto-filled the buffer
      // via result.data.amount.toString() which uses "." as decimal (e.g.
      // "3.88"). Fix: reformat with locale-aware formatting.
      const line = this.selectedPaymentLine;
      if (line && localDueBefore !== 0) {
        const amount = typeof line.getAmount === "function"
          ? line.getAmount()
          : (line.amount || 0);
        setBufferAmount(
          this.numberBuffer,
          this.env.utils.formatCurrency(amount, false)
        );
      }
    }
    return result;
  },
  shouldDownloadInvoice() {
    return false;
  },
  updateSelectedPaymentline(amount = false) {
    if (this.paymentLines.every((line) => line.paid)) {
      this.currentOrder.addPaymentline(this.payment_methods_from_config[0]);
    }
    if (!this.selectedPaymentLine) {
      return;
    } // do nothing if no selected payment line

    const selectedMethod = this.selectedPaymentLine.payment_method_id;
    if (!selectedMethod) {
      return super.updateSelectedPaymentline(amount);
    }

    // >>  BINAURAL
    const tenderCurrency = this.selectedPaymentLine.getTenderCurrency?.();
    if (tenderCurrency) {
      return this._updateSelectedTenderPaymentline(amount, tenderCurrency);
    }
    if (!selectedMethod.is_foreign_currency) {
      return super.updateSelectedPaymentline(amount);
    }

    if (amount === false) {
      if (this.numberBuffer.get() === null) {
        amount = null;
      } else if (this.numberBuffer.get() === "") {
        amount = 0;
      } else {
        amount = this.numberBuffer.getFloat();
      }
    }

    // disable changing amount on paymentlines with running or done payments on a payment terminal
    const payment_terminal = selectedMethod.payment_terminal;
    const hasCashPaymentMethod = this.payment_methods_from_config.some(
      (method) => method.type === "cash"
    );
    // Comparación que funciona con montos negativos (reembolsos):
    // Odoo 19: remainingDue getter replaces get_due().
    const currentDue = Number(
      this.currentOrder?.remainingDue ??
      (typeof this.currentOrder?.get_due === "function" ? this.currentOrder.get_due() : 0)
    ) || 0;
    // "Excede lo adeudado" en valor absoluto, para ventas (positivos) y
    // reembolsos (negativos). currency.comp() redondea ambos operandos a la
    // precisión de la moneda local antes de comparar (AbstractNumbers).
    const cur = this.pos.currency;
    const limit = currentDue + this.selectedPaymentLine.amount;
    const absAmount = amount < 0 ? -amount : amount;
    const absLimit = limit < 0 ? -limit : limit;
    if (!hasCashPaymentMethod && cur.comp(absAmount, absLimit) === GT) {
      const maxAmount = currentDue < 0 ? -currentDue : currentDue;
      this.selectedPaymentLine.setAmount(0);
      this.numberBuffer.set(maxAmount.toString());
      amount = maxAmount;
      this.showMaxValueError();
    }
    if (
      payment_terminal &&
      !["pending", "retry"].includes(this.selectedPaymentLine.getPaymentStatus())
    ) {
      return;
    }
    if (amount === null) {
      this.deletePaymentLine(this.selectedPaymentLine.uuid);
    } else {
      if (selectedMethod.is_foreign_currency && typeof this.selectedPaymentLine.set_foreign_amount === "function") {
        this.selectedPaymentLine.set_foreign_amount(amount);
      } else {
        this.selectedPaymentLine.setAmount(amount);
      }
    }
  },
  // Línea cuya moneda de cobro no es la de la caja (PosPayment.getTenderCurrency):
  // lo tecleado está en la moneda de cobro y va por setTenderAmount.
  _updateSelectedTenderPaymentline(amount, currency) {
    const line = this.selectedPaymentLine;
    if (amount === false) {
      if (this.numberBuffer.get() === null) {
        amount = null;
      } else if (this.numberBuffer.get() === "") {
        amount = 0;
      } else {
        amount = this.numberBuffer.getFloat();
      }
    }

    const order = this.currentOrder;
    const hasCashPaymentMethod = this.payment_methods_from_config.some(
      (paymentMethod) => paymentMethod.type === "cash"
    );
    if (amount !== null && !hasCashPaymentMethod) {
      // Tope del core (no pagar de más sin efectivo), comparado en la moneda de cobro.
      const limit = order._convertAtRate(
        order.remainingDue + line.amount,
        line._getTenderRates(currency).toTender,
        currency
      );
      if (currency.comp(Math.abs(amount), Math.abs(limit)) === GT) {
        line.setAmount(0);
        setBufferAmount(
          this.numberBuffer,
          this.env.utils.formatCurrencyById(limit, currency.id, false)
        );
        amount = limit;
        this.showMaxValueError();
      }
    }

    const paymentTerminal = line.payment_method_id.payment_terminal;
    if (paymentTerminal && !["pending", "retry"].includes(line.getPaymentStatus())) {
      return;
    }
    if (amount === null) {
      this.deletePaymentLine(line.uuid);
    } else {
      line.setTenderAmount(amount);
    }
  },
  async _isOrderValid(isForceValidate) {
    let res = await super._isOrderValid(isForceValidate)
    if (!this.currentOrder) {
      return res
    }

    // Odoo 19: get_paymentlines() → payment_ids; get_total_with_tax() → totalDue.
    const paymentLines = typeof this.currentOrder.get_paymentlines === "function"
      ? this.currentOrder.get_paymentlines()
      : Array.from(this.currentOrder.payment_ids || []);
    const orderTotal = Number(
      this.currentOrder.totalDue ??
      (typeof this.currentOrder.get_total_with_tax === "function" ? this.currentOrder.get_total_with_tax() : 0)
    ) || 0;
    let amounts = paymentLines.map((el) => el.amount)
    if (!amounts.every((el) => el != 0 && orderTotal !== 0)) {
      this.dialog.add(AlertDialog, {
        title: _t('Empty Paymentline'),
        body: _t(
          "You can't validate with empty payment lines"),
      })
      return false
    }
    return res
  },
  // Etiqueta de un pago de la orden original en "View Payments Origin":
  // método, nombre del pago (monto local) y monto alterno. El alterno es el
  // que devuelve get_payments_order_refund (guardado, o derivado de la tasa de
  // la orden si falta), nunca el monto local: unos Bs. (o el vuelto de unos
  // Bs.) valen $ 0,00 y se mostraban con el monto en Bs. (tarea 88776).
  // Un pago en una moneda de cobro (EUR...) muestra además lo cobrado en esa
  // moneda, que es en la que se teclea su método: con solo los Bs. y el
  // alterno, el cajero tecleaba los $ como euros (5,47 € por 5 €). Igual con
  // «Efectivo Bs.» en la caja USD, donde el nombre y el alterno salen en $. No
  // si esa moneda es la alterna: ya está en el alterno. Lo cobrado va primero,
  // antes de los Bs. y del alterno, igual que la línea del reembolso (ticket
  // 16941); el nombre del pago (p. ej. «return») queda junto al método.
  _paymentOriginLabel(payment) {
    const method = payment.payment_method_id?.[1] || _t("Método desconocido");
    const foreign = this.utils.formatForeignCurrency(payment.foreign_amount || 0);
    const tenderCurrencyId = payment.tender_currency_id?.[0];
    const showTender =
      tenderCurrencyId &&
      payment.tender_amount &&
      tenderCurrencyId !== this.pos?.config?.foreign_currency_id?.id;
    const displayName = payment.display_name || "";
    if (!showTender) {
      return `${method} ${displayName} / ${foreign}`;
    }
    // display_name del core es "<name> <monto local>" si el pago tiene name.
    const name = payment.name || "";
    const local =
      name && displayName.startsWith(name) ? displayName.slice(name.length).trim() : displayName;
    const tender = this.utils.formatCurrencyById(payment.tender_amount, tenderCurrencyId);
    return `${method} ${name ? name + " " : ""}${tender} / ${local} / ${foreign}`;
  },
  async showPaymentsOrigin() {
    // En Odoo 19, obtener las órdenes origen desde las líneas de reembolso
    const order = this.currentOrder;
    if (!order || !order.isRefund) {
      return;
    }

    // Recopilar IDs únicos de órdenes origen
    const originOrderIds = new Set();
    for (const line of order.lines) {
      if (line.refunded_orderline_id?.order_id?.id) {
        originOrderIds.add(line.refunded_orderline_id.order_id.id);
      }
    }

    if (originOrderIds.size === 0) {
      console.warn("No se encontraron órdenes origen para este reembolso");
      return;
    }

    let payment;
    try {
      // Obtener pagos de las órdenes origen
      const payments = await this.orm.call("pos.order", "get_payments_order_refund", [
        Array.from(originOrderIds),
      ]);

      if (!payments || payments.length === 0) {
        this.dialog.add(AlertDialog, {
          title: _t("Sin pagos"),
          body: _t("No se encontraron pagos en la orden original"),
        });
        return;
      }

      const payment_list = payments.map(el => {
        return {
          id: el.id,
          label: this._paymentOriginLabel(el),
          isSelected: false,
          item: el,
        }
      });

      payment = await makeAwaitable(this.dialog, SelectionPopup, {
        title: _t("Pagos de la orden original"),
        list: payment_list,
      });
    } catch (error) {
      console.error("Error obteniendo pagos origen:", error);
      this.dialog.add(AlertDialog, {
        title: _t("Error"),
        body: _t("No se pudieron obtener los pagos de la orden original"),
      });
      return;
    }
    // Cerrar el popup sin elegir no agrega nada.
    if (payment) {
      await this._addRefundLineFromOrigin(payment);
    }
  },
  // Pago de la orden original elegido en "View Payments Origin": agrega al
  // reembolso una línea con su método y su monto, por el mismo camino que el
  // cajero (botón del método y teclado). Así aplican el IGTF fijo del
  // reembolso, la tasa de la venta y la moneda de cobro (EUR; Bs. en la caja
  // USD). Nunca devuelve más de lo que falta: si el pago original es mayor
  // (reembolso parcial), queda la precarga de lo adeudado (tarea 88776).
  async _addRefundLineFromOrigin(payment) {
    const order = this.currentOrder;
    const methodId = payment.payment_method_id?.[0];
    if (payment.is_change) {
      this.dialog.add(AlertDialog, {
        title: _t("Change of the sale"),
        body: _t("This payment is the change given in the sale: it is not refunded."),
      });
      return false;
    }
    const method = this.payment_methods_from_config.find((m) => m.id === methodId);
    if (!method) {
      this.dialog.add(AlertDialog, {
        title: _t("Payment method not available"),
        body: _t("The payment method %(method)s is not available in this register.", {
          method: payment.payment_method_id?.[1] || "",
        }),
      });
      return false;
    }
    if (this.pos.currency.isZero(order.remainingDue)) {
      this.notification.add(_t("There is nothing left to refund."), { type: "info" });
      return false;
    }
    if (!(await this.addNewPaymentLine(method))) {
      return false;
    }
    const line = this.selectedPaymentLine;
    // Con terminal de pago el monto lo maneja su flujo: queda la precarga.
    if (!line || line.payment_method_id !== method || method.payment_terminal) {
      return true;
    }
    const { original, prefilled, currency, format } = this._paymentOriginInputAmounts(payment, line);
    // Recorta solo si el pago original es menor por más de un céntimo: un
    // céntimo de redondeo entre monedas dejaría 0,01 por devolver. Sin monto
    // en esa moneda (pago viejo u otra moneda) queda la precarga.
    if (
      original &&
      typeof currency?.comp === "function" &&
      currency.comp(Math.abs(prefilled) - Math.abs(original), currency.rounding) === GT
    ) {
      this.updateSelectedPaymentline(prefilled < 0 ? -Math.abs(original) : Math.abs(original));
      setBufferAmount(
        this.numberBuffer,
        format(this._paymentOriginInputAmounts(payment, line).prefilled)
      );
    }
    return true;
  },
  // Monto del pago original y de la línea nueva en la moneda en que se teclea
  // ese método (la que usa updateSelectedPaymentline): la de cobro (EUR; Bs.
  // en la caja USD), la alterna (método en divisas) o la de la caja. El pago
  // original solo cuenta si se cobró en esa misma moneda.
  _paymentOriginInputAmounts(payment, line) {
    const order = this.currentOrder;
    const utils = this.env.utils;
    const tenderCurrency = line.getTenderCurrency?.();
    if (tenderCurrency) {
      const sameCurrency = payment.tender_currency_id?.[0] === tenderCurrency.id;
      return {
        original: sameCurrency ? payment.tender_amount || 0 : 0,
        prefilled: line.getTenderAmount(),
        currency: tenderCurrency,
        format: (value) => utils.formatCurrencyById(value, tenderCurrency.id, false),
      };
    }
    if (line.payment_method_id.is_foreign_currency) {
      return {
        original: payment.foreign_amount || 0,
        prefilled: line.foreign_amount || 0,
        currency: order._resolveCurrencyRecord?.(order._getForeignCurrencyRecord?.()),
        format: (value) => utils.formatForeignCurrency(value, false),
      };
    }
    const sameCurrency = !payment.currency_id || payment.currency_id[0] === this.pos.currency.id;
    return {
      original: sameCurrency ? payment.amount || 0 : 0,
      prefilled: line.amount || 0,
      currency: this.pos.currency,
      format: (value) => utils.formatCurrency(value, false),
    };
  },
})
