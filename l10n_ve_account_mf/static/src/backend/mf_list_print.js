/** @odoo-module **/

import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { ListController } from "@web/views/list/list_controller";
import {
    ensureConnected,
    getBackendFiscalPrinter,
    toBackendValues,
    toDriverOrder,
} from "./mf_webserial_service";

const PRINT_FIELDS = [
    "display_name",
    "move_type",
    "state",
    "print_type",
    "correlative",
    "is_debit_journal",
    "mf_invoice_number",
];

/**
 * Métodos de impresión de un documento, con las mismas condiciones de los
 * botones del formulario; null si no se imprime por máquina fiscal.
 */
export function getPrintMethods(move) {
    if (
        move.state !== "posted" ||
        move.print_type !== "fiscal" ||
        move.correlative ||
        move.mf_invoice_number
    ) {
        return null;
    }
    if (move.move_type === "out_refund") {
        return ["check_print_out_refund", "print_out_refund", "printCreditNote"];
    }
    if (move.move_type !== "out_invoice") {
        return null;
    }
    return move.is_debit_journal
        ? ["check_print_debit_note", "print_debit_note", "printDebitNote"]
        : ["check_print_out_invoice", "print_out_invoice", "printInvoice"];
}

function errorMessage(error) {
    return error?.data?.message || error?.message || _t("Error de comunicación con la máquina fiscal");
}

/**
 * Imprime los documentos uno por uno, en el orden recibido. Uno que Odoo no
 * deja imprimir se salta; si falla la máquina o no se guarda el número fiscal,
 * se detiene: no se sabe en qué estado quedó.
 *
 * @returns {Promise<{printed: string[], errors: string[]}>}
 */
export async function printMoves(orm, driver, moves) {
    const printed = [];
    const errors = [];
    for (const move of moves) {
        const [checkMethod, persistMethod, driverMethod] = getPrintMethods(move);
        const logFailure = (reason) =>
            orm
                .call("account.move", "log_mf_print_failure", [move.id], {
                    action: persistMethod,
                    reason,
                })
                .catch((error) => console.warn("MfListPrint:: sin registro en el chatter", error));

        let payload;
        try {
            payload = await orm.call("account.move", checkMethod, [move.id]);
        } catch (error) {
            errors.push(`${move.display_name}: ${errorMessage(error)}`);
            continue;
        }
        if (payload?.valid === false) {
            errors.push(`${move.display_name}: ${payload.message || _t("Documento no válido")}`);
            continue;
        }

        let response;
        try {
            response = await driver[driverMethod](toDriverOrder(payload));
        } catch (error) {
            response = { success: false, error: errorMessage(error) };
        }
        if (!response.success) {
            const reason = response.error || _t("Error del driver al imprimir");
            await logFailure(reason);
            errors.push(`${move.display_name}: ${reason}`);
            break;
        }

        const values = toBackendValues(response);
        const number = values.data.sequence;
        try {
            const warning = await orm.call("account.move", persistMethod, [move.id, values]);
            printed.push(`${move.display_name} → ${number}`);
            if (warning?.params?.message) {
                errors.push(`${move.display_name}: ${warning.params.message}`);
            }
        } catch (error) {
            errors.push(
                _t(
                    "%(name)s: se imprimió con el número %(number)s, pero no se guardó en Odoo. No la vuelvas a imprimir. %(error)s",
                    { name: move.display_name, number, error: errorMessage(error) }
                )
            );
            break;
        }
    }
    return { printed, errors };
}

/** «Imprimir en máquina fiscal» en el menú Acciones de la lista de facturas. */
patch(ListController.prototype, {
    getStaticActionMenuItems() {
        const items = super.getStaticActionMenuItems(...arguments);
        if (this.props.resModel === "account.move") {
            items.mfPrint = {
                sequence: 5,
                icon: "fa fa-print",
                description: _t("Imprimir en máquina fiscal"),
                callback: () => this.mfPrintSelected(),
            };
        }
        return items;
    },

    async mfPrintSelected() {
        const { orm, dialog, notification } = this.env.services;
        const title = _t("Máquina Fiscal");
        if (!("serial" in navigator)) {
            notification.add(
                _t("Este navegador no soporta Web Serial API. Usa Chrome/Edge en contexto seguro (https o localhost)."),
                { title, type: "danger", sticky: true }
            );
            return;
        }
        const resIds = await this.model.root.getResIds(true);
        const records = await orm.read("account.move", resIds, PRINT_FIELDS);
        // Por orden de creación: una nota de crédito va después de su factura.
        const moves = records.filter(getPrintMethods).sort((a, b) => a.id - b.id);
        const skipped = records.length - moves.length;
        if (!moves.length) {
            notification.add(
                _t("Ninguno de los documentos seleccionados está publicado y pendiente de imprimir en la máquina fiscal."),
                { title, type: "warning" }
            );
            return;
        }
        let body = _t("Se imprimirán %s documentos fiscales, uno por uno.", moves.length);
        if (skipped) {
            body += " " + _t("Se omiten %s: sin publicar, ya impresos o que no van por máquina fiscal.", skipped);
        }
        dialog.add(ConfirmationDialog, {
            title,
            body,
            confirmLabel: _t("Imprimir"),
            confirm: () => this.mfPrintMoves(moves),
            cancel: () => {},
        });
    },

    async mfPrintMoves(moves) {
        const { orm, notification, ui } = this.env.services;
        const title = _t("Máquina Fiscal");
        const driver = getBackendFiscalPrinter();
        let result = { printed: [], errors: [] };
        ui.block({ message: _t("Imprimiendo en la máquina fiscal, no cierres esta pestaña...") });
        try {
            if (await ensureConnected(driver)) {
                result = await printMoves(orm, driver, moves);
            } else {
                result.errors.push(
                    _t("No se pudo conectar con la máquina fiscal. Verifica el cable y el puerto.")
                );
            }
        } catch (error) {
            result.errors.push(errorMessage(error));
        } finally {
            ui.unblock();
        }
        if (result.printed.length) {
            notification.add(result.printed.join(", "), {
                title: _t("Impresos: %(done)s de %(total)s", {
                    done: result.printed.length,
                    total: moves.length,
                }),
                type: "success",
                sticky: true,
            });
        }
        for (const message of result.errors) {
            notification.add(message, { title, type: "danger", sticky: true });
        }
        await this.model.load();
    },
});
