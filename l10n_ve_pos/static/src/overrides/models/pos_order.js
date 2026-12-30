/** @odoo-module */

import { PosOrder } from "@point_of_sale/app/models/pos_order";
import { PosOrderAccounting } from "@point_of_sale/app/models/accounting/pos_order_accounting";
import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";
import { roundDecimals } from "@web/core/utils/numbers";
import { formatMonetary } from "@web/views/fields/formatters";


// New orders are now associated with the current table, if any.
patch(PosOrder.prototype, {
  setup() {
      super.setup(...arguments);
      this._missingConversionRateWarningShown = false;
      // Guard contra bug del core Odoo 19: _computeAllPrices (pos_order_accounting.js:295)
      // hace lines.map(...) sin verificar que lines no sea undefined. Aparece
      // cuando órdenes sincronizadas llegan al frontend sin líneas inicializadas
      // (común en DBs restauradas/copiadas con órdenes huérfanas).
      if (!Array.isArray(this.lines)) {
        this.lines = [];
      }
      // l10n_ve_pos: SENIAT — toda venta y nota de crédito del PoS debe emitir factura.
      // Forzamos to_invoice=true en TODAS las órdenes, incluyendo reembolsos.
      this.to_invoice = true;
  },
  setToInvoice() {
      // SENIAT: toda orden del PoS debe emitir factura, incluyendo notas de crédito.
      this.to_invoice = true;
  },
  /**
   * Checks whether the POS config requires an exact/zero-change order and
   * the current order still has pending change to return.
   *
   * @returns {boolean}
   */
  hasPendingChange() {
      if (!this.config?.require_zero_change) {
          return false;
      }
      return Boolean(this.currency ? !this.currency.isZero(this.change) : this.change);
  },
  /**
   * Core PaymentScreenValidate toggles `highlight`/`disabled` based on this
   * method. When `require_zero_change` is enabled, keep Validate disabled
   * until remaining due and pending change are both zero.
   *
   * @returns {boolean}
   */
  canBeValidated() {
      return super.canBeValidated(...arguments) && !this.hasPendingChange();
  },
  // Un reembolso lleva la posición fiscal de la orden que reembolsa (ticket
  // 16974). onDoRefund del core la copia del origen y después asigna el
  // cliente; setPartner llama a este método, que la recalcula con la del
  // cliente o con la posición por defecto de la caja. Lo mismo pasa si otro
  // módulo vuelve a asignar el cliente mientras se paga (p. ej. el «Cambio» de
  // Sitef), ya con el dinero enviado. Se restaura también cuando está vacía.
  updatePricelistAndFiscalPosition() {
      const fiscalPosition = this.fiscal_position_id;
      const result = super.updatePricelistAndFiscalPosition(...arguments);
      if (this.isRefund && this.fiscal_position_id !== fiscalPosition) {
        this.fiscal_position_id = fiscalPosition || false;
      }
      return result;
  },
 get_foreign_currency(){
        return this.config.foreign_currency_id;
    },
  get_display_rate() {
    // For an already-synced (finalized) order — e.g. one reopened from the
    // ticket screen — show the rate the order was SOLD at, not today's live
    // pos.config rate (the BCV rate drifts daily). The live in-progress order
    // has no frozen rate yet (or it equals the live one), so it keeps using
    // the config rate below. We derive the finalized rate from the amounts
    // the order actually uses, so the shown rate always agrees with the shown
    // totals: a plain sale uses its frozen foreign_currency_rate; a refund
    // uses the original sale's rate (already baked into the per-line foreign
    // totals via _refundOriginalRate / get_foreign_total_with_tax).
    let rawRate;
    if (this.finalized) {
      if (!this._hasRefundLines() && this._frozenOrderMultiplier() > 0) {
        rawRate = this._frozenOrderMultiplier();
      } else {
        const local = this._localTotalWithTax();
        const foreign = this.get_foreign_total_with_tax();
        if (local && foreign) {
          const m = foreign / local;
          if (Number.isFinite(m) && m > 0) {
            rawRate = m;
          }
        }
      }
    }
    if (rawRate == null) {
      const rateCandidates = [
        this.config?.foreign_inverse_rate,
        this.pos?.config?.foreign_inverse_rate,
        this.config?.foreign_rate,
        this.pos?.config?.foreign_rate,
        this.foreign_currency_rate,
      ];
      rawRate = rateCandidates
        .map((value) => Number(value))
        .find((value) => Number.isFinite(value) && value > 0);
    }

    if (!Number.isFinite(rawRate) || rawRate <= 0) {
      return _t("N/D");
    }

    // UI semantic: show "1 foreign = X local". Some datasets provide the
    // inverse (e.g. 0.001) for serialization math; normalize for display.
    return rawRate < 1 ? 1 / rawRate : rawRate;
  },

  get_display_rate_formatted() {
    // Same as get_display_rate but formatted with the "Tasa" decimal
    // precision (same as order_summary's getConversionRateForDisplay).
    const rate = this.get_display_rate();
    if (typeof rate !== "number") return rate; // "N/D" o similar
    const rateDp = this.pos?.models?.["decimal.precision"]?.find?.(
      (dp) => dp.name === "Tasa"
    );
    const precision = Number.isFinite(Number(rateDp?.digits))
      ? Number(rateDp.digits)
      : 6;
    return formatMonetary(rate, { digits: [false, precision], noSymbol: true });
  },

//   _isValidEmptyOrder() {
//     let res = super._isValidEmptyOrder(...arguments);
//     if (this.get_change() != 0) {
//       return false;
//     }
//     return res;
//   },
//   assert_editable() {},

  // -------- POS-scoped currency conversion (Venezuela) --------
  //
  // MIRROR CONTRACT:
  //   This mirrors pos.config._convert in Python (models/pos_config.py).
  //   Same inputs → same outputs on both sides. Multiply by the RAW rate
  //   (all 15 digits from `digits=(16,15)`), round only the final result
  //   via to_currency.round().
  //
  // SEMÁNTICA REAL (verificada en DB pos + core Odoo 19 res_currency.py):
  //   l10n_ve_rate.compute_rate para foreign=USD, main=VEF devuelve:
  //     pos.config.foreign_rate         = rate.inverse_company_rate  (~675, GRANDE)
  //     pos.config.foreign_inverse_rate = rate.company_rate          (~0.001481, CHICO)
  //
  //   Conversión correcta (regla del usuario):
  //     main (VEF) → foreign (USD): multiplicar por foreign_inverse_rate (0.001481)
  //     foreign (USD) → main (VEF): multiplicar por foreign_rate         (675)
  //
  //   Caso foreign=VEF, main=USD: ambos campos son iguales (company_rate).
  //
  //   NUNCA redondear la tasa antes de multiplicar; redondear solo el
  //   resultado con to_currency.round() en _convert.
  //
  // KEEP IN SYNC WITH:
  //   models/pos_config.py :: PosConfig._get_pos_conversion_rate

  _getMainCurrency() {
    return (
      this.currency ??
      this.config?.currency_id ??
      this.pos?.config?.currency_id ??
      null
    );
  },

  _getForeignCurrencyRecord() {
    // May return a res.currency record (with .round, .id) or a bare id
    // depending on the model cache path. Callers must handle both.
    return (
      this.config?.foreign_currency_id ??
      this.pos?.config?.foreign_currency_id ??
      null
    );
  },

  _currencyId(currency) {
    if (currency == null) return null;
    return typeof currency === "object" ? (currency.id ?? null) : currency;
  },

  _getPosConversionRate(fromCurrency, toCurrency) {
    // SEMÁNTICA REAL (verificada en DB pos + core Odoo 19 res_currency.py):
    //
    //   l10n_ve_rate.compute_rate para foreign=USD, main=VEF devuelve:
    //     pos.config.foreign_rate         = inverse_company_rate  (~675, GRANDE)
    //     pos.config.foreign_inverse_rate = company_rate          (~0.001481, CHICO)
    //
    //   El CHICO es el multiplicador REAL main→foreign:
    //     VEF * 0.001481 = USD ✓
    //   El GRANDE es para foreign→main:
    //     USD * 675 = VEF ✓
    //
    //   Caso foreign=VEF, main=USD: ambos campos valen company_rate y
    //   son idénticos, cualquiera funciona.
    //
    // PRECISION: foreign_inverse_rate está con digits=(16,15). NUNCA
    // redondear la tasa; redondear solo el resultado con
    // to_currency.round() en _convert.
    //
    // TERCERA MONEDA (moneda de cobro de un método, p. ej. EUR): sus tasas
    // llegan en config.tender_currency_rates con la misma orientación
    // (foreign_rate = EUR → caja, GRANDE; foreign_inverse_rate = caja → EUR,
    // CHICO); ver _getTenderConversionRate. Los pares sin moneda de cobro
    // siguen la regla de siempre (el lado que no es la alterna es la caja).
    //
    // KEEP IN SYNC WITH:
    //   models/pos_config.py :: PosConfig._get_pos_conversion_rate
    const fromId = this._currencyId(fromCurrency);
    const toId = this._currencyId(toCurrency);
    if (fromId != null && toId != null && fromId === toId) {
      return 1;
    }
    if (this._isTenderCurrencyId(fromId) || this._isTenderCurrencyId(toId)) {
      return this._getTenderConversionRate(fromId, toId);
    }
    const foreignId = this._currencyId(this._getForeignCurrencyRecord());
    if (!foreignId) {
      return 0;
    }
    // main → foreign: multiplicar por foreign_inverse_rate (CHICO)
    if (toId === foreignId && fromId !== foreignId) {
      const rate = Number(
        this.config?.foreign_inverse_rate ??
        this.pos?.config?.foreign_inverse_rate ??
        0
      );
      return rate > 0 ? rate : 0;
    }
    // foreign → main: multiplicar por foreign_rate (GRANDE)
    if (fromId === foreignId && toId !== foreignId) {
      const rate = Number(
        this.config?.foreign_rate ??
        this.pos?.config?.foreign_rate ??
        0
      );
      return rate > 0 ? rate : 0;
    }
    return 0;
  },

  _getTenderCurrencyRates() {
    return (this.config ?? this.pos?.config)?.tender_currency_rates || {};
  },

  _isTenderCurrencyId(currencyId) {
    return currencyId != null && String(currencyId) in this._getTenderCurrencyRates();
  },

  // Tasa entre una moneda de cobro y la caja, la alterna u otra moneda de
  // cobro: (from → caja) × (caja → to), sin redondear; 0 si un lado no tiene
  // tasa (p. ej. sin tasa del día).
  //
  // KEEP IN SYNC WITH:
  //   models/pos_config.py :: PosConfig._get_tender_conversion_rate
  _getTenderConversionRate(fromId, toId) {
    const fromRates = this._getPosCurrencyRatePair(fromId);
    const toRates = this._getPosCurrencyRatePair(toId);
    if (!fromRates || !toRates) {
      return 0;
    }
    const rate = fromRates[0] * toRates[1];
    return rate > 0 ? rate : 0;
  },

  // [moneda → caja, caja → moneda] con las tasas operativas de la caja, o null
  // si la caja no conoce esa moneda.
  //
  // KEEP IN SYNC WITH:
  //   models/pos_config.py :: PosConfig._get_pos_currency_rate_pair
  _getPosCurrencyRatePair(currencyId) {
    if (currencyId == null) {
      return null;
    }
    const config = this.config ?? this.pos?.config;
    const positive = (value) => {
      const n = Number(value ?? 0);
      return n > 0 ? n : 0;
    };
    if (currencyId === this._currencyId(this._getMainCurrency())) {
      return [1, 1];
    }
    if (currencyId === this._currencyId(this._getForeignCurrencyRecord())) {
      return [positive(config?.foreign_rate), positive(config?.foreign_inverse_rate)];
    }
    const rates = config?.tender_currency_rates?.[String(currencyId)];
    if (rates) {
      return [positive(rates.foreign_rate), positive(rates.foreign_inverse_rate)];
    }
    return null;
  },

  _resolveCurrencyRecord(currency) {
    // Accepts a res.currency record OR a bare id, returns a record with
    // a working .round() when possible. Falls back to the input.
    if (currency == null) return null;
    if (typeof currency === "object" && typeof currency.round === "function") {
      return currency;
    }
    const id = this._currencyId(currency);
    if (id == null) return currency;
    const models = this.pos?.models || this.models;
    if (models && typeof models["res.currency"]?.get === "function") {
      const rec = models["res.currency"].get(id);
      if (rec) return rec;
    }
    return currency;
  },

  _roundWithCurrency(currency, amount) {
    // Money-rounding using res.currency.rounding step (the ONLY correct way
    // to round monetary amounts in Odoo). Do NOT use for unit prices from
    // the catalog — those use dp["Foreign Product Price"].
    const resolved = this._resolveCurrencyRecord(currency);
    if (resolved && typeof resolved.round === "function") {
      return resolved.round(amount);
    }
    // Last-resort rounding using decimal_places if present, else 2 dp.
    const dp = Number(resolved?.decimal_places);
    const digits = Number.isInteger(dp) && dp >= 0 ? dp : 2;
    return roundDecimals(amount, digits);
  },

  // ---- Public helpers ----

  roundForeignMoney(amount) {
    // Canonical way to round any FOREIGN MONETARY amount. Use for subtotals,
    // taxes, totals, due, change, payment amounts. NOT for unit prices.
    return this._roundWithCurrency(this._getForeignCurrencyRecord(), amount);
  },

  roundLocalMoney(amount) {
    // Canonical way to round any LOCAL (main) MONETARY amount.
    return this._roundWithCurrency(this._getMainCurrency(), amount);
  },

  _convert(fromAmount, fromCurrency, toCurrency, doRound = true) {
    if (!fromAmount) {
      return 0;
    }
    const fromId = this._currencyId(fromCurrency);
    const toId = this._currencyId(toCurrency);
    if (fromId != null && toId != null && fromId === toId) {
      return doRound ? this._roundWithCurrency(toCurrency, fromAmount) : fromAmount;
    }
    const rate = this._getPosConversionRate(fromCurrency, toCurrency);
    if (!rate) {
      if (!this._posConvertWarningShown) {
        this._posConvertWarningShown = true;
        // eslint-disable-next-line no-console
        console.warn(
          "[l10n_ve_pos] _convert: no rate available",
          {
            fromId,
            toId,
            foreignId: this._currencyId(this._getForeignCurrencyRecord()),
            foreignRate: this.config?.foreign_rate,
            foreignInverseRate: this.config?.foreign_inverse_rate,
          }
        );
      }
      return 0;
    }
    const result = fromAmount * rate;
    return doRound ? this._roundWithCurrency(toCurrency, result) : result;
  },

  // ---- Convenience shortcuts used by payment lines and templates ----

  localToForeign(amount, doRound = true) {
    return this._convert(amount, this._getMainCurrency(), this._getForeignCurrencyRecord(), doRound);
  },

  foreignToLocal(amount, doRound = true) {
    return this._convert(amount, this._getForeignCurrencyRecord(), this._getMainCurrency(), doRound);
  },

  // ---- Explicit-rate conversion (historical / frozen rates) ----
  //
  // localToForeign/foreignToLocal above always use the LIVE pos.config rate
  // (via _getPosConversionRate). Refunds and reopened orders must convert at
  // a rate that ISN'T today's: the exact original-payment rate, or an order's
  // frozen sale rate. _convertAtRate is the rate-explicit twin of _convert —
  // same multiply + same destination-currency rounding, just with the rate
  // passed in instead of looked up. Every historical-rate money conversion
  // funnels through here, so all math stays unified with the live pair.
  _convertAtRate(fromAmount, rate, toCurrency, doRound = true) {
    if (!fromAmount || !rate) {
      return 0;
    }
    const result = Number(fromAmount) * Number(rate);
    return doRound ? this._roundWithCurrency(toCurrency, result) : result;
  },

  // local → foreign at an explicit main→foreign multiplier (the twin of
  // localToForeign). `mainToForeignRate` is the same orientation as
  // foreign_currency_rate / get_foreign_multiplier (e.g. ~0.00105).
  localToForeignAtRate(amount, mainToForeignRate, doRound = true) {
    return this._convertAtRate(
      amount, mainToForeignRate, this._getForeignCurrencyRecord(), doRound
    );
  },

  // foreign → local at an explicit foreign→local multiplier (the twin of
  // foreignToLocal). `foreignToLocalRate` is local-per-foreign (e.g. ~945),
  // the orientation of getRefundForeignRate / get_local_multiplier.
  foreignToLocalAtRate(amount, foreignToLocalRate, doRound = true) {
    return this._convertAtRate(
      amount, foreignToLocalRate, this._getMainCurrency(), doRound
    );
  },

  // ---- Backwards-compatibility shims (do NOT use in new code) ----
  // Existing callers (orderline.js, payment_status.js, some templates) still
  // reference these. They now delegate to the new API so all math is unified.

  get_foreign_multiplier() {
    // local → foreign; returns the raw multiplier (no rounding).
    return this._getPosConversionRate(this._getMainCurrency(), this._getForeignCurrencyRecord());
  },

  get_local_multiplier() {
    // foreign → local; returns the raw multiplier (no rounding).
    return this._getPosConversionRate(this._getForeignCurrencyRecord(), this._getMainCurrency());
  },

  get init_conversion_rate() {
    return this.get_foreign_multiplier();
  },
 

//   add_orderline(line) {
//     let res = super.add_orderline(...arguments);
//     this.reload_taxes();
//     return res;
//   },
  get_conversion_rate() {
    // NOTE: currency_rate_display on line is a getter on the OWL component,
    // not callable on PosOrderline model, so we removed the dead call to it.
    if (!this.init_conversion_rate) {
      this._missingConversionRateWarningShown = true;
      return _t("N/D");
    }

    return this.init_conversion_rate;
  },

  get_orderlines() {
    if (!this.cid || !this.cid) {
      return this.lines
    }

    if (this.cid != this.cid) {
      return this.lines;
    }

    if (this.lines.length < 1) {
      this.lock_toggle_receipt_invoice = false
      return this.lines
    }

    let line = this.lines[0]

    if (!line.refunded_orderline_id) {
      return this.lines
    }

    if (this.lock_toggle_receipt_invoice) {
      return this.lines
    }

    // this.pos.env.services.rpc({
    //   model: 'pos.order.line',
    //   method: 'search_read',
    //   domain: [['id', '=', line.refunded_orderline_id]],
    // }).then((el) => {
    //   this.to_receipt = el[0].to_receipt
    //   this.lock_toggle_receipt_invoice = true
    // })
    return this.lines;
  },

//   reload_taxes() {
//     this.orderlines.forEach((el) => {
//       el.product.taxes_id = el.product.originalTaxes;
//       el.tax_ids = el.product.taxes_id;
//     });
//   },
//   toggle_receipt_invoice(to_receipt) {
//     if (this.getHasRefundLines()) {
//       return;
//     }
//     if (this.lock_toggle_receipt_invoice) {
//       return;
//     }
//     this.assert_editable();
//     this.to_receipt = to_receipt;
//     this.reload_taxes();
//   },
  serializeForORM(opts = {}) {
    const data = super.serializeForORM(opts);
    data["foreign_amount_total"] = this.get_foreign_total_with_tax();
    data["foreign_currency_rate"] = Number(this.init_conversion_rate || 0);
    this._setPaymentForeignRates(data);
    if (typeof this.is_to_receipt === "function") {
      data["to_receipt"] = this.is_to_receipt();
    } else if ("to_receipt" in this) {
      data["to_receipt"] = this.to_receipt;
    }
    // l10n_ve_pos: SENIAT exige factura también en notas de crédito.
    // La facturación obligatoria aplica a TODAS las órdenes, incluyendo
    // reembolsos (isRefund).
    return data;
  },
  // Stamps `foreign_rate` on the payment commands of a serialized order.
  //
  // The core serializes the payments nested in the order by direct recursion
  // (`deepSerialization`, raw field values), skipping
  // `PosPayment.serializeForORM`, so a rate set there never reached the
  // server (task 83148, H7). Same approach as l10n_ve_pos_igtf
  // (order_model.js): patch the [0, 0, vals] / [1, id, vals] commands,
  // matched by uuid, instead of writing the reactive field on every amount
  // change. The rate is the order's effective multiplier, the one the
  // payments' `foreign_amount` was computed with (a refund's original rate).
  _setPaymentForeignRates(data) {
    const commands = data?.payment_ids;
    if (!Array.isArray(commands) || !commands.length) {
      return;
    }
    const uuids = new Set(Array.from(this.payment_ids || [], (payment) => payment.uuid));
    const rate = Number(this.get_effective_foreign_multiplier()) || 0;
    for (const command of commands) {
      const vals = Array.isArray(command) && command.length === 3 ? command[2] : null;
      if (vals && uuids.has(vals.uuid)) {
        vals.foreign_rate = rate;
      }
    }
  },
//   is_to_receipt() {
//     return this.to_receipt;
//   },
  export_for_printing() {
    const res = super.export_for_printing(...arguments);
    return {
      ...res,
      foreign_amount_total: this.get_foreign_total_with_tax(),
      foreign_total_without_tax: this.get_foreign_total_without_tax(),
      foreign_amount_tax: this.get_foreign_total_tax(),
      foreign_total_paid: this.get_foreign_total_paid(),
    };
  },
//   set_orderline_options(orderline, options) {
//     super.set_orderline_options(...arguments);
//     if (options.foreign_price !== undefined) {
//       orderline.set_foreign_unit_price(options.foreign_price);
//     }
//   },

//   calculate_foreign_base_amount(tax_ids_array, lines) {
//     // Consider price_include taxes use case
//     const has_taxes_included_in_price = tax_ids_array.filter(
//       (tax_id) => this.pos.taxes_by_id[tax_id].price_include,
//     ).length;

//     const base_amount = lines.reduce(
//       (sum, line) =>
//         sum +
//         line.get_foreign_price_without_tax() +
//         (has_taxes_included_in_price
//           ? line.get_foreign_total_taxes_included_in_price()
//           : 0),
//       0,
//     );
//     return base_amount;
//   },
//   /* ---- Payment Status --- */
//   get_foreign_subtotal() {
//     return round_pr(
//       this.orderlines.reduce(function (sum, orderLine) {
//         return sum + orderLine.get_display_foreign_price();
//       }, 0),
//       this.pos.foreign_currency.rounding,
//     );
//   },
  // ---- Foreign totals: SINGLE POINT of conversion ----
  //
  // Each foreign total is `localToForeign(local_total)`, so per-line foreign
  // amounts summed together match the total (no drift). All rounding uses
  // foreign_currency_id.round() via order.localToForeign.
  //
  // EXCEPTION — refund orders: a refund line converts at the ORIGINAL
  // sale's frozen rate (see pos_order_line.js::_refundOriginalRate), which
  // can differ from THIS order's own live rate. Converting the aggregated
  // local total with a single live rate would silently discard that and
  // re-price the whole refund at today's rate. When the order has refund
  // lines, we sum the (already correctly-rated) per-line foreign amounts
  // instead — the only way the "no drift" invariant above still holds once
  // lines can carry different rates.
  //
  // EXCEPTION — reopened (finalized) sales: a synced order viewed later
  // (ticket screen) converts at its frozen sale rate (foreign_currency_rate),
  // not today's live rate — see _isFrozenRateOrder / _frozenLocalToForeign.
  //
  // Local sources (Odoo 19):
  //   this.totalDue         → total including taxes
  //   this.prices.taxDetails.base_amount    → total excluding taxes
  //   this.prices.taxDetails.tax_amount_currency → tax amount

  _hasRefundLines() {
    return (this.lines || []).some((line) => !!line.refunded_orderline_id);
  },

  // ---- Frozen (historical) rate for an already-synced order ----
  //
  // A finalized order carries `foreign_currency_rate`: the main→foreign
  // multiplier it was SOLD at, stored once at sync time (see serializeForORM
  // + pos_order.py::_load_pos_data_read). When such an order is later
  // reopened (ticket screen), its foreign amounts must reflect THAT rate, not
  // today's live pos.config rate. The live in-progress order is excluded (it
  // either has no frozen rate yet or it equals the live one), so counter
  // sales, the payment screen and MF fiscal printing keep using the live
  // rate. Refund orders are handled earlier via _hasRefundLines (per-line
  // original-sale rate), so this only governs plain reopened sales.
  _frozenOrderMultiplier() {
    const rate = Number(this.foreign_currency_rate);
    return Number.isFinite(rate) && rate > 0 ? rate : 0;
  },

  _isFrozenRateOrder() {
    return !!this.finalized && this._frozenOrderMultiplier() > 0;
  },

  _frozenLocalToForeign(localAmount) {
    // main→foreign at the frozen sale rate, via the shared engine primitive.
    return this.localToForeignAtRate(localAmount, this._frozenOrderMultiplier());
  },

  _sumForeignLines(getterName) {
    // Odoo 19 gives each line's priceIncl/priceExcl multiplied by
    // order.orderSign (-1 on a refund): a positive magnitude for display,
    // while totalDue stays negative. Multiplying the sum by orderSign again
    // gives the foreign total the sign of the local total; without it a
    // refund's foreign total came out positive and the ratios derived from
    // it (_convertOrderAmount, _convertForeignOrderAmount) negative, which
    // flipped foreign_amount on every refund payment (task 83148, H1).
    return this.orderSign * this.roundForeignMoney(
      (this.lines || []).reduce(
        (sum, line) => sum + (Number(line[getterName]?.()) || 0),
        0
      )
    );
  },

  _localTotalWithTax() {
    return Number(
      this.totalDue ??
      (typeof this.get_total_with_tax === "function" ? this.get_total_with_tax() : 0)
    ) || 0;
  },

  _localTotalWithoutTax() {
    return Number(this.prices?.taxDetails?.base_amount ?? 0) || 0;
  },

  _localTotalTax() {
    return Number(this.prices?.taxDetails?.tax_amount_currency ?? 0) || 0;
  },

  get_foreign_total_with_tax() {
    if (this._hasRefundLines()) {
      return this._sumForeignLines("get_foreign_price_with_tax");
    }
    if (this._isFrozenRateOrder()) {
      return this._frozenLocalToForeign(this._localTotalWithTax());
    }
    return this.localToForeign(this._localTotalWithTax());
  },

  get_foreign_total_without_tax() {
    if (this._hasRefundLines()) {
      return this._sumForeignLines("get_foreign_price_without_tax");
    }
    if (this._isFrozenRateOrder()) {
      return this._frozenLocalToForeign(this._localTotalWithoutTax());
    }
    return this.localToForeign(this._localTotalWithoutTax());
  },

  get_foreign_total_tax() {
    if (this._hasRefundLines()) {
      return this._sumForeignLines("get_foreign_total_tax");
    }
    if (this._isFrozenRateOrder()) {
      return this._frozenLocalToForeign(this._localTotalTax());
    }
    return this.localToForeign(this._localTotalTax());
  },

  // Same "use the refund's effective rate, not today's live rate" rule as
  // get_foreign_total_with_tax, applied to any other order-level local
  // amount (due, change). We can't sum these from lines (they're
  // payment-state, not a per-line breakdown), so we derive the ratio the
  // total actually used and apply it here — keeps due/change proportional
  // to the total instead of silently reverting to the live rate.
  // Local-per-foreign rate of the ORIGINAL order's foreign tender, prefetched
  // by the payment screen (PaymentScreen._prefetchRefundForeignRate) via
  // pos.order.get_refund_foreign_rate. It is the exact rate the customer's
  // foreign payment was recorded at, so a refund can mirror it to the cent
  // instead of re-deriving a rate from rounded aggregate totals. 0 when
  // unknown (non-refund order, or the original had no foreign payment).
  getRefundForeignRate() {
    const rate = Number(this.refund_foreign_rate);
    return Number.isFinite(rate) && rate > 0 ? rate : 0;
  },

  // Igual que getRefundForeignRate, por moneda de cobro: moneda de la caja por
  // unidad con la que se cobraron en esa moneda los pagos de la orden original
  // (pos.order.get_refund_tender_rates, precargada por
  // PaymentScreen._prefetchRefundForeignRate). 0 si no se conoce.
  getRefundTenderRate(currency) {
    const id = this._currencyId(currency);
    const rate = Number(this.refund_tender_rates?.[String(id)]);
    return Number.isFinite(rate) && rate > 0 ? rate : 0;
  },

  _convertOrderAmount(amount) {
    const exactRate = this.getRefundForeignRate();
    if (exactRate > 0) {
      // Refund: main→foreign at the exact original rate (1/exactRate is the
      // main→foreign multiplier; exactRate is local-per-foreign).
      return this.localToForeignAtRate(amount, 1 / exactRate);
    }
    if (this._hasRefundLines()) {
      const localTotal = this._localTotalWithTax();
      if (localTotal) {
        const ratio = this.get_foreign_total_with_tax() / localTotal;
        if (Number.isFinite(ratio) && ratio !== 0) {
          return this.localToForeignAtRate(amount, ratio);
        }
      }
    }
    return this.localToForeign(amount);
  },

  // Inverse of _convertOrderAmount: converts a FOREIGN amount back to LOCAL
  // at the refund's effective rate (the frozen original-sale rate reflected
  // in the per-line foreign total), instead of today's live pos.config rate.
  // Used by refund PAYMENT lines so their local (main-currency) equivalent
  // is valued at the rate the ORIGINAL sale happened at — same rule as
  // get_foreign_total_with_tax / _convertOrderAmount, just the other
  // direction. Non-refund orders fall back to the live foreignToLocal.
  _convertForeignOrderAmount(amount) {
    const exactRate = this.getRefundForeignRate();
    if (exactRate > 0) {
      // Refund: foreign→local at the exact original rate (exactRate is
      // already local-per-foreign, the foreign→local multiplier).
      return this.foreignToLocalAtRate(amount, exactRate);
    }
    if (this._hasRefundLines()) {
      const localTotal = this._localTotalWithTax();
      const foreignTotal = this.get_foreign_total_with_tax();
      if (localTotal && foreignTotal) {
        // foreign → local: local_total / foreign_total (inverse of the
        // main→foreign ratio used in _convertOrderAmount).
        const ratio = localTotal / foreignTotal;
        if (Number.isFinite(ratio) && ratio !== 0) {
          return this.foreignToLocalAtRate(amount, ratio);
        }
      }
    }
    return this.foreignToLocal(amount);
  },

  // Effective main→foreign multiplier for the order. For a refund order it
  // is the rate the totals actually used (foreign_total / local_total, i.e.
  // the frozen original-sale rate blended across lines); for a normal sale
  // it is the live pos.config multiplier. Used to stamp the refund payment
  // with the same rate its foreign amount was valued at, so the accounting
  // move (pos_payment._create_payment_moves) freezes a consistent rate.
  get_effective_foreign_multiplier() {
    const exactRate = this.getRefundForeignRate();
    if (exactRate > 0) {
      // main→foreign multiplier, always positive.
      return 1 / exactRate;
    }
    if (this._hasRefundLines()) {
      const localTotal = this._localTotalWithTax();
      const foreignTotal = this.get_foreign_total_with_tax();
      if (localTotal && foreignTotal) {
        // Both totals carry the order's sign, so the ratio is positive. An
        // exchange (refund at the original rate plus a sale at today's) can
        // net to opposite signs; that ratio is not a rate, so it falls back
        // to the live multiplier like get_display_rate does.
        const ratio = foreignTotal / localTotal;
        if (Number.isFinite(ratio) && ratio > 0) {
          return ratio;
        }
      }
    }
    return this.get_foreign_multiplier();
  },
//   get_foreign_total_discount() {
//     const ignored_product_ids = this._get_ignored_product_ids_total_discount();
//     return round_pr(

  // ---- Foreign payment helpers (Odoo 19 migration) ----

  get_foreign_total_paid() {
    // Sum of paid foreign_amount across done payment lines, rounded with
    // foreign_currency_id.round() (money-rounding).
    const sum = Array.from(this.payment_ids).reduce((acc, line) => {
      return acc + (line.isDone?.() ? Number(line.get_foreign_amount?.() ?? 0) : 0);
    }, 0);
    return this.roundForeignMoney(sum);
  },

  get_foreign_due() {
    // Foreign amount remaining to be paid (always non-negative).
    //
    // Deriva del restante LOCAL con UNA conversión (regla de redondeo del
    // módulo), NO de `total foráneo - pagado foráneo`: get_foreign_total_paid
    // suma line.foreign_amount, que es 0 en métodos locales
    // (_recomputeForeignFromLocal), así que un pago en Bs nunca reducía el
    // restante alterno. remainingDue (core, IGTF-aware si l10n_ve_pos_igtf
    // está instalado) ya descuenta TODOS los pagos vía amountPaid.
    const localDue = Number(this.remainingDue ?? 0) || 0;
    // remainingDue lleva el signo del total; normalizamos a magnitud.
    const sign = Number(this.totalDue ?? 0) < 0 ? -1 : 1;
    return this._convertOrderAmount(sign * localDue);
  },

  get_foreign_change() {
    // Foreign change when overpaid (always non-negative).
    // Misma regla que get_foreign_due: una conversión del vuelto LOCAL.
    // El change del core lleva signo OPUESTO al total (negativo en ventas),
    // por eso la magnitud es -sign * change.
    const localChange = Number(this.change ?? 0) || 0;
    const sign = Number(this.totalDue ?? 0) < 0 ? -1 : 1;
    return this._convertOrderAmount(-sign * localChange);
  },
//       this.orderlines.reduce((sum, orderLine) => {
//         if (!ignored_product_ids.includes(orderLine.product.id)) {
//           sum +=
//             orderLine.getForeignUnitDisplayPriceBeforeDiscount() *
//             (orderLine.get_discount() / 100) *
//             orderLine.getQuantity();
//           if (orderLine.display_discount_policy() === "without_discount") {
//             sum +=
//               (orderLine.get_taxed_lst_unit_foreign_price() -
//                 orderLine.getForeignUnitDisplayPriceBeforeDiscount()) *
//               orderLine.getQuantity();
//           }
//         }
//         return sum;
//       }, 0),
//       this.pos.foreign_currency.rounding,
//     );
//   },
  // get_foreign_total_tax defined above using localToForeign(localTotalTax).
//   get_foreign_tax_details() {
//     var details = {};
//     var fulldetails = [];

//     this.orderlines.forEach(function (line) {
//       var ldetails = line.get_foreign_tax_details();
//       for (var id in ldetails) {
//         if (Object.hasOwnProperty.call(ldetails, id)) {
//           details[id] = {
//             amount: (details[id]?.amount || 0) + ldetails[id].amount,
//             base: (details[id]?.base || 0) + ldetails[id].base,
//           };
//         }
//       }
//     });

//     for (var id in details) {
//       if (Object.hasOwnProperty.call(details, id)) {
//         fulldetails.push({
//           amount: details[id].amount,
//           base: details[id].base,
//           tax: this.pos.taxes_by_id[id],
//           name: this.pos.taxes_by_id[id].name,
//         });
//       }
//     }

//     return fulldetails;
//   },
//   get_foreign_total_for_taxes(tax_id) {
//     var total = 0;

//     if (!(tax_id instanceof Array)) {
//       tax_id = [tax_id];
//     }

//     var tax_set = {};

//     for (var i = 0; i < tax_id.length; i++) {
//       tax_set[tax_id[i]] = true;
//     }

//     this.orderlines.forEach((line) => {
//       var taxes_ids = this.tax_ids || line.getProduct().taxes_id;
//       for (var i = 0; i < taxes_ids.length; i++) {
//         if (tax_set[taxes_ids[i]]) {
//           total += line.get_foreign_price_with_tax();
//           return;
//         }
//       }
//     });

//     return total;
//   },
//   async pay() {
//     let order = this.pos.get_order();
//     let lines = order.get_orderlines();

//     if (order.getHasRefundLines()) {
//       return await super.pay();
//     }
//     await this.pos.update_products(order);

//     if (this.pos.config.amount_to_zero) {
//       let product_quantity_by_product = {};
//       let products = [];
//       for (let line of lines) {
//         let prd = this.pos.db.getProduct_by_id(line.getProduct().id);

//         if (prd.type != "product") {
//           continue;
//         }

//         if (product_quantity_by_product[prd.id] == undefined) {
//           product_quantity_by_product[prd.id] = 0;
//         }
//         product_quantity_by_product[prd.id] =
//           product_quantity_by_product[prd.id] + line.quantity;
//         if (
//           product_quantity_by_product[prd.id] > prd.qty_available ||
//           prd.qty_available <= 0
//         ) {
//           products.push(prd.display_name);
//         }
//       }

//       if (products.length > 0)
//         return this.env.services.popup.add(ErrorPopup, {
//           title: _t("Validate Product in Warehouse"),
//           body: _t(
//             "The product %s You do not have enough stock in the warehouse",
//             products,
//           ),
//         });
//     }
//     return await super.pay(...arguments);
//   },
//   get_foreign_rounding_applied() {
//     if (this.pos.config.cash_rounding) {
//       const only_cash = this.pos.config.only_round_cash_method;
//       const paymentlines = this.get_paymentlines();
//       const last_line = paymentlines
//         ? paymentlines[paymentlines.length - 1]
//         : false;
//       const last_line_is_cash = last_line
//         ? last_line.payment_method.is_cash_count == true
//         : false;
//       if (!only_cash || (only_cash && last_line_is_cash)) {
//         var rounding_method = this.pos.cash_rounding[0].rounding_method;
//         var remaining =
//           this.get_foreign_total_with_tax() - this.get_total_paid();
//         var sign = this.get_foreign_total_with_tax() > 0 ? 1.0 : -1.0;
//         if (
//           ((this.get_foreign_total_with_tax() < 0 && remaining > 0) ||
//             (this.get_foreign_total_with_tax() > 0 && remaining < 0)) &&
//           rounding_method !== "HALF-UP"
//         ) {
//           rounding_method = rounding_method === "UP" ? "DOWN" : "UP";
//         }

//         remaining *= sign;
//         var total = round_pr(remaining, this.pos.cash_rounding[0].rounding);
//         var rounding_applied = total - remaining;

//         // because floor and ceil doesn't include decimals in calculation, we reuse the value of the half-up and adapt it.
//         if (
//           floatIsZero(
//             rounding_applied,
//             this.pos.foreign_currency.decimal_places,
//           )
//         ) {
//           // https://xkcd.com/217/
//           return 0;
//         } else if (
//           rounding_method === "UP" &&
//           rounding_applied < 0 &&
//           remaining > 0
//         ) {
//           rounding_applied += this.pos.cash_rounding[0].rounding;
//         } else if (
//           rounding_method === "UP" &&
//           rounding_applied > 0 &&
//           remaining < 0
//         ) {
//           rounding_applied -= this.pos.cash_rounding[0].rounding;
//         } else if (
//           rounding_method === "DOWN" &&
//           rounding_applied > 0 &&
//           remaining > 0
//         ) {
//           rounding_applied -= this.pos.cash_rounding[0].rounding;
//         } else if (
//           rounding_method === "DOWN" &&
//           rounding_applied < 0 &&
//           remaining < 0
//         ) {
//           rounding_applied += this.pos.cash_rounding[0].rounding;
//         } else if (
//           rounding_method === "HALF-UP" &&
//           rounding_applied === this.pos.cash_rounding[0].rounding / -2
//         ) {
//           rounding_applied += this.pos.cash_rounding[0].rounding;
//         }
//         return sign * rounding_applied;
//       } else {
//         return 0;
//       }
//     }
//     return 0;
//   },

//   get_foreign_total_paid() {
//     return round_pr(
//       this.paymentlines.reduce(function (sum, paymentLine) {
//         if (paymentLine.is_done()) {
//           sum += paymentLine.get_foreign_amount();
//         }
//         return sum;
//       }, 0),
//       this.pos.foreign_currency.rounding,
//     );
//   },
//   get_foreign_change(paymentline) {
//     if (!paymentline) {
//       var change =
//         this.get_foreign_total_paid() -
//         this.get_foreign_total_with_tax() -
//         this.get_rounding_applied();
//     } else {
//       change = -this.get_foreign_total_with_tax();
//       var lines = this.paymentlines;
//       for (var i = 0; i < lines.length; i++) {
//         change += lines[i].get_foreign_amount();
//         if (lines[i] === paymentline) {
//           break;
//         }
//       }
//     }
//     return round_pr(change > 0 ? change : 0, this.pos.foreign_currency.rounding);
//   },
//   get_foreign_due(paymentline) {
//     if (!paymentline) {
//       var due =
//         this.get_foreign_total_with_tax() -
//         this.get_foreign_total_paid() +
//         this.get_rounding_applied();
//     } else {
//       due = this.get_foreign_total_with_tax();
//       var lines = this.paymentlines;
//       for (var i = 0; i < lines.length; i++) {
//         if (lines[i] === paymentline) {
//           break;
//         } else {
//           due -= lines[i].get_foreign_amount();
//         }
//       }
//     }
//     return round_pr(due, this.pos.foreign_currency.rounding);
//   },

  get_qty_products() {
    let qty = 0;
    const lines  = this.get_orderlines();
    for (let i = 0; i < lines.length; i++) {
      qty += lines[i].qty;
    }
    return qty;
  },
});

// -----------------------------------------------------------------------------
// Fix: Odoo 19 core bug — _computeAllPrices lines.map() sin guard.
//
// PosOrderAccounting.setup() llama _doRecomputeAllPrices() → _computeAllPrices()
// donde hace lines.map(...) sin verificar que lines no sea undefined/null.
// El Base.setup() propio del mixin setea this.lines = vals.lines (que el server
// puede mandar como null para órdenes huérfanas). El guard en PosOrder.setup()
// corre demasiado tarde (después de super.setup), cuando el crash ya ocurrió.
//
// Patch directo al método que crashea, en lugar del setup.
// -----------------------------------------------------------------------------
patch(PosOrderAccounting.prototype, {
    _computeAllPrices(opts = {}) {
        try {
            return super._computeAllPrices(opts);
        } catch (_e) {
            // Odoo 19 core bug: lines.map() sin guard cuando lines es
            // undefined/null. Forzamos array vacío y reintentamos.
            const safeOpts = { ...opts, lines: [] };
            return super._computeAllPrices(safeOpts);
        }
    },
});
