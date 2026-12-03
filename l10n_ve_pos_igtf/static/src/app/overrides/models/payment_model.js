/** @odoo-module */

import { PosPayment } from "@point_of_sale/app/models/pos_payment";
import { patch } from "@web/core/utils/patch";
// _getLocalDueBefore extiende el de l10n_ve_pos (moneda de cobro) con super:
// este parche debe aplicarse después. En el bundle lo asegura el orden de
// dependencias; en Hoot, el orden de importación.
import "@l10n_ve_pos/overrides/models/payment_model";

// La orden se factura y tiene contexto IGTF: el método de la línea genera IGTF
// o ya hay deuda IGTF acumulada (con cualquier método). La usan
// set_foreign_amount y _getLocalDueBefore. Es una función del módulo y no un
// método: las pruebas de l10n_ve_pos llaman a esos dos con un `this` hecho a
// mano, sin el resto del prototipo.
function hasIgtfContext(line) {
  const order = line.pos_order_id;
  const method = line.payment_method_id;
  const igtfContext =
    Boolean(method?.apply_igtf) ||
    (typeof order?._igtfRoundLocal === "function" &&
      order._igtfRoundLocal(order.igtf_amount || 0) !== 0);
  return Boolean(order?.to_invoice && igtfContext && typeof order._igtfBaseState === "function");
}

// Conversiones de la orden (l10n_ve_pos): en un reembolso usan la tasa de la
// venta original, la misma con la que la pantalla muestra lo adeudado en la
// alterna; en una venta son las de la tasa viva. Sin ellas (pruebas con un
// `this` hecho a mano), las de la tasa viva.
function toOrderForeign(order, amount) {
  return typeof order._convertOrderAmount === "function"
    ? order._convertOrderAmount(amount)
    : order.localToForeign(amount);
}

function toOrderLocal(order, amount) {
  if (typeof order._convertForeignOrderAmount === "function") {
    return order._convertForeignOrderAmount(amount);
  }
  return typeof order.foreignToLocal === "function" ? order.foreignToLocal(amount) : 0;
}

// Lo adeudado ANTES de esta línea más el IGTF que ella misma genera al cubrir
// la base pendiente: 3% de esa base en una venta con un método apply_igtf.
// Es el "TOTAL a Pagar con IGTF" que el cajero ve y teclea en una sola línea.
// null si la línea no genera IGTF (método sin IGTF, base ya cubierta, o
// reembolso con IGTF fijo: ese ya está en la deuda IGTF de _igtfBaseState).
function dueWithOwnIgtf(line) {
  const order = line.pos_order_id;
  if (
    !hasIgtfContext(line) ||
    !line.payment_method_id?.apply_igtf ||
    typeof order.compute_igtf_amount !== "function" ||
    (typeof order._getRefundIgtfTarget === "function" && order._getRefundIgtfTarget())
  ) {
    return null;
  }
  const { sign, remainingBase, unpaidIgtf } = order._igtfBaseState(line);
  // El mismo cálculo que hará update_igtf para esta línea (_igtfBaseState).
  const ownIgtf =
    remainingBase > 0
      ? typeof order._igtfLineAmount === "function"
        ? order._igtfLineAmount(line, remainingBase, line)
        : order.compute_igtf_amount(remainingBase)
      : 0;
  if (!(ownIgtf > 0)) {
    return null;
  }
  const dueLocal = order._igtfRoundLocal(sign * (remainingBase + unpaidIgtf));
  return {
    sign,
    ownIgtf,
    dueLocal,
    withIgtfLocal: order._igtfRoundLocal(dueLocal + sign * ownIgtf),
  };
}

// ¿Lo tecleado (magnitud) es lo adeudado con el IGTF de la línea? El panel lo
// muestra como la suma de las partes ya convertidas (base + IGTF, como
// get_foreign_total_with_igtf) y la conversión del total puede diferir en un
// céntimo: vale cualquiera de los dos. `round` redondea a la moneda tecleada.
function typedDueWithOwnIgtf(requestedN, partsN, totalN, round) {
  const low = Math.min(partsN, totalN);
  const high = Math.max(partsN, totalN);
  return round(requestedN - low) >= 0 && round(requestedN - high) <= 0;
}

patch(PosPayment.prototype, {
  setup(_defaultObj, options) {
    super.setup(...arguments);
    this.igtf_amount = this.igtf_amount || 0
    this.foreign_igtf_amount = this.foreign_igtf_amount || 0
    this.company_igtf_amount = this.company_igtf_amount || 0
  },
  set_include_igtf(value) {
    this.include_igtf = value
  },
  set_igtf_amount(amount) {
    this.igtf_amount = amount
  },
  set_foreign_igtf_amount(amount) {
    this.foreign_igtf_amount = amount
  },
  // IGTF de la línea en la moneda de la compañía (Bs.); 0 = no calculado.
  set_company_igtf_amount(amount) {
    this.company_igtf_amount = amount
  },
  set_foreign_amount(amount) {
    // El clamp "cubre lo que se debe" de l10n_ve_pos no conoce el recargo
    // IGTF: calcula el due desde totalDue (sin deuda IGTF) y convertir el
    // excedente foráneo de vuelta a local reintroduce ruido de redondeo
    // (p.ej. 351 vs 348 Bs al pagar la deuda IGTF). Cuando la orden tiene
    // contexto IGTF (método apply_igtf o deuda IGTF acumulada, con cualquier
    // método), el due correcto es el RESTANTE actual: base de factura
    // pendiente + deuda IGTF, SIN el IGTF que esta línea generará (ese nace
    // después, en update_igtf — diseño 2026-07-09). Si el monto tecleado lo
    // cubre, fijamos el local EXACTO sin ida y vuelta de conversión.
    //
    // Si lo tecleado es ese restante MÁS el IGTF que la línea genera (el
    // "TOTAL a Pagar con IGTF" en una sola línea), el local es también exacto:
    // convertir el IGTF tecleado ($ 0,32 = 295,79 Bs) en vez de tomar el del
    // PdV (299,49 Bs) dejaba unos Bs pendientes con la alterna en $ 0,00 y
    // "Validar" deshabilitado (tarea 88776).
    const order = this.pos_order_id;
    if (hasIgtfContext(this) && typeof order.localToForeign === "function") {
      const { sign, remainingBase, unpaidIgtf } = order._igtfBaseState(this);
      // Un reembolso tecleado sin "-" sigue siendo una salida (como en
      // l10n_ve_pos): el primer dígito borra la precarga negativa del core, así
      // que el cajero casi siempre teclea en positivo.
      const typed = Number(amount) || 0;
      const requested = sign < 0 && typed > 0 ? -typed : typed;
      const dueLocal = order._igtfRoundLocal(sign * (remainingBase + unpaidIgtf));
      const dueForeign = toOrderForeign(order, dueLocal);
      // Espacio normalizado por signo (montos de pago positivos), sin
      // Math.abs; comparación con tolerancia de la moneda foránea vía
      // roundForeignMoney (equivalente JS de float_compare).
      const requestedN = sign * requested;
      const dueN = sign * dueForeign;
      const overpayForeign = order.roundForeignMoney(requestedN - dueN);
      if (dueN > 0 && requestedN > 0 && overpayForeign >= 0) {
        this.foreign_amount = order.roundForeignMoney(requested);
        const withIgtf = dueWithOwnIgtf(this);
        if (withIgtf) {
          const partsN =
            sign * order.roundForeignMoney(dueForeign + toOrderForeign(order, sign * withIgtf.ownIgtf));
          const totalN = sign * toOrderForeign(order, withIgtf.withIgtfLocal);
          if (typedDueWithOwnIgtf(requestedN, partsN, totalN, (value) => order.roundForeignMoney(value))) {
            this.amount = withIgtf.withIgtfLocal;
            return;
          }
        }
        const overpayLocal = overpayForeign > 0 ? toOrderLocal(order, overpayForeign) : 0;
        this.amount = order._igtfRoundLocal(dueLocal + sign * overpayLocal);
        return;
      }
    }
    return super.set_foreign_amount(...arguments);
  },
  // Cobro de más en la moneda de cobro (EUR..., l10n_ve_pos setTenderAmount):
  // si lo tecleado es el restante MÁS el IGTF que la línea genera, la línea
  // vale ese total exacto en la caja, igual que en set_foreign_amount. Si es
  // más, lo tecleado convertido (l10n_ve_pos).
  _getOverpaidTenderLocalAmount(currency, requested, tenderDue, localDueBefore, rates) {
    const withIgtf = dueWithOwnIgtf(this);
    const order = this.pos_order_id;
    if (withIgtf && typeof order._convertAtRate === "function") {
      const { sign, ownIgtf, withIgtfLocal } = withIgtf;
      const toTender = (value) => order._convertAtRate(value, rates.toTender, currency);
      const partsN = sign * currency.round(tenderDue + toTender(sign * ownIgtf));
      const totalN = sign * toTender(withIgtfLocal);
      if (typedDueWithOwnIgtf(Math.abs(requested), partsN, totalN, (value) => currency.round(value))) {
        return withIgtfLocal;
      }
    }
    return super._getOverpaidTenderLocalAmount(...arguments);
  },
  // Restante antes de esta línea para la moneda de cobro (EUR...,
  // l10n_ve_pos setTenderAmount): en contexto IGTF, el mismo que usa el ajuste
  // de set_foreign_amount, base de factura pendiente + deuda IGTF, SIN el IGTF
  // que esta línea generará. Si lo tecleado es justo lo propuesto, la línea
  // vale ese monto exacto, sin ida y vuelta de conversión; si es más, lo
  // tecleado convertido.
  _getLocalDueBefore() {
    if (hasIgtfContext(this)) {
      const order = this.pos_order_id;
      const { sign, remainingBase, unpaidIgtf } = order._igtfBaseState(this);
      return order._igtfRoundLocal(sign * (remainingBase + unpaidIgtf));
    }
    return super._getLocalDueBefore(...arguments);
  },
  init_from_JSON(json) {
    super.init_from_JSON(...arguments);
    this.include_igtf = json.include_igtf || false;
    this.igtf_amount = json.igtf_amount || 0;
    this.foreign_igtf_amount = json.foreign_igtf_amount || 0;
    this.company_igtf_amount = json.company_igtf_amount || 0;
  },
  export_as_JSON() {
    let res = super.export_as_JSON();
    res["include_igtf"] = this.include_igtf;
    res["igtf_amount"] = this.igtf_amount;
    res["foreign_igtf_amount"] = this.foreign_igtf_amount;
    res["company_igtf_amount"] = this.company_igtf_amount || 0;
    return res
  },
});
