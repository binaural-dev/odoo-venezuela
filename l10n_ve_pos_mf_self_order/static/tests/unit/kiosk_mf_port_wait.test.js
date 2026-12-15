import { describe, expect, test } from "@odoo/hoot";
import { SelfOrder } from "@pos_self_order/app/services/self_order_service";
import {
    KIOSK_MF_PORT_RETRY_DELAY_MS,
    KIOSK_MF_PORT_WAIT_ATTEMPTS,
} from "@l10n_ve_pos_mf_self_order/overrides/self_order_fiscal";
import { patchWithCleanup } from "@web/../tests/web_test_helpers";

// Ticket 16867: tras el pago con tarjeta, el VPOS de Megasoft imprime el
// comprobante NO FISCAL por el mismo puerto de la máquina fiscal. Si el Kiosko
// intenta imprimir la factura mientras el puerto sigue tomado, `connect()`
// devuelve false. Las impresiones deben esperar el puerto (reintentar la
// conexión) en vez de fallar al primer intento.

/** Driver falso: el puerto queda ocupado durante `busyAttempts` conexiones. */
function fakePrinter({ busyAttempts = 0 } = {}) {
    const printer = {
        isConnected: false,
        connectCalls: 0,
        printCalls: 0,
        disconnectCalls: 0,
        async connect() {
            this.connectCalls++;
            this.isConnected = this.connectCalls > busyAttempts;
            return this.isConnected;
        },
        async disconnect() {
            this.disconnectCalls++;
            this.isConnected = false;
        },
        async reprintDocument() {
            this.printCalls++;
            return { success: true };
        },
    };
    return printer;
}

/** `this` falso con los métodos reales del parche y pausas instantáneas. */
function fakeSelfOrder() {
    const waits = [];
    const self = {
        waits,
        _waitForFiscalPort: async (ms) => waits.push(ms),
        ensureFiscalPrinterConnected: SelfOrder.prototype.ensureFiscalPrinterConnected,
        _releaseFiscalPrinterConnection: SelfOrder.prototype._releaseFiscalPrinterConnection,
        getFiscalPrinter: () => window.fiscalPrinter,
    };
    return self;
}

function installPrinter(printer) {
    if (!("serial" in navigator)) {
        patchWithCleanup(navigator, { serial: {} });
    }
    patchWithCleanup(window, { fiscalPrinter: printer });
}

describe("Kiosko: espera del puerto de la máquina fiscal (ti 16867)", () => {
    test("con waitForPort reintenta hasta que el puerto queda libre", async () => {
        const printer = fakePrinter({ busyAttempts: 3 });
        installPrinter(printer);
        const self = fakeSelfOrder();

        const result = await self.ensureFiscalPrinterConnected({ waitForPort: true });

        expect(result).toBe(printer);
        expect(printer.isConnected).toBe(true);
        expect(printer.connectCalls).toBe(4);
        expect(self.waits).toEqual([
            KIOSK_MF_PORT_RETRY_DELAY_MS,
            KIOSK_MF_PORT_RETRY_DELAY_MS,
            KIOSK_MF_PORT_RETRY_DELAY_MS,
        ]);
    });

    test("se rinde tras el máximo de intentos sin pausa final", async () => {
        const printer = fakePrinter({ busyAttempts: 999 });
        installPrinter(printer);
        const self = fakeSelfOrder();

        const result = await self.ensureFiscalPrinterConnected({ waitForPort: true });

        expect(result.isConnected).toBe(false);
        expect(printer.connectCalls).toBe(KIOSK_MF_PORT_WAIT_ATTEMPTS);
        expect(self.waits.length).toBe(KIOSK_MF_PORT_WAIT_ATTEMPTS - 1);
    });

    test("sin waitForPort hace un solo intento (Comprobar estado del Debug)", async () => {
        const printer = fakePrinter({ busyAttempts: 1 });
        installPrinter(printer);
        const self = fakeSelfOrder();

        const result = await self.ensureFiscalPrinterConnected();

        expect(result.isConnected).toBe(false);
        expect(printer.connectCalls).toBe(1);
        expect(self.waits).toEqual([]);
    });

    test("si ya está conectada no vuelve a conectar", async () => {
        const printer = fakePrinter();
        printer.isConnected = true;
        installPrinter(printer);
        const self = fakeSelfOrder();

        await self.ensureFiscalPrinterConnected({ waitForPort: true });

        expect(printer.connectCalls).toBe(0);
    });

    test("la reimpresión espera el puerto, imprime una sola vez y lo libera", async () => {
        const printer = fakePrinter({ busyAttempts: 2 });
        installPrinter(printer);
        const self = fakeSelfOrder();

        const result = await SelfOrder.prototype.reprintKioskFiscalCopy.call(self, {
            mf_invoice_number: "286",
        });

        expect(result).toEqual({ valid: true });
        expect(printer.connectCalls).toBe(3);
        expect(printer.printCalls).toBe(1);
        expect(printer.disconnectCalls).toBe(1);
        expect(printer.isConnected).toBe(false);
    });
});
