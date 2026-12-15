/** @odoo-module */

import { Orderline } from "@point_of_sale/app/store/models";
import { patch } from "@web/core/utils/patch";
import {
  formatFloat,
  floatIsZero,
  roundDecimals as round_di,
  roundPrecision as round_pr,
} from "@web/core/utils/numbers";

// New orders are now associated with the current table, if any.
patch(Orderline.prototype, {
  init_from_JSON(json) {
    super.init_from_JSON(...arguments);
    this.tax_ids =
      json.tax_ids && json.tax_ids.length !== 0
        ? json.tax_ids[0][2]
        : undefined;
    this.foreign_price = json.foreign_price || 0;
    this.foreign_currency_rate = json.foreign_currency_rate || false;
    // Misma unidad que order.init_conversion_rate. foreign_currency_rate es siempre
    // Bs/USD y no sirve como multiplicador en base Bs (ticket 17067: antes
    // export_as_JSON guardaba ahi la tasa inversa y get_conversion_rate() la
    // redondeaba a 0 al recargar).
    this.foreign_inverse_rate = json.foreign_inverse_rate || false;
    // Compatibilidad con borradores guardados antes del fix: en base Bs la línea
    // exportaba la tasa inversa (< 1) en foreign_currency_rate. Se reubica en
    // foreign_inverse_rate y foreign_currency_rate se reconstruye en Bs/USD a partir
    // de ella, para conservar la tasa del borrador en vez de caer a la del día.
    if (
      this.order._isBolivarBase() &&
      this.foreign_currency_rate &&
      this.foreign_currency_rate < 1
    ) {
      this.foreign_inverse_rate =
        this.foreign_inverse_rate || this.foreign_currency_rate;
      this.foreign_currency_rate = 1 / this.foreign_inverse_rate;
    }
    this.foreign_currency_rate_display = false;
  },
  get_rate() {
    if (this.order._isRefundOrder() && this.get_refund_orderline()) {
      return (
        this.get_refund_orderline().orderline.foreign_inverse_rate ||
        this.order.init_conversion_rate
      );
    }

    if (
      this.foreign_inverse_rate &&
      this.foreign_inverse_rate != this.order.init_conversion_rate
    )
      return this.foreign_inverse_rate;

    return this.order.init_conversion_rate;
  },
  get currency_rate_display() {
    return this.order.get_display_rate;
  },
  get_refund_orderline() {
    for (let id of Object.keys(this.pos.toRefundLines)) {
      if (this.refunded_orderline_id == id) {
        return this.pos.toRefundLines[id];
      }
    }
    return false;
  },
  export_as_JSON() {
    let res = super.export_as_JSON(...arguments);
    // foreign_currency_rate se exporta siempre en Bs/USD (la unidad que usa la
    // orden y el servidor). En base Bs get_rate() devuelve la tasa inversa (< 1);
    // exportarla tal cual hacía que, al recargar, get_conversion_rate() la
    // redondeara a 0. La inversa viaja aparte en foreign_inverse_rate.
    const rate = this.get_rate();
    res["foreign_currency_rate"] =
      this.order._isBolivarBase() && rate ? 1 / rate : rate;
    // Persistir la tasa inversa de la línea para que sobreviva al localStorage del
    // POS: sin esto, al recargar el navegador init_from_JSON la deja en false y
    // get_rate() pasa a usar la tasa del día en vez de la original de la orden.
    res["foreign_inverse_rate"] = this.foreign_inverse_rate || this.get_rate();
    res["foreign_price"] = this.get_foreign_unit_price();
    res["foreign_price_subtotal"] = this.get_foreign_price_without_tax();
    res["foreign_price_subtotal_incl"] = this.get_foreign_price_with_tax();
    return res;
  },
  set_unit_price(price) {
    super.set_unit_price(price);
    this.foreign_price = round_di(
      this.get_unit_price() * this.get_rate() || 0,
      this.pos.dp["Foreign Product Price"],
    );
  },

  set_foreign_unit_price(price) {
    this.order.assert_editable();
    var parsed_price = !isNaN(price)
      ? price
      : isNaN(parseFloat(price))
        ? 0
        : oParseFloat("" + price);
    this.foreign_price = round_di(
      parsed_price || 0,
      this.pos.dp["Foreign Product Price"],
    );
  },

  get_foreign_unit_price() {
    var digits = this.pos.dp["Foreign Product Price"];
    // round and truncate to mimic _symbol_set behavior
    return parseFloat(
      round_di(this.foreign_price || 0, digits).toFixed(digits),
    );
  },

  get_all_prices(qty = this.get_quantity()) {
    return super.get_all_prices(qty);
  },

  get_all_foreign_prices(qty = this.get_quantity()) {
    var price_unit =
      this.get_foreign_unit_price() * (1.0 - this.get_discount() / 100.0);
    var taxtotal = 0;

    var product = this.get_product();
    var taxes_ids = this.tax_ids || product.taxes_id;
    taxes_ids = taxes_ids.filter((t) => t in this.pos.taxes_by_id);
    var taxdetail = {};
    var product_taxes = this.pos.get_taxes_after_fp(
      taxes_ids,
      this.order.fiscal_position,
    );

    var all_taxes = this.compute_all(
      product_taxes,
      round_pr(price_unit, this.pos.foreign_currency.rounding),
      qty,
      this.pos.foreign_currency.rounding,
    );
    var all_taxes_before_discount = this.compute_all(
      product_taxes,
      this.get_foreign_unit_price(),
      qty,
      this.pos.foreign_currency.rounding,
    );

    all_taxes.taxes.forEach(function (tax) {
      taxtotal += tax.amount;
      taxdetail[tax.id] = {
        amount: tax.amount,
        base: tax.base,
      };
    });
    return {
      priceWithTax: all_taxes.total_included,
      priceWithoutTax: all_taxes.total_excluded,
      priceWithTaxBeforeDiscount: all_taxes_before_discount.total_included,
      priceWithoutTaxBeforeDiscount: all_taxes_before_discount.total_excluded,
      tax: taxtotal,
      taxDetails: taxdetail,
    };
  },

  get_foreign_price_without_tax() {
    return this.get_all_foreign_prices().priceWithoutTax;
  },
  get_foreign_price_with_tax() {
    return this.get_all_foreign_prices().priceWithTax;
  },
  get_foreign_price_with_tax_before_discount() {
    return this.get_all_foreign_prices().priceWithTaxBeforeDiscount;
  },
  get_foreign_tax() {
    return this.get_all_foreign_prices().tax;
  },

  get_display_foreign_price() {
    if (this.pos.config.iface_tax_included === "total") {
      return this.get_foreign_price_with_tax();
    } else {
      return this.get_foreign_price_without_tax();
    }
  },
  get_unit_display_foreign_price() {
    if (this.pos.config.iface_tax_included === "total") {
      return this.get_all_foreign_prices(1).priceWithTax;
    } else {
      return this.get_all_foreign_prices(1).priceWithoutTax;
    }
  },

  get_foreign_tax_details() {
    return this.get_all_foreign_prices().taxDetails;
  },

  get_foreign_total_taxes_included_in_price() {
    const productTaxes = this._getProductTaxesAfterFiscalPosition();
    const taxDetails = this.get_foreign_tax_details();
    return productTaxes
      .filter((tax) => tax.price_include)
      .reduce((sum, tax) => sum + taxDetails[tax.id].amount, 0);
  },

  getForeignUnitDisplayPriceBeforeDiscount() {
    if (this.pos.config.iface_tax_included === "total") {
      return this.get_all_foreign_prices(1).priceWithTaxBeforeDiscount;
    } else {
      return this.get_all_foreign_prices(1).priceWithoutTaxBeforeDiscount;
    }
  },

  get_lst_foreign_price() {
    return this.product.get_foreign_price(
      this.pos.default_pricelist,
      1,
      this.price_extra,
    );
  },

  get_taxed_lst_unit_foreign_price() {
    const lstPrice = this.compute_fixed_price(this.get_lst_foreign_price());
    const product = this.get_product();
    const taxesIds = product.taxes_id;
    const productTaxes = this.pos.get_taxes_after_fp(
      taxesIds,
      this.order.fiscal_position,
    );
    const unitPrices = this.compute_all(
      productTaxes,
      lstPrice,
      1,
      this.pos.foreign_currency.rounding,
    );
    if (this.pos.config.iface_tax_included === "total") {
      return unitPrices.total_included;
    } else {
      return unitPrices.total_excluded;
    }
  },

  get_aliquot_type() {
    const product_tax = this.tax_ids || this.product.taxes_id;
    if (product_tax.length < 1) {
      return "(E)";
    }
    const tax = this.pos.taxes_by_id[product_tax[0]];
    if (tax.amount === 0) {
      return "(E)";
    }
    return "(G)";
  },

  getDisplayData() {
    let res = super.getDisplayData(...arguments);
    res["foreignUnitPrice"] = this.env.utils.formatForeignCurrency(
      this.get_unit_display_foreign_price(),
    );
    res["foreignPrice"] =
      this.get_discount_str() === "100"
        ? "free"
        : this.env.utils.formatForeignCurrency(
          this.get_display_foreign_price(),
        );
    res["aliquot_type"] = this.get_aliquot_type();
    res["foreign_currency_rate"] = this.get_rate();
    res["foreign_currency_rate_display"] = this.env.utils.formatForeignCurrency(
      this.currency_rate_display(),
    );
    return res;
  },
});
