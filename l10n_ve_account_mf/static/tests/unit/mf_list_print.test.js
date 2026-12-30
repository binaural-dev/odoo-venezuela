/** @odoo-module **/

import { describe, expect, test } from "@odoo/hoot";
import { getPrintMethods, printMoves } from "@l10n_ve_account_mf/backend/mf_list_print";

describe.current.tags("headless");

const move = (id, values = {}) => ({
    id,
    display_name: `INV/${id}`,
    move_type: "out_invoice",
    state: "posted",
    print_type: "fiscal",
    correlative: false,
    is_debit_journal: false,
    mf_invoice_number: false,
    ...values,
});

/** `orm` que registra las llamadas; `replies` da la respuesta de cada una. */
function mockOrm(replies = {}) {
    const calls = [];
    return {
        calls,
        async call(_model, method, [id]) {
            calls.push(`${method}:${id}`);
            const reply = replies[`${method}:${id}`];
            if (reply instanceof Error) {
                throw reply;
            }
            return reply ?? (method.startsWith("check_") ? { valid: true, invoice_lines: [] } : null);
        },
    };
}

/** Máquina que numera desde el 100, o falla en los intentos de `failAt`. */
function mockDriver(failAt = []) {
    let attempt = 0;
    const print = async () => {
        attempt++;
        return failAt.includes(attempt)
            ? { success: false, error: "Sin papel" }
            : { success: true, invoiceNumber: String(99 + attempt), serial: "Z7C" };
    };
    return { printInvoice: print, printCreditNote: print, printDebitNote: print };
}

test("solo documentos publicados, fiscales y sin número fiscal", () => {
    expect(getPrintMethods(move(1))[2]).toBe("printInvoice");
    expect(getPrintMethods(move(1, { is_debit_journal: true }))[2]).toBe("printDebitNote");
    expect(getPrintMethods(move(1, { move_type: "out_refund" }))[2]).toBe("printCreditNote");
    for (const values of [
        { state: "draft" },
        { print_type: "free" },
        { correlative: "00-1" },
        { mf_invoice_number: "726" },
        { move_type: "in_invoice" },
    ]) {
        expect(getPrintMethods(move(1, values))).toBe(null);
    }
});

test("imprime y guarda uno por uno", async () => {
    const orm = mockOrm();
    const { printed, errors } = await printMoves(orm, mockDriver(), [move(1), move(2)]);
    expect(printed).toEqual(["INV/1 → 100", "INV/2 → 101"]);
    expect(errors).toEqual([]);
    expect(orm.calls).toEqual([
        "check_print_out_invoice:1",
        "print_out_invoice:1",
        "check_print_out_invoice:2",
        "print_out_invoice:2",
    ]);
});

test("si Odoo no deja imprimir uno, sigue con el próximo", async () => {
    const orm = mockOrm({ "check_print_out_invoice:1": new Error("Con saldo pendiente") });
    const { printed, errors } = await printMoves(orm, mockDriver(), [move(1), move(2)]);
    expect(printed.length).toBe(1);
    expect(errors).toEqual(["INV/1: Con saldo pendiente"]);
});

test("si falla la máquina, se detiene y deja registro", async () => {
    const orm = mockOrm();
    const { printed, errors } = await printMoves(orm, mockDriver([1]), [move(1), move(2)]);
    expect(printed).toEqual([]);
    expect(errors).toEqual(["INV/1: Sin papel"]);
    expect(orm.calls).toEqual(["check_print_out_invoice:1", "log_mf_print_failure:1"]);
});

test("si no se guarda el número fiscal, se detiene", async () => {
    const orm = mockOrm({ "print_out_invoice:1": new Error("Sin conexión") });
    const { printed, errors } = await printMoves(orm, mockDriver(), [move(1), move(2)]);
    expect(printed).toEqual([]);
    expect(errors.length).toBe(1);
    expect(orm.calls.at(-1)).toBe("print_out_invoice:1");
});
