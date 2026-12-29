import { PosOrder } from "@point_of_sale/app/models/pos_order";
import { PosOrderAccounting } from "@point_of_sale/app/models/accounting/pos_order_accounting";
import { patch } from "@web/core/utils/patch";
import { floatIsZero } from "@web/core/utils/numbers";

// Save reference to core remainingDue getter so we can add IGTF on top
const _coreRemainingDue = Object.getOwnPropertyDescriptor(
    PosOrderAccounting.prototype, 'remainingDue'
)?.get;

// New orders are now associated with the current table, if any.
patch(PosOrder.prototype, {
  setup(_defaultObj, options) {
    super.setup(...arguments);
    this.igtf_amount = 0;
    this.foreign_igtf_amount = 0;
    this.bi_igtf = 0;
    this.foreign_bi_igtf = 0;
    this.update_igtf();
  },
  // Único punto de entrega de los campos IGTF al backend.
  //
  // Los campos IGTF NO están en `_load_pos_data_fields` a propósito: eso los
  // haría campos reactivos, y update_igtf() los reescribe constantemente (hasta
  // desde setup()), marcando los registros `_dirty` y colgando el POS en un
  // bucle de render/sync. Se quedan como props JS planas y se inyectan aquí,
  // que solo corre al sincronizar la orden.
  //
  // Los pagos hijos se serializan por recursión directa (`deepSerialization`)
  // saltándose `PosPayment.serializeForORM`, así que hay que inyectarlos en los
  // comandos de `payment_ids` ([0, 0, vals] / [1, id, vals]), emparejando por uuid.
  serializeForORM(opts = {}) {
    const data = super.serializeForORM(opts);
    data["igtf_amount"] = this.igtf_amount || 0;
    data["bi_igtf"] = this.bi_igtf || 0;

    const paymentsByUuid = new Map(
      this.get_paymentlines().map((payment) => [payment.uuid, payment])
    );
    for (const command of data["payment_ids"] || []) {
      const vals = Array.isArray(command) && command.length === 3 ? command[2] : null;
      const payment = vals && paymentsByUuid.get(vals.uuid);
      if (!payment) {
        continue;
      }
      vals["include_igtf"] = Boolean(payment.include_igtf);
      vals["igtf_amount"] = payment.igtf_amount || 0;
      vals["foreign_igtf_amount"] = payment.foreign_igtf_amount || 0;
    }
    return data;
  },
  // Convierte un monto local a foráneo. El IGTF SIEMPRE se calcula sobre la
  // moneda principal de la DB (line.amount, aquí Bs); el lado foráneo es solo
  // display y se deriva con UNA conversión, nunca con un cálculo paralelo en
  // foráneo (eso producía drift de redondeo: 341 vs 348).
  _igtfToForeign(amount) {
    return typeof this.localToForeign === "function"
      ? this.localToForeign(amount)
      : 0;
  },
  // Redondeo monetario local canónico (regla l10n_ve_pos): delega en
  // roundLocalMoney (res.currency.round de la moneda principal).
  _igtfRoundLocal(amount) {
    if (typeof this.roundLocalMoney === "function") {
      return this.roundLocalMoney(amount);
    }
    return this.currency.round(amount);
  },
  // Recorre las líneas de pago en orden y rastrea, en moneda principal, qué
  // porción de cada línea cubre BASE de la factura y qué porción paga deuda
  // IGTF ya generada. Reglas de negocio:
  //   - IGTF = 3% solo de la base cubierta (nunca mayor a 3% del total de la
  //     factura, aunque el cliente pague de más).
  //   - La porción de un pago que salda deuda IGTF NO genera IGTF, aunque el
  //     método tenga apply_igtf.
  //   - Los pagos sin apply_igtf también consumen base (no generan IGTF) y su
  //     excedente puede saldar deuda IGTF.
  // `excludeLine` permite calcular el estado "antes" de una línea concreta
  // (para autocompletar su monto de cierre).
  //
  // A refund does not generate IGTF from its payment lines: it gives back the
  // IGTF of the sale (_igtfRefundShare), which starts as IGTF debt, and its
  // lines cover the base first and then that debt, whatever their method.
  _igtfBaseState(excludeLine = null) {
    const total = this.get_total_without_igtf();
    // Trabajamos en espacio normalizado por signo (montos de pago positivos)
    // para no depender de Math.abs: amt = sign * amount.
    const sign = total < 0 ? -1 : 1;
    const refundShare = this._igtfRefundShare();
    let remainingBase = this._igtfRoundLocal(sign * total);
    let unpaidIgtf = refundShare ? refundShare.igtf : 0;
    const lines = [];
    for (const payment of this.get_paymentlines()) {
      if (excludeLine && payment === excludeLine) {
        continue;
      }
      const amt = this._igtfRoundLocal(sign * (payment.amount || 0));
      const isIgtf = payment.appliesIgtf && !refundShare;
      const isChange = amt < 0;
      if (isChange || floatIsZero(amt, this.currency.decimal_places)) {
        lines.push({ payment, base: 0, newIgtf: 0, isChange, isIgtf });
        continue;
      }
      const base = amt < remainingBase ? amt : remainingBase;
      remainingBase = this._igtfRoundLocal(remainingBase - base);
      let newIgtf = 0;
      if (isIgtf) {
        newIgtf = this.compute_igtf_amount(base);
        unpaidIgtf = this._igtfRoundLocal(unpaidIgtf + newIgtf);
      }
      const excess = this._igtfRoundLocal(amt - base);
      if (excess > 0) {
        unpaidIgtf = excess < unpaidIgtf
          ? this._igtfRoundLocal(unpaidIgtf - excess)
          : 0;
      }
      lines.push({ payment, base, newIgtf, isChange, isIgtf });
    }
    return { sign, remainingBase, unpaidIgtf, lines };
  },
  update_igtf() {
    const paymentlines = this.get_paymentlines();

    this.igtf_amount = 0;
    this.foreign_igtf_amount = 0;
    this.bi_igtf = 0;
    this.foreign_bi_igtf = 0;

    paymentlines.forEach((payment) => {
      payment.set_include_igtf(false);
      payment.set_igtf_amount(0);
      payment.set_foreign_igtf_amount(0);
    });

    if (!this.to_invoice) {
      return this.igtf_amount;
    }

    const refundShare = this._igtfRefundShare();
    if (refundShare) {
      return this._igtfApplyRefundShare(refundShare);
    }

    const { sign, lines } = this._igtfBaseState();
    let totalIgtf = 0;
    let totalBase = 0;

    for (const { payment, base, newIgtf, isChange, isIgtf } of lines) {
      if (!isIgtf || isChange) {
        continue;
      }
      payment.set_include_igtf(true);
      payment.set_igtf_amount(sign * newIgtf);
      payment.set_foreign_igtf_amount(this._igtfToForeign(sign * newIgtf));
      totalIgtf += newIgtf;
      totalBase += base;
    }

    this.igtf_amount = this._igtfRoundLocal(sign * totalIgtf);
    this.foreign_igtf_amount = this._igtfToForeign(this.igtf_amount);
    this.bi_igtf = this._igtfRoundLocal(sign * totalBase);
    this.foreign_bi_igtf = this._igtfToForeign(this.bi_igtf);
    return this.igtf_amount;
  },
  /**
   * IGTF that this refund gives back, as positive amounts in the currency of
   * the company and in the alternate one, or null when the order is not a
   * refund or the IGTF of its original orders is unknown (then the IGTF is
   * computed from its payment lines, as for a sale).
   *
   * ``refund_igtf_data`` is what ``pos.order.get_refund_igtf_data`` returns
   * for its original orders: the invoice total still to refund and the IGTF
   * still to give back of each one. The refund takes of each original order
   * the share of that total it refunds, and its whole remainder when it
   * refunds everything that is left. Its total is split among its original
   * orders in proportion to their lines.
   */
  _igtfRefundShare() {
    const data = this.isRefund ? this.refund_igtf_data : null;
    if (!data) {
      return null;
    }
    const amountByOrigin = new Map();
    for (const line of this.lines || []) {
      const originId = line.refunded_orderline_id?.order_id?.id;
      if (!originId) {
        continue;
      }
      const amount = Math.abs(Number(line.priceIncl) || 0);
      amountByOrigin.set(originId, (amountByOrigin.get(originId) || 0) + amount);
    }
    const linesTotal = [...amountByOrigin.values()].reduce((sum, value) => sum + value, 0);
    const refundTotal = Math.abs(this.get_total_without_igtf());
    let igtf = 0;
    let base = 0;
    let foreignIgtf = 0;
    for (const [originId, linesAmount] of amountByOrigin) {
      const origin = data[originId];
      if (!origin || !(origin.amount_total > 0) || !linesTotal) {
        continue;
      }
      const amount = amountByOrigin.size === 1
        ? refundTotal
        : refundTotal * (linesAmount / linesTotal);
      const ratio = this._igtfRoundLocal(amount - origin.amount_total) >= 0
        ? 1
        : amount / origin.amount_total;
      igtf += this._igtfRoundLocal(origin.igtf_amount * ratio);
      base += this._igtfRoundLocal(origin.bi_igtf * ratio);
      foreignIgtf += origin.foreign_igtf_amount * ratio;
    }
    return {
      igtf: this._igtfRoundLocal(igtf),
      base: this._igtfRoundLocal(base),
      foreignIgtf: typeof this.roundForeignMoney === "function"
        ? this.roundForeignMoney(foreignIgtf)
        : foreignIgtf,
    };
  },
  /**
   * Give back ``share`` (see _igtfRefundShare) on this refund and put it on
   * its payment lines, so the credit note reverses it whatever methods pay
   * the refund. Each line that applies IGTF takes up to the IGTF its amount
   * would generate as base (the IGTF a line paid in that currency generated in
   * the sale); the rest goes to the other lines, in their order.
   */
  _igtfApplyRefundShare(share) {
    const sign = this.get_total_without_igtf() < 0 ? -1 : 1;
    const ordered = [...this.get_paymentlines()].sort(
      (a, b) => Number(Boolean(b.appliesIgtf)) - Number(Boolean(a.appliesIgtf))
    );
    let pending = share.igtf;
    for (const payment of ordered) {
      const amt = this._igtfRoundLocal(sign * (payment.amount || 0));
      if (pending <= 0 || amt <= 0) {
        continue;
      }
      const cap = payment.appliesIgtf ? this.compute_igtf_amount(amt) : amt;
      const take = this._igtfRoundLocal(Math.min(pending, cap));
      if (take <= 0) {
        continue;
      }
      pending = this._igtfRoundLocal(pending - take);
      const foreignTake = share.igtf ? (share.foreignIgtf * take) / share.igtf : 0;
      payment.set_include_igtf(true);
      payment.set_igtf_amount(sign * take);
      payment.set_foreign_igtf_amount(
        typeof this.roundForeignMoney === "function"
          ? this.roundForeignMoney(sign * foreignTake)
          : sign * foreignTake
      );
    }
    this.igtf_amount = this._igtfRoundLocal(sign * share.igtf);
    this.foreign_igtf_amount = sign * share.foreignIgtf;
    this.bi_igtf = this._igtfRoundLocal(sign * share.base);
    this.foreign_bi_igtf = this._igtfToForeign(this.bi_igtf);
    return this.igtf_amount;
  },
  hasRefundIgtf() {
    const share = this.to_invoice ? this._igtfRefundShare() : null;
    return Boolean(share && share.igtf);
  },
  compute_igtf_amount(amount) {
    return this._igtfRoundLocal(amount * (this.config.igtf_percentage / 100));
  },

  get_bi_igtf() {
    return this.bi_igtf;
  },

  get_total_without_igtf() {
    return Number(this.totalDue ?? 0) || 0;
  },

  get_igtf_amount() {
    return this.igtf_amount;
  },

  // Total de factura completa + 3% de esa MISMA factura completa. Fijo:
  // NO usa this.igtf_amount (ese es el recargo parcial que update_igtf()
  // acumula según la base ya cubierta por líneas de pago con apply_igtf, y
  // varía según lo tecleado en cada línea). Este getter es solo para el
  // renglón "TOTAL a Pagar con IGTF" del panel de estado de pago
  // (payment_status.xml), que debe mostrar siempre el mismo total sin
  // importar cuánto se haya pagado aún. No reemplaza get_total_with_tax()/
  // get_foreign_total_with_tax(), que deben seguir siendo la conversión pura
  // de factura para el resto de consumidores (ver migration-lessons.md,
  // "Resuelto 2026-07-14").
  // A refund shows what it gives back: its total plus the IGTF of the sale
  // that it refunds (_igtfRefundShare).
  get_total_with_igtf() {
    const total = this.get_total_without_igtf();
    const refundShare = this._igtfRefundShare();
    if (refundShare) {
      const sign = total < 0 ? -1 : 1;
      return this._igtfRoundLocal(total + sign * refundShare.igtf);
    }
    return this._igtfRoundLocal(total + this.compute_igtf_amount(total));
  },

  // Lado foráneo de get_total_with_igtf(): valor de referencia FIJO para el
  // renglón "TOTAL a Pagar con IGTF" del panel, expresado en la moneda
  // foránea. Espejo exacto de get_total_with_igtf() (factura completa + 3% de
  // esa factura completa), derivado con conversiones SIMPLES: el total foráneo
  // sale de get_foreign_total_with_tax() (que ya respeta la tasa histórica en
  // reembolsos) y el IGTF foráneo de _igtfToForeign(3% del total local). Se
  // suman las dos partes foráneas ya convertidas en vez de convertir la suma
  // local, para no introducir drift de redondeo (misma regla que
  // get_foreign_total_paid_with_igtf).
  get_foreign_total_with_igtf() {
    const foreignTotal =
      typeof this.get_foreign_total_with_tax === "function"
        ? Number(this.get_foreign_total_with_tax()) || 0
        : 0;
    const refundShare = this._igtfRefundShare();
    const localTotal = this.get_total_without_igtf();
    const foreignIgtf = refundShare
      ? (localTotal < 0 ? -1 : 1) * refundShare.foreignIgtf
      : this._igtfToForeign(this.compute_igtf_amount(localTotal));
    const total = foreignTotal + foreignIgtf;
    return typeof this.roundForeignMoney === "function"
      ? this.roundForeignMoney(total)
      : total;
  },

  get_foreign_igtf_amount() {
    return this.foreign_igtf_amount;
  },

  // Total REALMENTE cobrado: total de factura + el IGTF que efectivamente se
  // generó (this.igtf_amount, el recargo que update_igtf() acumula sobre la
  // base cubierta por las líneas con apply_igtf). Espejo exacto del backend
  // pos.order::_get_total_with_igtf() (amount_total + igtf_amount), que es el
  // criterio con el que action_pos_order_paid da la orden por pagada.
  //
  // NO CONFUNDIR con get_total_with_igtf(): aquel es un valor de referencia
  // FIJO (3% de la factura completa) para el renglón "TOTAL a Pagar con IGTF"
  // del panel de estado de pago, y no depende de lo que se haya pagado. Este
  // es para pantallas post-validación (recibo), donde ya se sabe cuánto IGTF
  // se cobró: pagar 7.372,30 con apply_igtf de una factura de 12.806,40
  // genera 221,17 de IGTF → 13.027,57, no 12.806,40 + 3%.
  get_total_paid_with_igtf() {
    return this._igtfRoundLocal(
      this.get_total_without_igtf() + (this.igtf_amount || 0)
    );
  },

  // Lado foráneo del anterior. Suma los dos valores foráneos YA derivados
  // (cada uno con una sola conversión de su contraparte local) en vez de
  // convertir la suma local: así el total mostrado es exactamente la suma de
  // las partes que el cajero ve en pantalla ($17,37 + $0,30 = $17,67), y se
  // conserva el manejo de tasa histórica de get_foreign_total_with_tax() en
  // reembolsos.
  get_foreign_total_paid_with_igtf() {
    const foreignTotal =
      typeof this.get_foreign_total_with_tax === "function"
        ? Number(this.get_foreign_total_with_tax()) || 0
        : 0;
    const total = foreignTotal + (this.foreign_igtf_amount || 0);
    return typeof this.roundForeignMoney === "function"
      ? this.roundForeignMoney(total)
      : total;
  },

  // --- 20: remainingDue must include IGTF surcharge ---
  //
  // Core 20's remainingDue = totalDue - amountPaid, CLAMPADO a 0 en cuanto
  // amountPaid >= totalDue. No sirve como base para componer: cuando una
  // línea absorbe deuda IGTF, amountPaid excede totalDue y el clamp pierde
  // ese exceso — sumarle igtf_amount completo devolvía la deuda IGTF TOTAL
  // (426,60) en vez de la pendiente (21,64) en el repro de la factura
  // 14.220: Zelle 13.498,61 (IGTF 404,96) + Zelle 1.126,35 (absorbe los
  // 404,96 y su base genera 21,64).
  //
  // Fórmula directa: (totalDue + igtf_amount) - amountPaid, que descuenta
  // TODO lo pagado (deuda IGTF saldada incluida). Sin IGTF delegamos en el
  // core intacto.
  //
  // The anti-infinite-3%-loop lives in _igtfBaseState: IGTF is 3% of the
  // BASE portion each line covers, so a line that pays IGTF debt never
  // generates more IGTF.
  //
  // Este getter es también la PRECARGA de toda línea nueva: el core
  // (getDefaultAmountDueToPayIn) lo lee, así que una línea nueva toma la
  // deuda de factura + la deuda IGTF acumulada, nunca su propio IGTF futuro.
  get remainingDue() {
    const igtf = this._igtfRoundLocal(this.igtf_amount || 0);
    if (igtf === 0) {
      return _coreRemainingDue ? _coreRemainingDue.call(this) : 0;
    }
    const sign = this.totalDue < 0 ? -1 : 1;
    const remaining = this._igtfRoundLocal(this.totalDue + igtf - this.amountPaid);
    if (sign * remaining <= 0) {
      return 0;
    }
    // Tolerancia de cash rounding, espejo del core (orderIsRounded +
    // asymmetricRound sobre el restante normalizado).
    if (
      this.orderIsRounded &&
      this.config.rounding_method?.asymmetricRound(sign * remaining) == 0
    ) {
      return 0;
    }
    return remaining;
  },

  /**
   * Amount left to pay in a foreign currency, IGTF included.
   *
   * The core (odoo/odoo@942f41fdd4) starts from totalDue, which excludes the
   * IGTF, and uses this value to preload the payment lines and to show the
   * remaining amount. The due is converted once so that rounding the invoice
   * and the IGTF separately does not add a cent.
   */
  getRemainingDueCurrency(currency) {
    const remaining = super.getRemainingDueCurrency?.(...arguments);
    const igtf = this._igtfRoundLocal(this.igtf_amount || 0);
    if (remaining === undefined || igtf === 0) {
      return remaining;
    }
    let paidLocal = 0;
    let paidCurrency = 0;
    for (const payment of this.payment_ids) {
      if (!payment.isDone() || payment.is_change) {
        continue;
      }
      if (payment.currency.id === currency.id && payment.amount_currency) {
        paidLocal += payment.amount;
        paidCurrency += payment.amount_currency;
      }
    }
    const dueLocal = this.totalDue + igtf - this.amountPaid + paidLocal;
    return currency.round(this.convertAmountToCurrency(dueLocal, currency) - paidCurrency);
  },

  // --- 20: change must respect the IGTF-inclusive effective total ---
  //
  // CONVENCIÓN DE SIGNO DEL CORE (pos_order_accounting.js::change): el vuelto
  // tiene el signo OPUESTO al total de la orden — negativo en ventas, positivo
  // en reembolsos. `setOrderPrices` lo manda como `amount_return`, y el backend
  // crea con él una línea de pago `is_change` que se SUMA a amount_paid
  // (pos_order.py::_process_payment_lines). Devolver el vuelto en positivo en
  // una venta inflaría amount_paid y dispararía "Order is not fully paid".
  //
  // Reescribimos el cálculo del core sustituyendo priceIncl por priceIncl +
  // igtf_amount (total efectivo que el cliente debe cubrir). Al desarrollar el
  // `isNegative ? -round(total) : round(total)` del core, ambas ramas colapsan
  // en la misma expresión, así que no hacen falta Math.abs ni ramas por signo.
  get change() {
    const igtf = this.igtf_amount || 0;
    const sign = this.totalDue < 0 ? -1 : 1;
    const remaining = this.totalDue + igtf - this.amountPaid;

    // Lo pagado no cubre el total efectivo → no hay vuelto.
    if (sign * remaining >= 0) {
      return 0;
    }

    const roundingSanatizer = this.orderIsRounded ? this.appliedRounding : 0;
    const amount = this._igtfRoundLocal(
      this.priceIncl + igtf - this.amountPaid + roundingSanatizer
    );
    return this.shouldRoundChange
      ? this.config.rounding_method.asymmetricRound(amount)
      : amount;
  },

  /**
   * Payment lines in the order they were entered.
   *
   * The IGTF depends on that order: each line covers the base that the previous
   * ones leave. The server sends the payments of a reloaded order last first
   * (``pos.payment`` is ordered by ``id desc``), so the saved lines are sorted
   * by id; those not saved yet have no numeric id and were entered after them.
   */
  get_paymentlines() {
    const rank = (line) => (typeof line.id === "number" ? line.id : Infinity);
    return Array.from(this.payment_ids || []).sort((a, b) => {
      const [rankA, rankB] = [rank(a), rank(b)];
      return rankA === rankB ? 0 : rankA - rankB;
    });
  },
  // La precarga es SIEMPRE la del core: remainingDue (deuda de factura +
  // deuda IGTF ya acumulada), sin importar el método. El IGTF que genere la
  // base cubierta por esta línea NO se incluye en su monto: nace después, en
  // update_igtf(), como nuevo restante que se paga en otra línea (decisión de
  // diseño 2026-07-09: separar la generación del IGTF de la línea de pago;
  // pagar una factura completa con un método apply_igtf son SIEMPRE dos
  // líneas). No restaurar el "cierre en una línea".
  addPaymentline(payment_method) {
    const res = super.addPaymentline(...arguments);
    this.update_igtf();
    return res;
  },
});
