/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { PosStore } from "@point_of_sale/app/services/pos_store";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { ConnectionLostError } from "@web/core/network/rpc";
import { _t } from "@web/core/l10n/translation";
import { PosAccessRightPlugin } from "@point_of_sale/app/plugins/access_right_plugin";

patch(PosStore.prototype, {
  formatForeignCurrency(value, hasSymbol = true) {
    return this.formatCurrency(value || 0, this.config.foreign_currency_id.id, {
      noSymbol: !hasSymbol,
    });
  },

  /**
   * The VAT PartnerList leaves for the customer it creates (newPartnerVat) is
   * the default of that form and is consumed here, so it never reaches a
   * later one. The core keeps prefilling the name (or the phone, for what
   * looks like a phone number) from the search.
   */
  editPartnerContext(partner) {
    const context = { ...super.editPartnerContext(...arguments) };
    if (this.newPartnerVat) {
      context.default_vat = this.newPartnerVat;
      this.newPartnerVat = false;
    }
    return context;
  },

  /**
   * "Permitir crear productos" (allow_product_creation_in_pos), apagado por
   * defecto. Solo un true explícito la enciende: con la sesión abierta antes
   * de actualizar el módulo, la caja sale de la caché del PdV sin el campo
   * (undefined) hasta "Volver a cargar datos", y en la base ya vale false.
   */
  get isProductCreationAllowed() {
    return this.config.allow_product_creation_in_pos === true;
  },


  /**
   * editProduct() sin producto abre el formulario de producto nuevo: lo usan
   * "Crear producto" del menú y "Crear manualmente" de la pantalla de
   * productos vacía. Con la creación apagada no se abre; editar un producto
   * existente no cambia.
   */
  async editProduct(product) {
    if (!product && !this.isProductCreationAllowed) {
      return;
    }
    return await super.editProduct(...arguments);
  },

  async pay() {
    if (!(await this._checkOrderBeforePayment(this.getOrder()))) {
      return;
    }
    return await super.pay(...arguments);
  },

  // El pago rápido (use_fast_payment) valida la orden sin pasar por pay():
  // las mismas verificaciones, antes de imprimir en la MF.
  async validateOrderFast() {
    if (!(await this._checkOrderBeforePayment(this.getOrder()))) {
      return;
    }
    return await super.validateOrderFast(...arguments);
  },

  /**
   * Lines of a tracked product without its serial/lot numbers. The core only
   * asks to go on without them. The refunds are left out: the order they come
   * from may have been sold without them.
   */
  _getMissingLotLines(order) {
    const pickingType = this.pickingType;
    if (!pickingType?.use_create_lots && !pickingType?.use_existing_lots) {
      return [];
    }
    return order.lines.filter(
      (line) =>
        ["lot", "serial"].includes(line.getProduct()?.tracking) &&
        !line.refunded_orderline_id &&
        !line.hasValidProductLot()
    );
  },

  /**
   * Verificaciones antes de cobrar. Muestra el aviso y devuelve false si la
   * orden no se puede cobrar.
   */
  async _checkOrderBeforePayment(order) {
    if (!order) {
      return true;
    }
    // Bloquea el paso a la pantalla de pago si hay líneas con cantidad en 0:
    // no se puede cobrar/facturar un producto sin cantidad. Se listan los
    // nombres para que el cajero los elimine o corrija antes de continuar.
    const zeroQtyLines = order.lines.filter((line) => line.getQuantity() === 0);
    if (zeroQtyLines.length) {
      const productNames = zeroQtyLines
        .map((line) => `• ${line.getFullProductName()}`)
        .join("\n");
      this.dialog.add(AlertDialog, {
        title: _t("Productos con cantidad en 0"),
        body: _t(
          "Los siguientes productos tienen cantidad en 0:\n\n%s\n\nElimínalos o colócales la cantidad correcta para continuar con el pago.",
          productNames
        ),
      });
      return false;
    }
    const missingLotLines = this._getMissingLotLines(order);
    if (missingLotLines.length) {
      this.dialog.add(AlertDialog, {
        title: _t("Missing serial/lot numbers"),
        body: _t(
          "Set the serial/lot number of these products to continue with the payment:\n\n%s",
          missingLotLines.map((line) => `• ${line.getFullProductName()}`).join("\n")
        ),
      });
      return false;
    }
    if (this.config.amount_to_zero) {
      const shortages = await this._getStockShortages(order);
      if (shortages.length) {
        const formatQty = (qty) => this.formatProductQty(qty, false);
        const productLines = shortages
          .map(
            (shortage) =>
              `• ${shortage.name}: ${_t("ordered %(requested)s, on hand %(available)s", {
                requested: formatQty(shortage.requested),
                available: formatQty(shortage.available),
              })}`
          )
          .join("\n");
        this.dialog.add(AlertDialog, {
          title: _t("Insufficient stock"),
          body: _t(
            "There is not enough stock in the warehouse for:\n\n%s\n\nAdjust the quantities to continue with the payment.",
            productLines
          ),
        });
        return false;
      }
    }
    return true;
  },

  /**
   * "Cantidad en 0" (amount_to_zero): productos almacenables cuya cantidad en
   * la orden supera el stock a mano de la ubicación origen de la caja. Las
   * líneas negativas (devoluciones) no cuentan: devuelven stock.
   */
  async _getStockShortages(order) {
    const qtyByProduct = {};
    for (const line of order.lines) {
      const qty = line.getQuantity();
      if (qty <= 0) {
        continue;
      }
      const productId = line.getProduct().id;
      qtyByProduct[productId] = (qtyByProduct[productId] || 0) + qty;
    }
    if (!Object.keys(qtyByProduct).length) {
      return [];
    }
    try {
      return await this.data.call("pos.config", "check_stock_availability", [
        [this.config.id],
        qtyByProduct,
      ]);
    } catch (error) {
      if (!(error instanceof ConnectionLostError)) {
        throw error;
      }
      // Sin conexión: aproximación con el stock cargado al abrir la caja
      // (de la misma ubicación origen, pero puede estar desactualizado).
      return Object.entries(qtyByProduct)
        .map(([productId, requested]) => ({
          product: this.models["product.product"].get(parseInt(productId)),
          requested,
        }))
        .filter(({ product, requested }) => {
          if (!product?.is_storable) {
            return false;
          }
          const rounding = product.uom_id?.rounding || 0.01;
          return requested - product.qty_available > rounding / 2;
        })
        .map(({ product, requested }) => ({
          name: product.display_name,
          requested,
          available: product.qty_available,
        }));
    }
  },
});

patch(PosAccessRightPlugin.prototype, {
  // El core muestra "Crear producto" del menú según este getter.
  get hasProductCreationAccess() {
    return this.config.allow_product_creation_in_pos === true && super.hasProductCreationAccess;
  },
});
