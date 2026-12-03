/** @odoo-module */

import { PosOrder } from "@point_of_sale/app/models/pos_order";
import { PosPayment } from "@point_of_sale/app/models/pos_payment";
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
    // `setup()` también corre en cada ACTUALIZACIÓN del registro desde el
    // servidor (Odoo 19): los montos IGTF ya calculados no se reinician, solo
    // se inicializan si no existen.
    this.igtf_amount ??= 0;
    this.foreign_igtf_amount ??= 0;
    this.bi_igtf ??= 0;
    this.foreign_bi_igtf ??= 0;
    // IGTF en la moneda de la compañía (Bs.), solo en cajas de otra moneda
    // (tarea 88203). 0 = «no calculado en Bs.»: el servidor convierte.
    this.company_igtf_amount ??= 0;
    this._igtfComputed ??= false;
    this._initRefundIgtfData();
    this.update_igtf();
  },
  // Datos del IGTF cobrado en las órdenes originales de un reembolso (mapa
  // id original -> dict de `get_refund_igtf`). Prop plana, NO reactiva y NO
  // serializada, igual que los campos IGTF (ver serializeForORM).
  //
  // En Odoo 19 `setup()` corre al CREAR el registro y también en cada
  // ACTUALIZACIÓN desde el servidor (al sincronizar): reiniciar a null aquí
  // borraría los datos y update_igtf() caería al cálculo por pagos (el recibo
  // mostraba un «Change» igual al IGTF). Solo se inicializa si no existe.
  _initRefundIgtfData() {
    this.refund_igtf_data ??= null;
  },
  init_from_JSON(json) {
    super.init_from_JSON(...arguments);
    this.igtf_amount = json.igtf_amount;
    this.bi_igtf = json.bi_igtf;
    this.foreign_igtf_amount = json.foreign_igtf_amount;
    this.foreign_bi_igtf = json.foreign_bi_igtf;
    this.company_igtf_amount = json.company_igtf_amount || 0;
  },
  export_as_JSON() {
    let json = super.export_as_JSON();
    json["igtf_amount"] = this.igtf_amount;
    json["bi_igtf"] = this.bi_igtf;
    json["foreign_igtf_amount"] = this.foreign_igtf_amount;
    json["foreign_bi_igtf"] = this.foreign_bi_igtf;
    json["company_igtf_amount"] = this.company_igtf_amount || 0;
    return json;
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
    data["company_igtf_amount"] = this.company_igtf_amount || 0;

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
      vals["company_igtf_amount"] = payment.company_igtf_amount || 0;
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
  // Redondeo en la moneda de la COMPAÑÍA (Bs.), para el IGTF en Bs. de las
  // cajas de otra moneda. Sin moneda de compañía disponible, el local.
  _igtfRoundCompany(amount) {
    const currency = this.company?.currency_id;
    return typeof currency?.round === "function"
      ? currency.round(amount)
      : this._igtfRoundLocal(amount);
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
  // En un reembolso con datos del backend (`_getRefundIgtfTarget`), el IGTF es
  // FIJO: el cobrado en la venta original. La deuda IGTF arranca con ese monto,
  // ninguna línea genera IGTF nuevo (`newIgtf` = 0) y los pagos solo la saldan
  // después de cubrir la base. Así `remainingBase + unpaidIgtf` es siempre lo
  // que falta por devolver (base + IGTF), con cualquier método.
  //
  // Cajas de otra moneda (tarea 88203): el IGTF de cada línea sale de
  // _igtfLineAmounts, que lo calcula en Bs. como la máquina fiscal; cada línea
  // lleva también ese IGTF en Bs. (`companyIgtf`, 0 si no se calculó en Bs.).
  _igtfBaseState(excludeLine = null) {
    const refundTarget = this._getRefundIgtfTarget();
    const total = this.get_total_without_igtf();
    // Trabajamos en espacio normalizado por signo (montos de pago positivos)
    // para no depender de Math.abs: amt = sign * amount.
    const sign = total < 0 ? -1 : 1;
    let remainingBase = this._igtfRoundLocal(sign * total);
    let unpaidIgtf = refundTarget ? refundTarget.igtf : 0;
    const lines = [];
    for (const payment of this.get_paymentlines()) {
      if (excludeLine && payment === excludeLine) {
        continue;
      }
      const amt = this._igtfRoundLocal(sign * (payment.amount || 0));
      const isIgtf = Boolean(payment.payment_method_id?.apply_igtf);
      const isChange = amt < 0;
      if (isChange || floatIsZero(amt, this.currency.decimal_places)) {
        lines.push({ payment, base: 0, newIgtf: 0, companyIgtf: 0, isChange, isIgtf });
        continue;
      }
      const base = amt < remainingBase ? amt : remainingBase;
      remainingBase = this._igtfRoundLocal(remainingBase - base);
      let newIgtf = 0;
      let companyIgtf = 0;
      if (isIgtf && !refundTarget) {
        const lineIgtf = this._igtfLineAmounts(payment, base, excludeLine);
        newIgtf = lineIgtf.local;
        companyIgtf = lineIgtf.company;
        unpaidIgtf = this._igtfRoundLocal(unpaidIgtf + newIgtf);
      }
      const excess = this._igtfRoundLocal(amt - base);
      if (excess > 0) {
        unpaidIgtf = excess < unpaidIgtf
          ? this._igtfRoundLocal(unpaidIgtf - excess)
          : 0;
      }
      lines.push({ payment, base, newIgtf, companyIgtf, isChange, isIgtf });
    }
    return { sign, remainingBase, unpaidIgtf, lines };
  },
  setRefundIgtfData(records) {
    this.refund_igtf_data = Object.fromEntries(
      (records || []).map((record) => [record.id, record])
    );
    this.update_igtf();
  },
  // IGTF y base que debe devolver este reembolso, positivos y en moneda local,
  // sumados por orden original. `null` si la orden no es un reembolso o no hay
  // datos del backend (p. ej. sin conexión): update_igtf() usa entonces el
  // cálculo por pagos de siempre.
  //
  // Un reembolso devuelve el IGTF COBRADO en la venta, sin importar con qué
  // métodos se reembolse. Si devuelve todo lo pendiente de la original, toma el
  // IGTF pendiente exacto (sin deriva de redondeo); si es parcial, lo prorratea
  // por monto (total devuelto / total de la original) sin pasar del pendiente.
  _getRefundIgtfTarget() {
    if (!this.refund_igtf_data || !this.isRefund) {
      return null;
    }
    // Un cambio con total neto positivo (productos nuevos que superan lo
    // devuelto) no es un reembolso: cálculo de siempre.
    if (this.get_total_without_igtf() >= 0) {
      return null;
    }
    const tolerance = this.currency.rounding || 0.01;
    let igtf = 0;
    let base = 0;
    // IGTF en Bs. (88203): null si alguna original tiene IGTF pero no su monto
    // en Bs. (ventas anteriores); el reembolso convierte entonces como siempre.
    let companyIgtf = 0;
    let companyKnown = true;
    const records = Object.values(this.refund_igtf_data);
    const refundedLines = (this.lines || []).filter(
      (line) => line.refunded_orderline_id || line.raw?.refunded_orderline_id
    );
    for (const record of records) {
      if (!record.amount_total) {
        continue;
      }
      const pendingIgtf = Math.max(record.igtf_amount - record.refunded_igtf_amount, 0);
      const pendingBase = Math.max(record.bi_igtf - record.refunded_bi_igtf, 0);
      const pendingTotal = record.amount_total - record.refunded_amount_total;
      const pendingCompany = Math.max(
        (record.company_igtf_amount || 0) - (record.refunded_company_igtf_amount || 0),
        0
      );
      if (record.igtf_amount && !record.company_igtf_amount) {
        companyKnown = false;
      }
      // Con una sola original, cuentan todas las líneas que reembolsan algo
      // (no depende de que la relación esté resuelta y deja fuera las líneas
      // nuevas de un cambio); con varias, las de cada original.
      const recordLines =
        records.length === 1
          ? refundedLines
          : refundedLines.filter(
              (line) => line.refunded_orderline_id?.order_id?.id === record.id
            );
      const thisTotal = Math.abs(
        recordLines.reduce((sum, line) => sum + (line.priceIncl || 0), 0)
      );
      if (thisTotal >= pendingTotal - tolerance) {
        igtf += pendingIgtf;
        base += pendingBase;
        companyIgtf += pendingCompany;
      } else {
        const ratio = thisTotal / record.amount_total;
        igtf += Math.min(this._igtfRoundLocal(record.igtf_amount * ratio), pendingIgtf);
        base += Math.min(this._igtfRoundLocal(record.bi_igtf * ratio), pendingBase);
        companyIgtf += Math.min(
          this._igtfRoundCompany((record.company_igtf_amount || 0) * ratio),
          pendingCompany
        );
      }
    }
    return {
      igtf: this._igtfRoundLocal(igtf),
      base: this._igtfRoundLocal(base),
      company_igtf: companyKnown ? this._igtfRoundCompany(companyIgtf) : null,
    };
  },
  update_igtf() {
    // Una orden ya validada y calculada no se recalcula: al actualizarse desde
    // el servidor los pagos pueden volver en otro orden (el de Bs. primero) y
    // el cálculo por pagos daría otro IGTF (3% de base - IGTF), con un
    // «Change» negativo en banner y recibo. La primera vez (p. ej. una orden
    // cargada tras recargar la página) sí se calcula.
    if (this.finalized && this._igtfComputed) {
      return this.igtf_amount;
    }
    this._igtfComputed = true;
    const paymentlines = this.get_paymentlines();

    this.igtf_amount = 0;
    this.foreign_igtf_amount = 0;
    this.bi_igtf = 0;
    this.foreign_bi_igtf = 0;
    this.company_igtf_amount = 0;

    paymentlines.forEach((payment) => {
      payment.set_include_igtf(false);
      payment.set_company_igtf_amount(0);
      payment.set_igtf_amount(0);
      payment.set_foreign_igtf_amount(0);
    });

    if (!this.to_invoice) {
      return this.igtf_amount;
    }

    const refundTarget = this._getRefundIgtfTarget();
    if (refundTarget) {
      return this._applyRefundIgtf(refundTarget);
    }

    const { sign, lines } = this._igtfBaseState();
    let totalIgtf = 0;
    let totalBase = 0;
    let totalCompanyIgtf = 0;

    for (const { payment, base, newIgtf, companyIgtf, isChange, isIgtf } of lines) {
      if (!isIgtf || isChange) {
        continue;
      }
      payment.set_include_igtf(true);
      payment.set_igtf_amount(sign * newIgtf);
      payment.set_foreign_igtf_amount(this._igtfToForeign(sign * newIgtf));
      payment.set_company_igtf_amount(sign * companyIgtf);
      totalIgtf += newIgtf;
      totalBase += base;
      totalCompanyIgtf += companyIgtf;
    }

    this.igtf_amount = this._igtfRoundLocal(sign * totalIgtf);
    this.foreign_igtf_amount = this._igtfToForeign(this.igtf_amount);
    this.bi_igtf = this._igtfRoundLocal(sign * totalBase);
    this.foreign_bi_igtf = this._igtfToForeign(this.bi_igtf);
    this.company_igtf_amount = this._igtfRoundCompany(sign * totalCompanyIgtf);
    return this.igtf_amount;
  },
  // Fija el IGTF del reembolso al objetivo (no depende de los pagos, así que
  // vale aunque aún no haya líneas) y lo reparte entre las líneas de pago para
  // el asiento (`_create_payment_moves` genera la línea de IGTF por pago con
  // include_igtf). Con IGTF 0 ninguna línea lo lleva.
  //
  // `company_igtf` (Bs., positivo; null si la venta no lo guardó) se reparte
  // entre las mismas líneas, proporcional a su parte local (la última toma el
  // resto), y fija `company_igtf_amount` de la orden.
  _applyRefundIgtf({ igtf, base, company_igtf = null }) {
    const sign = -1;
    // La alterna del IGTF usa la misma conversión que los pagos del reembolso
    // (_convertOrderAmount de l10n_ve_pos: la tasa de la venta original), no
    // la tasa viva de _igtfToForeign.
    const toForeign = (amount) =>
      typeof this._convertOrderAmount === "function"
        ? this._convertOrderAmount(amount)
        : this._igtfToForeign(amount);
    this.igtf_amount = sign * igtf;
    this.foreign_igtf_amount = toForeign(this.igtf_amount);
    this.bi_igtf = sign * base;
    this.foreign_bi_igtf = toForeign(this.bi_igtf);
    this.company_igtf_amount = company_igtf ? sign * company_igtf : 0;

    // Todo el IGTF va a UNA línea (si una línea quedara entera como IGTF, su
    // asiento no tendría línea del cliente y la NC no lo vería): la primera
    // línea apply_igtf cuyo monto lo supere; si no hay, la de mayor monto que
    // lo supere; solo si ninguna lo supera, reparto proporcional al monto.
    const candidates = this.get_paymentlines()
      .map((payment) => ({
        payment,
        amount: this._igtfRoundLocal(sign * (payment.amount || 0)),
      }))
      .filter(({ amount }) => amount > 0);
    if (igtf <= 0 || !candidates.length) {
      return this.igtf_amount;
    }
    const exceeding = candidates.filter(({ amount }) => amount > igtf);
    const target =
      exceeding.find(({ payment }) => payment.payment_method_id?.apply_igtf) ||
      exceeding.reduce((max, item) => (!max || item.amount > max.amount ? item : max), null);
    const parts = new Map();
    if (target) {
      parts.set(target.payment, igtf);
    } else {
      const sum = candidates.reduce((total, { amount }) => total + amount, 0);
      let pending = igtf;
      candidates.forEach(({ payment, amount }, index) => {
        const part = Math.min(
          amount,
          index === candidates.length - 1
            ? pending
            : this._igtfRoundLocal((igtf * amount) / sum)
        );
        pending = this._igtfRoundLocal(pending - part);
        parts.set(payment, part);
      });
    }
    let pendingCompany = company_igtf || 0;
    let index = 0;
    for (const [payment, part] of parts) {
      index++;
      const companyPart =
        index === parts.size
          ? pendingCompany
          : Math.min(
              this._igtfRoundCompany(((company_igtf || 0) * part) / igtf),
              pendingCompany
            );
      pendingCompany = this._igtfRoundCompany(pendingCompany - companyPart);
      payment.set_company_igtf_amount(sign * companyPart);
      payment.set_include_igtf(true);
      payment.set_igtf_amount(sign * part);
      payment.set_foreign_igtf_amount(toForeign(sign * part));
    }
    return this.igtf_amount;
  },
  // IGTF que genera una línea de pago por la base que cubre. Único punto del
  // cálculo por línea: lo usan _igtfBaseState y, para la línea que se está
  // tecleando, el ajuste de payment_model.js (dueWithOwnIgtf), que así espera
  // exactamente el IGTF que update_igtf generará.
  //
  // `excludeLine` es la línea que se deja fuera del estado de la orden: la que
  // excluye _igtfBaseState o, al teclear, la propia línea.
  _igtfLineAmount(payment, base, excludeLine = null) {
    return this._igtfLineAmounts(payment, base, excludeLine).local;
  },
  // El mismo IGTF de la línea en la moneda de la caja (`local`) y en la de la
  // compañía (`company`; 0 = no calculado en Bs.: el servidor convierte).
  // `payment` null = sin línea: la factura completa del panel.
  //
  // Cajas de otra moneda (tarea 88203): el IGTF se calcula en Bs., como la
  // máquina fiscal, y el de la caja se deriva de él. Ese cálculo lo define
  // otro módulo (`_getCompanyIgtfForPayment`, binaural_pos_multicurrency, que
  // no depende de este), así que solo se consulta si existe; definirlo aquí y
  // sobrescribirlo allá dependería del orden de carga de los parches. Recibe
  // la línea, la excluida y la base que cubre en la caja, y devuelve
  // {local, company} o null; sin él, el 3% de siempre en la moneda de la caja.
  _igtfLineAmounts(payment, base, excludeLine = null) {
    const provided =
      typeof this._getCompanyIgtfForPayment === "function"
        ? this._getCompanyIgtfForPayment(payment, excludeLine, base)
        : null;
    if (provided) {
      return { local: provided.local, company: provided.company || 0 };
    }
    return { local: this.compute_igtf_amount(base), company: 0 };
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
  get_total_with_igtf() {
    const total = this.get_total_without_igtf();
    // Reembolso con IGTF fijo: lo que se devuelve es el total + el IGTF
    // cobrado (prorrateado), no el 3% del total.
    if (this._getRefundIgtfTarget()) {
      return this._igtfRoundLocal(total + this.igtf_amount);
    }
    return this._igtfRoundLocal(total + this._igtfFullInvoiceAmount(total));
  },

  // IGTF de la factura completa pagada con un método apply_igtf, para el
  // renglón «TOTAL a Pagar con IGTF»: el mismo cálculo por línea que
  // update_igtf (_igtfLineAmounts, sin línea). En una caja de otra moneda
  // (tarea 88203) sale de los Bs., así que el panel muestra el IGTF que se
  // generará; sin el gancho, el 3 % de siempre.
  _igtfFullInvoiceAmount(total) {
    return total > 0 ? this._igtfLineAmount(null, total) : this.compute_igtf_amount(total);
  },

  // Lado foráneo de get_total_with_igtf(): valor de referencia FIJO para el
  // renglón "TOTAL a Pagar con IGTF" del panel, expresado en la moneda
  // foránea. Espejo exacto de get_total_with_igtf() (factura completa + 3% de
  // esa factura completa), derivado con conversiones SIMPLES: el total foráneo
  // sale de get_foreign_total_with_tax() (que ya respeta la tasa histórica en
  // reembolsos) y el IGTF foráneo de la conversión de la orden (3% del total
  // local; en un reembolso con IGTF fijo, su alterna ya convertida). Se
  // suman las dos partes foráneas ya convertidas en vez de convertir la suma
  // local, para no introducir drift de redondeo (misma regla que
  // get_foreign_total_paid_with_igtf).
  get_foreign_total_with_igtf() {
    const foreignTotal =
      typeof this.get_foreign_total_with_tax === "function"
        ? Number(this.get_foreign_total_with_tax()) || 0
        : 0;
    // Reembolso con IGTF fijo: su alterna ya convertida a la tasa de la venta
    // original (_applyRefundIgtf), la misma de los pagos del reembolso. Con la
    // tasa viva, otro día, el total mostrado no sería el que la línea toma.
    //
    // Si no, la conversión de la orden (_convertOrderAmount de l10n_ve_pos: la
    // tasa viva en una venta, la de la venta original en un cambio de
    // productos), la misma con la que el ajuste de lo tecleado en divisa
    // (payment_model.js) compara este total.
    const igtf = this._igtfFullInvoiceAmount(this.get_total_without_igtf());
    const foreignIgtf = this._getRefundIgtfTarget()
      ? Number(this.foreign_igtf_amount) || 0
      : typeof this._convertOrderAmount === "function"
        ? this._convertOrderAmount(igtf)
        : this._igtfToForeign(igtf);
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

  // --- O19: remainingDue must include IGTF surcharge ---
  //
  // Core O19's remainingDue = totalDue - amountPaid, CLAMPADO a 0 en cuanto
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

  // --- O19: change must respect the IGTF-inclusive effective total ---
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

  // --- Compat wrappers (O17 → O19) ---
  get_paymentlines() {
    return this.payment_ids ? Array.from(this.payment_ids) : [];
  },
  get_due() {
    return Number(this.remainingDue ?? 0) || 0;
  },
  get_rounding_applied() {
    // O19: renamed to roundingApplied getter in accounting mixin.
    return Number(this.roundingApplied ?? (typeof this.get_rounding_applied === "function" ? 0 : 0)) || 0;
  },
  get_foreign_rounding_applied() {
    // O19: no existe en core ni en l10n_ve_pos (método comentado).
    // El cash rounding en moneda extranjera no fue migrado.
    return 0;
  },
  add_paymentline(payment_method) {
    return this.addPaymentline(payment_method);
  },
  select_paymentline(line) {
    this.selectPaymentline(line);
  },
  assert_editable() {
    if (typeof this.assertEditable === "function") {
      this.assertEditable();
    }
  },
  electronic_payment_in_progress() {
    if (typeof this.electronicPaymentInProgress === "function") {
      return this.electronicPaymentInProgress();
    }
    return false;
  },
  get_selected_paymentline() {
    return (this.payment_ids || []).find(
      (line) => line.uuid === this.uiState?.selected_paymentline_uuid
    ) ?? null;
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
