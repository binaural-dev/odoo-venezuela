/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { accountTaxHelpers } from "@account/helpers/account_tax";
import { PosOrder } from "@point_of_sale/app/models/pos_order";
import { PosOrderline } from "@point_of_sale/app/models/pos_order_line";
import { MF_UNIT_BASE_KEY, mfSetUnitAmounts } from "./mf_unit_amounts";

/**
 * Total de la orden igual al que imprime la máquina fiscal con IVA incluido
 * (ticket 17390). Va también en el paquete del autopago
 * (`l10n_ve_pos_mf_self_order`): este archivo no puede importar nada propio de
 * la caja.
 *
 * - En borrador manda la configuración de la caja (`pos.config.mf_unit_base`).
 * - Al cobrar, la orden queda marcada en `extra_tax_data` de sus líneas, que es
 *   lo que leen el servidor (factura y cierre) y la caja al volver a cargarla.
 *   Una orden cobrada sin la marca (antes de este cambio) conserva los montos
 *   con que se cobró.
 */
patch(accountTaxHelpers, {
    add_tax_details_in_base_lines(baseLines, company) {
        mfSetUnitAmounts(baseLines, company);
        return super.add_tax_details_in_base_lines(...arguments);
    },
});

patch(PosOrder.prototype, {
    /**
     * ¿Se valora como la MF una orden que todavía no se cobró? Una orden
     * operativa (`binaural_operative_pos`) es un documento interno que no va a
     * la máquina.
     */
    _mfAppliesUnitBase() {
        return Boolean(this.config?.mf_unit_base) && !this.isOperative;
    },

    /** Deja en las líneas la marca con la que se cobra la orden. */
    _mfStampUnitBase() {
        if (this.state !== "draft") {
            return;
        }
        const applies = this._mfAppliesUnitBase();
        for (const line of this.lines) {
            if (Boolean(line.extra_tax_data?.[MF_UNIT_BASE_KEY]) === applies) {
                continue;
            }
            const { [MF_UNIT_BASE_KEY]: _stamp, ...extraTaxData } = line.extra_tax_data || {};
            if (applies) {
                extraTaxData[MF_UNIT_BASE_KEY] = true;
            }
            line.extra_tax_data = Object.keys(extraTaxData).length ? extraTaxData : false;
        }
    },

    setOrderPrices() {
        this._mfStampUnitBase();
        return super.setOrderPrices(...arguments);
    },
});

patch(PosOrderline.prototype, {
    prepareBaseLineForTaxesComputationExtraValues(customValues = {}) {
        const values = super.prepareBaseLineForTaxesComputationExtraValues(...arguments);
        values[MF_UNIT_BASE_KEY] = this._mfUnitBaseMode();
        return values;
    },

    /**
     * Cómo valora la MF la línea: "unit" (base de la unidad a 4 decimales ×
     * cantidad), "line" (mínimo fiscal: la línea completa) o false.
     *
     * El mínimo fiscal se reconoce solo por los datos de la línea, no por la
     * marca `_mf_fiscal_min`, que vive en memoria: el servidor no la conoce.
     *
     * KEEP IN SYNC WITH: models/pos_order_line.py :: _mf_unit_base_mode
     */
    _mfUnitBaseMode() {
        const order = this.order_id;
        const applies =
            !order || order.state === "draft"
                ? order?._mfAppliesUnitBase()
                : this.extra_tax_data?.[MF_UNIT_BASE_KEY];
        if (!applies) {
            return false;
        }
        const isFiscalMin =
            this._mfMatchesFiscalMinData?.() || this.refunded_orderline_id?._mfMatchesFiscalMinData?.();
        return isFiscalMin ? "line" : "unit";
    },
});
