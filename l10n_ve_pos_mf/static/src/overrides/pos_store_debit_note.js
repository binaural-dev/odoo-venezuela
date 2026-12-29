/** @odoo-module **/

import { PosStore } from "@point_of_sale/app/services/pos_store";
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";

patch(PosStore.prototype, {
    /**
     * Datos fiscales de la factura afectada por una nota de débito. Tras
     * recargar la caja la orden origen puede no estar en memoria.
     */
    async _mfGetDebitOriginData(order) {
        const origin = order.debit_origin_order_id;
        if (origin?.mf_invoice_number) {
            return origin;
        }
        const originId = origin?.id || order.raw?.debit_origin_order_id;
        if (!originId) {
            return null;
        }
        try {
            const [data] = await this.data.call("pos.order", "read", [
                [originId],
                ["date_order", "fiscal_machine", "mf_invoice_number"],
            ]);
            return data || null;
        } catch (error) {
            console.error("MF:: No se pudo leer la factura afectada", error);
            return null;
        }
    },

    async get_data_invoice(order) {
        const data = await super.get_data_invoice(...arguments);
        if (!data.valid || !(order.debit_origin_order_id || order.raw?.debit_origin_order_id)) {
            return data;
        }
        const origin = await this._mfGetDebitOriginData(order);
        if (!origin?.mf_invoice_number) {
            return {
                valid: false,
                message: _t("La factura afectada no tiene número de factura fiscal registrado"),
            };
        }
        if (!this.is_same_mf(origin.fiscal_machine)) {
            return {
                valid: false,
                message: _t(
                    "El documento fue impreso desde la Maquina %(serial)s",
                    { serial: origin.fiscal_machine }
                ),
            };
        }
        data.type = "out_debit";
        data.invoice_affected = {
            number: origin.mf_invoice_number,
            serial_machine: origin.fiscal_machine,
            // Mismo formato que las notas de crédito.
            date: new Date(origin.date_order).toLocaleDateString("es-ES"),
        };
        // La línea por concepto se imprime con lo que escribió el cajero.
        [...(order.lines || [])].forEach((line, index) => {
            if (line.full_product_name && data.invoice_lines?.[index]) {
                data.invoice_lines[index].name = this.normalizeProductName(
                    line.full_product_name.replace(/^\[[^\]]*\]\s*/, "")
                );
            }
        });
        return data;
    },
});
