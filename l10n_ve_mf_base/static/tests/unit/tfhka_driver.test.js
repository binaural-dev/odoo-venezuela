/** @odoo-module */

import { describe, expect, test } from "@odoo/hoot";
import { FiscalProtocol } from "@l10n_ve_mf_base/core/FiscalProtocol";
import { SerialConnection } from "@l10n_ve_mf_base/core/SerialConnection";
import { StatusParser } from "@l10n_ve_mf_base/core/StatusParser";
import { TfhkaDriver } from "@l10n_ve_mf_base/drivers/TfhkaDriver";
import { MockSerialConnection } from "./MockSerialConnection";

function buildS1Payload({
    lastInvoiceNumber = 0,
    lastNCNumber = 0,
    dailyClosureCounter = 0,
    serialMachine = "Z1F0000000",
    rif = "J123456789",
    salesSubtotal = 0,
}) {
    const fields = [
        "01",
        String(salesSubtotal).padStart(12, "0"),
        String(lastInvoiceNumber).padStart(8, "0"),
        "00000001",
        "00000000",
        "00000000",
        String(dailyClosureCounter),
        "00000000",
        rif,
        serialMachine,
        "120000",
        "200626",
        String(lastNCNumber).padStart(8, "0"),
        "00000001",
    ];

    return `S1${fields.join("\n")}`;
}

// Formato largo de S1 (16 campos): el que devuelve la HKA80 medida en la
// tarea 85447. Trae el contador de notas de débito, que el corto no tiene.
function buildS1LongPayload({
    lastInvoiceNumber = 0,
    lastDebitNoteNumber = 0,
    lastNCNumber = 0,
    dailyClosureCounter = 0,
    serialMachine = "Z1F0000000",
    rif = "J123456789",
    salesSubtotal = 0,
}) {
    const fields = [
        "01",
        String(salesSubtotal).padStart(17, "0"),
        String(lastInvoiceNumber).padStart(8, "0"),
        "00000001",
        String(lastDebitNoteNumber).padStart(8, "0"),
        "00000000",
        String(lastNCNumber).padStart(8, "0"),
        "00000000",
        "00000000",
        "00000000",
        "0000",
        String(dailyClosureCounter).padStart(4, "0"),
        rif,
        serialMachine,
        "120000",
        "200626",
    ];

    return `S1${fields.join("\n")}`;
}

function buildS2Payload({ base = 0, paymentCount = 0, amountDue = base * 1.16 }) {
    const amount = (value) => ` ${String(Math.round(value * 100)).padStart(13, "0")}`;
    const fields = [
        amount(base),
        amount(base * 0.16),
        amount(base * 1.16),
        "000000",
        amount(amountDue),
        String(paymentCount).padStart(4, "0"),
        "1",
    ];
    return `S2${fields.join("\n")}\n`;
}

function lostAckOrder(payment_lines = [{ payment_method_code: "01", amount: 17316.0 }]) {
    return {
        partner: { vat: "V14739206", name: "MARIA VASQUEZ" },
        lines: [
            { product_code: "IFN-36W", product_name: "PANEL LED", fiscal_code: "1", quantity: 1, price_unit: 9298.04 },
            { product_code: "ECA96", product_name: "EXTENSION", fiscal_code: "1", quantity: 1, price_unit: 5629.54 },
        ],
        payment_lines,
        additional_lines: [],
        flag_21: "00",
        has_cashbox: false,
    };
}

async function connectedDriver() {
    const driver = new TfhkaDriver();
    driver.connection = new MockSerialConnection();
    driver.retryDelay = 0;
    await driver.connection.requestPort();
    driver.isConnected = true;
    driver.connection.setS1Payload(buildS1Payload({ lastInvoiceNumber: 455, serialMachine: "Z7C7047972" }));
    return driver;
}

function sentCommands(driver) {
    return driver.connection
        .getSentCommands()
        .map((cmd) => driver.connection._extractCommandFromFrame(cmd.raw))
        .filter((cmd) => cmd && cmd !== "ENQ");
}

/**
 * Suite de Tests para el Driver de Máquina Fiscal TFHKA
 * 
 * Tests implementados:
 * 1. Cálculo correcto de LRC (XOR checksum)
 * 2. Parsing de tramas con STX/ETX/LRC
 * 3. Reintentos automáticos ante NAK
 * 4. Detección de error de papel (STS2 bit 6)
 * 5. Detección de memoria fiscal llena (STS1 bit 4)
 * 6. Factura completa exitosa
 */

// ============ TESTS DE PROTOCOLO (FiscalProtocol) ============

describe("TFHKA - FiscalProtocol", () => {
    test("Cálculo correcto de LRC (XOR checksum)", () => {
        // Test 1: Comando simple "I0X" (Reporte X)
        const frame1 = FiscalProtocol.buildFrame("I0X");

        // La trama debe ser: STX + 'I' + '0' + 'X' + ETX + LRC
        expect(frame1[0]).toBe(0x02); // Inicia con STX (0x02)
        expect(frame1[1]).toBe(0x49); // Contiene 'I' (0x49)
        expect(frame1[2]).toBe(0x30); // Contiene '0' (0x30)
        expect(frame1[3]).toBe(0x58); // Contiene 'X' (0x58)
        expect(frame1[4]).toBe(0x03); // Contiene ETX (0x03)

        // Calcular LRC manualmente: 0x49 ^ 0x30 ^ 0x58 ^ 0x03 (sin STX)
        const expectedLRC1 = 0x49 ^ 0x30 ^ 0x58 ^ 0x03;
        expect(frame1[5]).toBe(expectedLRC1); // LRC correcto

        // Test 2: Comando con RIF "@J123456789"
        const frame2 = FiscalProtocol.buildFrame("@J123456789");
        const dataBytes = frame2.slice(1, frame2.length - 1);
        const calculatedLRC = FiscalProtocol.calculateLRC(dataBytes);
        expect(frame2[frame2.length - 1]).toBe(calculatedLRC); // LRC correcto para comando con RIF
    });

    test("Parsing de respuesta válida con STX/ETX/LRC", () => {
        // Construir una respuesta simulada: STX + "OK" + ETX + LRC
        const encoder = new TextEncoder();
        const data = encoder.encode("OK");

        const frameWithoutLRC = new Uint8Array(1 + data.length + 1);
        frameWithoutLRC[0] = FiscalProtocol.STX;
        frameWithoutLRC.set(data, 1);
        frameWithoutLRC[frameWithoutLRC.length - 1] = FiscalProtocol.ETX;

        const lrc = FiscalProtocol.calculateLRC(frameWithoutLRC.slice(1));
        const frame = new Uint8Array(frameWithoutLRC.length + 1);
        frame.set(frameWithoutLRC, 0);
        frame[frame.length - 1] = lrc;

        // Parsear
        const parsed = FiscalProtocol.parseResponse(frame);

        expect(Boolean(parsed.valid)).toBe(true); // Respuesta marcada como válida
        expect(parsed.data).toBe("OK"); // Data extraída correctamente
        expect(parsed.error).toBe(""); // Sin errores
    });

    test("Parsing de respuesta con LRC inválido", () => {
        // Construir trama con LRC incorrecto
        const frame = new Uint8Array([
            FiscalProtocol.STX,
            0x4F, // 'O'
            0x4B, // 'K'
            FiscalProtocol.ETX,
            0xFF  // LRC inválido (debería ser otro valor)
        ]);

        const parsed = FiscalProtocol.parseResponse(frame);

        expect(Boolean(parsed.valid)).toBe(false); // Respuesta marcada como inválida
        expect(Boolean(parsed.error.includes("LRC inválido"))).toBe(true); // Error de LRC detectado
    });

    test("Detección de ACK y NAK", () => {
        const ackFrame = new Uint8Array([FiscalProtocol.ACK]);
        const nakFrame = new Uint8Array([FiscalProtocol.NAK]);
        const otherFrame = new Uint8Array([0x42]); // Cualquier otro byte

        expect(Boolean(FiscalProtocol.isACK(ackFrame))).toBe(true); // ACK detectado correctamente
        expect(Boolean(FiscalProtocol.isACK(nakFrame))).toBe(false); // NAK no es ACK

        expect(Boolean(FiscalProtocol.isNAK(nakFrame))).toBe(true); // NAK detectado correctamente
        expect(Boolean(FiscalProtocol.isNAK(ackFrame))).toBe(false); // ACK no es NAK
        expect(Boolean(FiscalProtocol.isNAK(otherFrame))).toBe(false); // Otro byte no es NAK
    });
});

// ============ TESTS DE STATUS PARSER ============

describe("TFHKA - StatusParser", () => {
    test("Parser de STS1 (Estado de la impresora)", () => {
        // STS1 = 0x64 (0110 0100)
        // Bit 2 (Modo Fiscal) = 1
        // Bit 5 (Buffer Lleno) = 1
        const sts1 = 0x64;
        const state = StatusParser.parseSTS1(sts1);

        expect(Boolean(state.fiscalMode)).toBe(true); // Modo Fiscal detectado
        expect(Boolean(state.bufferFull)).toBe(true); // Buffer lleno detectado
        expect(Boolean(state.fiscalMemoryFull)).toBe(false); // Memoria fiscal no llena
        expect(Boolean(state.isFiscalReady)).toBe(true); // Estado: Fiscal en espera
    });

    test("Parser de STS2 (Errores de la impresora)", () => {
        // STS2 = 0x48 (0100 1000)
        // Bit 3 (Gaveta) = 1
        const sts2 = 0x48;
        const errors = StatusParser.parseSTS2(sts2);

        expect(Boolean(errors.drawerError)).toBe(true); // Error de gaveta detectado
        expect(Boolean(errors.paperError)).toBe(false); // Sin error de papel
        expect(Boolean(errors.criticalError)).toBe(false); // Sin error crítico
        expect(Boolean(errors.hasDrawerIssue)).toBe(true); // Helper: Gaveta con problema
    });

    test("Detección de error de papel (STS2 bit 6)", () => {
        // STS2 = 0x41 (Sin papel - bit 6 en alto)
        const sts2 = 0x41;
        const errors = StatusParser.parseSTS2(sts2);

        expect(Boolean(errors.paperError)).toBe(true); // Error de papel detectado
        expect(Boolean(errors.hasPaperIssue)).toBe(true); // Helper: Problema de papel
        expect(Boolean(StatusParser.isOperational(0x60, sts2))).toBe(false); // Impresora NO operativa por falta de papel
    });

    test("Detección de memoria fiscal llena (STS1 bit 4)", () => {
        // STS1 = 0x14 (Bit 4 en alto - memoria llena)
        const sts1 = 0x14;
        const state = StatusParser.parseSTS1(sts1);

        expect(Boolean(state.fiscalMemoryFull)).toBe(true); // Memoria fiscal llena detectada
        expect(Boolean(StatusParser.isOperational(sts1, 0x40))).toBe(false); // Impresora NO operativa por memoria llena
    });

    test("Estado operativo sin errores", () => {
        // STS1 = 0x60 (Fiscal en espera), STS2 = 0x40 (Sin errores)
        const sts1 = 0x60;
        const sts2 = 0x40;

        expect(Boolean(StatusParser.isOperational(sts1, sts2))).toBe(true); // Impresora operativa
        expect(Boolean(StatusParser.hasErrors(sts2))).toBe(false); // Sin errores activos

        const statusText = StatusParser.getStatusText(sts1, sts2);
        expect(Boolean(typeof statusText === "string" && statusText.length > 0)).toBe(true); // Texto de status correcto
    });
});

// ============ TESTS DE DRIVER (TfhkaDriver con Mock) ============

describe("TFHKA - TfhkaDriver (con MockSerialConnection)", () => {
    test("Conexión exitosa y lectura de status", async () => {
        const driver = new TfhkaDriver();
        driver.connection = new MockSerialConnection();

        // Configurar respuesta de status simulada (STS1=0x60, STS2=0x40)
        driver.connection.setNextResponse("STATUS");

        const connected = await driver.connect();
        expect(Boolean(connected)).toBe(true); // Driver conectado exitosamente

        const status = await driver.getStatus();
        expect(Boolean(status)).toBe(true); // Status recibido
        expect(Boolean(status.raw)).toBe(true); // Status contiene datos raw
    });

    test("Reintentos automáticos ante NAK (3 intentos)", async () => {
        const driver = new TfhkaDriver();
        driver.connection = new MockSerialConnection();
        driver.retryDelay = 10; // Reducir delay para testing

        await driver.connection.requestPort();
        driver.isConnected = true;

        // Configurar secuencia: NAK, NAK, ACK (éxito al 3er intento)
        driver.connection.setResponseSequence(["NAK", "NAK", "ACK"]);

        const result = await driver.sendCommand("I0X");

        expect(Boolean(result.success)).toBe(true); // Comando exitoso después de reintentos
        expect(result.data).toBe("ACK"); // Respuesta correcta recibida

        // Verificar que se enviaron 3 comandos
        const commandsHistory = driver.connection
            .getSentCommands()
            .filter((cmd) => !(cmd.raw?.length === 1 && cmd.raw[0] === FiscalProtocol.ENQ));
        expect(commandsHistory.length).toBe(3); // Se enviaron exactamente 3 comandos fiscales
    });

    test("Fallo después de agotar reintentos (3 NAK seguidos)", async () => {
        const driver = new TfhkaDriver();
        driver.connection = new MockSerialConnection();
        driver.retryDelay = 10;

        await driver.connection.requestPort();
        driver.isConnected = true;

        // Configurar 3 NAK seguidos (sin ACK)
        driver.connection.setResponseSequence(["NAK", "NAK", "NAK"]);

        const result = await driver.sendCommand("I0X");

        expect(Boolean(result.success)).toBe(false); // Comando falló después de reintentos
        expect(Boolean(result.error.includes("reintentos"))).toBe(true); // Error indica reintentos agotados
    });

    test("Apertura de gaveta (comando '0')", async () => {
        const driver = new TfhkaDriver();
        driver.connection = new MockSerialConnection();

        await driver.connection.requestPort();
        driver.isConnected = true;

        driver.connection.setNextResponse("ACK");

        const result = await driver.openDrawer();

        expect(Boolean(result.success)).toBe(true); // Gaveta abierta exitosamente

        // Verificar que se envió el comando correcto
        const lastCommand = driver.connection.getLastCommand();
        expect(Boolean(lastCommand.text.includes("0"))).toBe(true); // Comando '0' enviado
    });

    test("Impresión de Reporte X (comando 'I0X')", async () => {
        const driver = new TfhkaDriver();
        driver.connection = new MockSerialConnection();

        await driver.connection.requestPort();
        driver.isConnected = true;

        driver.connection.setNextResponse("ACK");

        const result = await driver.printReportX();

        expect(Boolean(result.success)).toBe(true); // Reporte X impreso exitosamente
        expect(Boolean(driver.connection.wasCommandSent("I0X"))).toBe(true); // Comando 'I0X' enviado
    });

    test("Impresión de Reporte Z (comando 'I0Z')", async () => {
        const driver = new TfhkaDriver();
        driver.connection = new MockSerialConnection();

        await driver.connection.requestPort();
        driver.isConnected = true;

        driver.connection.setNextResponse("ACK");

        const result = await driver.printReportZ();

        expect(Boolean(result.success)).toBe(true); // Reporte Z impreso exitosamente
        expect(Boolean(driver.connection.wasCommandSent("I0Z"))).toBe(true); // Comando 'I0Z' enviado
    });

    test("Impresión de factura con impuestos y métodos de pago", async () => {
        const driver = new TfhkaDriver();
        driver.connection = new MockSerialConnection();
        driver.retryDelay = 0;

        await driver.connection.requestPort();
        driver.isConnected = true;

        const mockOrder = {
            partner: {
                vat: "J123456789",
                name: "EMPRESA TEST",
            },
            lines: [
                {
                    product_name: "Producto Exento",
                    fiscal_code: "0",
                    quantity: 1,
                    price_unit: 10.0,
                },
                {
                    product_name: "Producto Reducido",
                    fiscal_code: "2",
                    quantity: 1,
                    price_unit: 20.0,
                }
            ],
            payment_lines: [
                { payment_method_code: "01", amount: 10.0 },
                { payment_method_code: "02", amount: 20.0 },
            ],
            additional_lines: [],
            flag_21: "00",
            has_cashbox: false,
        };

        driver.connection.setNextResponse("STATUS");
        driver.connection.setResponseSequence(["ACK", "ACK", "ACK", "ACK", "ACK", "ACK", "ACK", "ACK", "ACK", "ACK", "ACK"]);
        driver.connection.setS1Payload(buildS1Payload({
            lastInvoiceNumber: 863,
            dailyClosureCounter: 18,
            serialMachine: "Z1F0022949",
        }));

        const result = await driver.printInvoice(mockOrder);

        expect(Boolean(result.success)).toBe(true); // Factura impresa exitosamente
        expect(result.invoiceNumber).toBe("863"); // Número de factura retornado desde S1
        expect(result.serial).toBe("Z1F0022949"); // Serial retornado desde S1
        expect(result.reportZ).toBe(19); // Z afectado calculado desde contador diario

        const asciiHistory = driver.connection.getSentCommands().map((cmd) => cmd.ascii);
        expect(Boolean(asciiHistory.some((cmd) => cmd.includes("<STX>iR*J123456789<ETX>")))).toBe(true); // RIF enviado
        expect(Boolean(asciiHistory.some((cmd) => cmd.includes("<STX>iS*EMPRESA TEST<ETX>")))).toBe(true); // Razón social enviada
        expect(Boolean(asciiHistory.some((cmd) => cmd.startsWith("<STX> 0000001000")))).toBe(true); // Línea exenta enviada (tax code 0)
        expect(Boolean(asciiHistory.some((cmd) => cmd.startsWith("<STX>\"0000002000")))).toBe(true); // Línea reducida enviada (tax code 2)
        // El método de mayor monto (02, 20.00) es el que cierra con 1XX; el otro (01) va como 2XX.
        expect(Boolean(asciiHistory.some((cmd) => cmd.includes("<STX>201000000001000<ETX>")))).toBe(true); // Pago parcial método 01 (no-cierre) enviado como 2XX
        expect(Boolean(asciiHistory.some((cmd) => cmd.includes("<STX>202000000002000<ETX>")))).toBe(false); // El método de cierre (02) NO se envía como 2XX
        expect(Boolean(asciiHistory.some((cmd) => cmd.includes("<STX>102<ETX>")))).toBe(true); // Cierre fiscal con 1XX (102, mayor monto)
        expect(Boolean(asciiHistory.some((cmd) => cmd.includes("<STX>101<ETX>")))).toBe(false); // No cierra con 101 (el método de mayor monto es 02, no 01)
    });

    // ============ TESTS DE IGTF (manual TFHKA v1.1.0) ============

    test("_isDivisaPaymentMethod clasifica códigos 01-19 como nacional y 20-24 como divisa", () => {
        const driver = new TfhkaDriver();

        expect(Boolean(driver._isDivisaPaymentMethod("01"))).toBe(false); // 01 es nacional
        expect(Boolean(driver._isDivisaPaymentMethod("19"))).toBe(false); // 19 es nacional (límite superior)
        expect(Boolean(driver._isDivisaPaymentMethod("00"))).toBe(false); // 00 es nacional
        expect(Boolean(driver._isDivisaPaymentMethod("20"))).toBe(true); // 20 es divisa (límite inferior)
        expect(Boolean(driver._isDivisaPaymentMethod("24"))).toBe(true); // 24 es divisa (límite superior)
        expect(Boolean(driver._isDivisaPaymentMethod("25"))).toBe(false); // 25 fuera de rango IGTF, no es divisa
        expect(Boolean(driver._isDivisaPaymentMethod(20))).toBe(true); // Acepta número además de string
    });

    test("_hasDivisaPayment detecta si algún pago de la orden es en divisa", () => {
        const driver = new TfhkaDriver();

        // Sin divisa si todos los métodos son 01-19
        expect(Boolean(
            driver._hasDivisaPayment([{ payment_method_code: "01" }, { payment_method_code: "02" }])
        )).toBe(false);
        // Detecta divisa si al menos un método está en 20-24
        expect(Boolean(
            driver._hasDivisaPayment([{ payment_method_code: "01" }, { payment_method_code: "20" }])
        )).toBe(true);
        expect(Boolean(driver._hasDivisaPayment([]))).toBe(false); // Sin pagos, no hay divisa
        expect(Boolean(driver._hasDivisaPayment(undefined))).toBe(false); // payment_lines undefined no rompe, retorna false
    });

    test("IGTF: pago con divisa cierra con 199 (no con 1XX) y envía TODOS los métodos como 2XX", async () => {
        const driver = new TfhkaDriver();
        driver.connection = new MockSerialConnection();
        driver.retryDelay = 0;

        await driver.connection.requestPort();
        driver.isConnected = true;

        const mockOrder = {
            partner: { vat: "J123456789", name: "EMPRESA DIVISA TEST" },
            lines: [
                { product_name: "Producto Gravado", fiscal_code: "1", quantity: 1, price_unit: 100.0 },
            ],
            payment_lines: [
                { payment_method_code: "01", amount: 40.0 },  // nacional (mayor monto, normalmente cerraría con 1XX)
                { payment_method_code: "20", amount: 60.0 },  // DIVISA -> dispara IGTF
            ],
            additional_lines: [],
            flag_21: "00",
            has_cashbox: false,
        };

        driver.connection.setNextResponse("STATUS");
        driver.connection.setResponseSequence(new Array(20).fill("ACK"));
        driver.connection.setS1Payload(buildS1Payload({
            lastInvoiceNumber: 900,
            dailyClosureCounter: 20,
            serialMachine: "Z1F0022949",
        }));

        const result = await driver.printInvoice(mockOrder);
        expect(Boolean(result.success)).toBe(true); // Factura con pago en divisa impresa exitosamente

        const asciiHistory = driver.connection.getSentCommands().map((cmd) => cmd.ascii);

        // Ambos métodos deben ir como 2XX (incluyendo el de mayor monto, que normalmente
        // cerraría con 1XX si no hubiera divisa involucrada)
        expect(Boolean(asciiHistory.some((cmd) => cmd.includes("<STX>201000000004000<ETX>")))).toBe(true); // Pago nacional 01 enviado como 2XX
        expect(Boolean(asciiHistory.some((cmd) => cmd.includes("<STX>220000000006000<ETX>")))).toBe(true); // Pago en divisa 20 enviado como 2XX

        // NO debe enviarse ningún cierre directo 1XX (ni 101 ni 120)
        expect(Boolean(asciiHistory.some((cmd) => cmd.includes("<STX>101<ETX>")))).toBe(false); // No se envía 1XX (101) con divisa presente
        expect(Boolean(asciiHistory.some((cmd) => cmd.includes("<STX>120<ETX>")))).toBe(false); // No se envía 1XX (120) con divisa presente

        // El cierre debe ser el 199 final (siempre presente al cerrar el documento)
        expect(Boolean(asciiHistory.some((cmd) => cmd.includes("<STX>199<ETX>")))).toBe(true); // Cierre con 199 (obligatorio con IGTF)
    });

    // Pagos y cierre que recibe la impresora `serialMachine` en el orden enviado.
    async function foreignPaymentCommands(serialMachine, order, method = "printInvoice", buildS1 = buildS1LongPayload) {
        const driver = await connectedDriver();
        driver.connection.setS1Payload(
            buildS1({ lastInvoiceNumber: 900, lastNCNumber: 70, lastDebitNoteNumber: 20, serialMachine })
        );
        const result = await driver[method]({
            ...lostAckOrder([
                { payment_method_code: "20", amount: 60.0 },
                { payment_method_code: "01", amount: 40.0 },
                { payment_method_code: "22", amount: 30.0 },
            ]),
            invoice_affected: { number: "00000455", serial_machine: serialMachine, date: "28/12/2026" },
            ...order,
        });
        // El S1 corto no trae el número de la nota de débito.
        expect(result.success).toBe(method !== "printDebitNote" || buildS1 === buildS1LongPayload);
        expect(driver._printerSerial).toBe("");
        return sentCommands(driver).filter((cmd) => /^[12]\d\d/.test(cmd));
    }

    const ALL_PARTIAL = ["220000000006000", "201000000004000", "222000000003000", "199"];
    const DIRECT_CLOSE = ["201000000004000", "220000000006000", "122", "199"];

    // Una prueba por documento: cada impresión espera los tiempos reales del driver.
    for (const method of ["printInvoice", "printCreditNote", "printDebitNote"]) {
        test(`Tally 1140 (Z6C) ${method}: el último pago en divisas cierra como 1XX, con los pagos en Bs primero`, async () => {
            const order = { close_with_direct_payment: true };
            expect(await foreignPaymentCommands("Z6C3000455", order, method)).toEqual(DIRECT_CLOSE);
        });
    }

    test("Tally 1140 (Z6C) printDebitNote con el S1 corto: también cierra como 1XX", async () => {
        const order = { close_with_direct_payment: true };
        expect(
            await foreignPaymentCommands("Z6C3000455", order, "printDebitNote", buildS1Payload)
        ).toEqual(DIRECT_CLOSE);
    });

    test("Tally 1140 (Z6C): un solo pago en divisas va como 1XX y 199", async () => {
        const order = {
            close_with_direct_payment: true,
            payment_lines: [{ payment_method_code: "20", amount: 60.0 }],
        };
        expect(await foreignPaymentCommands("Z6C3000455", order)).toEqual(["120", "199"]);
    });

    test("Tally 1140 (Z6C) sin la opción (PdV, kiosco): todo como 2XX", async () => {
        expect(await foreignPaymentCommands("Z6C3000455", {})).toEqual(ALL_PARTIAL);
    });

    for (const serial of ["Z7C7046254", "Z1F0022949", "Z6A0000001", "Z6B0000001", ""]) {
        test(`Otro modelo (serial «${serial}») no cambia aunque la orden traiga la opción`, async () => {
            const order = { close_with_direct_payment: true };
            expect(await foreignPaymentCommands(serial, order)).toEqual(ALL_PARTIAL);
        });
    }

    for (const close_with_direct_payment of [false, true]) {
        test(`Tally 1140 (Z6C) sin divisas, opción ${close_with_direct_payment}: cierra en Bs como siempre`, async () => {
            const payment_lines = [
                { payment_method_code: "01", amount: 40.0 },
                { payment_method_code: "13", amount: 60.0 },
            ];
            expect(
                await foreignPaymentCommands("Z6C3000455", { payment_lines, close_with_direct_payment })
            ).toEqual(["201000000004000", "113", "199"]);
        });
    }

    test("Sin divisa: comportamiento normal se mantiene (cierre con 1XX, no 199 de pago)", async () => {
        const driver = new TfhkaDriver();
        driver.connection = new MockSerialConnection();
        driver.retryDelay = 0;

        await driver.connection.requestPort();
        driver.isConnected = true;

        const mockOrder = {
            partner: { vat: "J123456789", name: "EMPRESA NACIONAL TEST" },
            lines: [
                { product_name: "Producto Gravado", fiscal_code: "1", quantity: 1, price_unit: 100.0 },
            ],
            payment_lines: [
                { payment_method_code: "01", amount: 40.0 },
                { payment_method_code: "02", amount: 60.0 },
            ],
            additional_lines: [],
            flag_21: "00",
            has_cashbox: false,
        };

        driver.connection.setNextResponse("STATUS");
        driver.connection.setResponseSequence(new Array(20).fill("ACK"));
        driver.connection.setS1Payload(buildS1Payload({
            lastInvoiceNumber: 901,
            dailyClosureCounter: 20,
            serialMachine: "Z1F0022949",
        }));

        const result = await driver.printInvoice(mockOrder);
        expect(Boolean(result.success)).toBe(true); // Factura sin divisa impresa exitosamente

        const asciiHistory = driver.connection.getSentCommands().map((cmd) => cmd.ascii);

        // El de mayor monto (02, 60.00) debe cerrar con 1XX; el otro (01) va como 2XX
        expect(Boolean(asciiHistory.some((cmd) => cmd.includes("<STX>201000000004000<ETX>")))).toBe(true); // Pago no-cierre 01 enviado como 2XX
        expect(Boolean(asciiHistory.some((cmd) => cmd.includes("<STX>202000000006000<ETX>")))).toBe(false); // El método de cierre NO se envía como 2XX
        expect(Boolean(asciiHistory.some((cmd) => cmd.includes("<STX>102<ETX>")))).toBe(true); // Cierre directo con 1XX (102, mayor monto)
    });

    test("_parseS25Data calcula el monto de IGTF como diferencia entre total con y sin IGTF", () => {
        const driver = new TfhkaDriver();

        // Campos: bases, impuesto, totalConIgtf, cantArticulos, totalSinIgtf, cantPagos, tipoDocumento
        const payload = "S2\n0000000010000\n0000000001600\n0000000014980\n000001\n0000000011600\n0001\n1";
        const data = driver._parseS25Data(payload);

        expect(Boolean(data)).toBe(true); // Parseo exitoso
        expect(data.subtotalBases).toBe(100.0); // Subtotal de bases imponibles correcto
        expect(data.subtotalTax).toBe(16.0); // Subtotal de impuesto correcto
        expect(data.totalWithoutIgtf).toBe(116.0); // Monto a pagar sin IGTF correcto
        expect(data.totalWithIgtf).toBe(149.8); // Monto a pagar incluyendo IGTF correcto
        expect(data.igtfAmount).toBe(33.8); // IGTF calculado como diferencia (149.80 - 116.00)
        expect(data.documentType).toBe("1"); // Tipo de documento: Factura
        expect(data.documentTypeLabel).toBe("Factura"); // Label de tipo de documento correcto
    });

    test("_parseS25Data retorna null con payload vacío o insuficiente", () => {
        const driver = new TfhkaDriver();
        expect(driver._parseS25Data("")).toBe(null); // Payload vacío retorna null
        expect(driver._parseS25Data("S2\n123")).toBe(null); // Payload con muy pocos campos retorna null
    });

    test("_formatDisplayAmount formatea con punto de miles y coma decimal (formato venezolano)", () => {
        const driver = new TfhkaDriver();

        expect(driver._formatDisplayAmount(15)).toBe("15,00"); // Monto simple sin miles
        expect(driver._formatDisplayAmount(50)).toBe("50,00"); // Monto simple sin miles (2)
        expect(driver._formatDisplayAmount(39290.94)).toBe("39.290,94"); // Monto con miles y decimales
        expect(driver._formatDisplayAmount(1234567.89)).toBe("1.234.567,89"); // Monto con múltiples separadores de miles
        expect(driver._formatDisplayAmount(0)).toBe("0,00"); // Monto cero
        expect(driver._formatDisplayAmount(999.5)).toBe("999,50"); // Redondeo a 2 decimales
        expect(driver._formatDisplayAmount(1000)).toBe("1.000,00"); // Límite exacto de mil
    });

    test("Nota de crédito con pago en divisa también cierra con 199 (no 1XX)", async () => {
        const driver = new TfhkaDriver();
        driver.connection = new MockSerialConnection();
        driver.retryDelay = 0;

        await driver.connection.requestPort();
        driver.isConnected = true;

        const creditNoteOrder = {
            partner: { vat: "V17527041", name: "Cliente NC Divisa" },
            invoice_affected: {
                number: "900",
                serial_machine: "Z1F0022949",
                date: "20/06/2026",
            },
            lines: [
                { product_name: "Producto Devuelto", product_code: "P001", fiscal_code: "1", quantity: 1, price_unit: 60 },
            ],
            payment_lines: [{ payment_method_code: "20", amount: 60 }],
            additional_lines: [],
            flag_21: "00",
            has_cashbox: false,
        };

        driver.connection.setNextResponse("STATUS");
        driver.connection.setResponseSequence(new Array(20).fill("ACK"));
        driver.connection.setS1Payload(buildS1Payload({
            lastInvoiceNumber: 900,
            lastNCNumber: 1235,
            dailyClosureCounter: 20,
            serialMachine: "Z1F0022949",
        }));

        const result = await driver.printCreditNote(creditNoteOrder);
        expect(Boolean(result.success)).toBe(true); // NC con pago en divisa impresa exitosamente

        const asciiHistory = driver.connection.getSentCommands().map((cmd) => cmd.ascii);
        expect(Boolean(asciiHistory.some((cmd) => cmd.includes("<STX>220000000006000<ETX>")))).toBe(true); // Pago en divisa enviado como 2XX
        expect(Boolean(asciiHistory.some((cmd) => cmd.includes("<STX>120<ETX>")))).toBe(false); // No se envía cierre directo 1XX con divisa
        expect(Boolean(asciiHistory.some((cmd) => cmd.includes("<STX>199<ETX>")))).toBe(true); // Cierre con 199
    });

    test("Impresión de nota de crédito con secuencia fiscal correcta", async () => {
        const driver = new TfhkaDriver();
        driver.connection = new MockSerialConnection();
        driver.retryDelay = 0;

        await driver.connection.requestPort();
        driver.isConnected = true;

        const creditNoteOrder = {
            partner: {
                vat: "V17527041",
                name: "Cliente NC",
            },
            invoice_affected: {
                number: "863",
                serial_machine: "Z1F0022949",
                date: "20/06/2026",
            },
            lines: [
                {
                    product_name: "Producto Devuelto",
                    product_code: "P001",
                    fiscal_code: "1",
                    quantity: 2,
                    price_unit: 50,
                },
            ],
            payment_lines: [{ payment_method_code: "01", amount: 100 }],
            additional_lines: ["OPERADOR: TEST"],
            flag_21: "00",
            has_cashbox: false,
        };

        driver.connection.setNextResponse("STATUS");
        driver.connection.setResponseSequence(["ACK", "ACK", "ACK", "ACK", "ACK", "ACK", "ACK", "ACK", "ACK", "ACK", "ACK", "ACK", "ACK"]);
        driver.connection.setS1Payload(buildS1Payload({
            lastInvoiceNumber: 863,
            lastNCNumber: 1234,
            dailyClosureCounter: 18,
            serialMachine: "Z1F0022949",
        }));

        const result = await driver.printCreditNote(creditNoteOrder);

        expect(Boolean(result.success)).toBe(true); // Nota de crédito impresa exitosamente
        expect(result.invoiceNumber).toBe("1234"); // Número de nota de crédito leído desde S1

        const fiscalCommands = driver.connection
            .getSentCommands()
            .map((cmd) => cmd.ascii)
            .filter((cmd) => cmd.includes("<STX>") && !cmd.includes("<STX>S1<ETX>"));

        expect(Boolean(fiscalCommands.some((cmd) => cmd.includes("PH01")))).toBe(false); // No se envía PH01 en NC
        expect(Boolean(fiscalCommands[0].includes("<STX>iR*V17527041<ETX>"))).toBe(true); // NC inicia con iR*
        expect(Boolean(fiscalCommands[1].includes("<STX>iS*Cliente NC<ETX>"))).toBe(true); // NC continúa con iS*
        expect(Boolean(fiscalCommands.some((cmd) => cmd.includes("<STX>iF*00000863<ETX>")))).toBe(true); // Factura afectada enviada en iF*
        expect(Boolean(fiscalCommands.some((cmd) => cmd.includes("<STX>iI*Z1F0022949<ETX>")))).toBe(true); // Serial afectado enviado en iI*
        expect(Boolean(fiscalCommands.some((cmd) => cmd.includes("<STX>iD*20/06/2026<ETX>")))).toBe(true); // Fecha afectada enviada en iD*
        expect(Boolean(fiscalCommands.some((cmd) => cmd.includes("<STX>d1000000500000002000|P001|Producto Devuelto<ETX>")))).toBe(true); // Línea NC enviada con prefijo d
        expect(Boolean(fiscalCommands.some((cmd) => cmd.includes("<STX>101<ETX>")))).toBe(true); // Cierre NC con método de pago correcto
    });

    test("Código fiscal t0 se mapea como exento", async () => {
        const driver = new TfhkaDriver();
        driver.connection = new MockSerialConnection();
        driver.retryDelay = 0;

        await driver.connection.requestPort();
        driver.isConnected = true;

        const orderWithTaxPrefix = {
            partner: {
                vat: "V12345678",
                name: "CLIENTE EXENTO",
            },
            lines: [
                {
                    product_name: "Producto Exento Prefijo",
                    fiscal_code: "t0",
                    quantity: 1,
                    price_unit: 10.0,
                },
            ],
            payment_lines: [{ payment_method_code: "01", amount: 10.0 }],
            additional_lines: [],
            flag_21: "00",
            has_cashbox: false,
        };

        driver.connection.setNextResponse("STATUS");
        driver.connection.setResponseSequence(new Array(20).fill("ACK"));
        driver.connection.setS1Payload(buildS1Payload({
            lastInvoiceNumber: 1001,
            dailyClosureCounter: 20,
            serialMachine: "Z1F0022949",
        }));

        const result = await driver.printInvoice(orderWithTaxPrefix);
        expect(Boolean(result.success)).toBe(true); // Factura con fiscal_code t0 impresa exitosamente

        const asciiHistory = driver.connection.getSentCommands().map((cmd) => cmd.ascii);
        const exemptLine = asciiHistory.find((cmd) => cmd.includes("Producto Exento Prefijo"));
        expect(Boolean(exemptLine && exemptLine.startsWith("<STX> 0000001000"))).toBe(true); // La línea se envía como exenta (prefijo espacio)
        expect(Boolean(exemptLine && exemptLine.startsWith("<STX>!0000001000"))).toBe(false); // La línea no se envía como gravada (G)
    });

    test("_applyDiscount aplica porcentaje sobre la base y redondea", () => {
        // Espejo del helper en PosStore._applyDiscount sin requerir PosStore.
        const round = (value, decimals = 2) => Number(Number(value).toFixed(decimals));
        const applyDiscount = (unitPrice, percent) =>
            round(Number(unitPrice || 0) * (1 - Number(percent || 0) / 100));

        expect(applyDiscount(100, 10)).toBe(90); // 10% sobre 100 → 90.00
        expect(applyDiscount(100, 0)).toBe(100); // 0% sobre 100 → 100.00
        expect(applyDiscount(0, 10)).toBe(0); // Cualquier % sobre 0 → 0.00
        expect(applyDiscount(90, 10)).toBe(81); // Cascada: 100 → 90 → 81
        expect(applyDiscount(99.99, 10)).toBe(89.99); // Redondeo a 2 decimales
        expect(applyDiscount(50, 50)).toBe(25); // 50% sobre 50 → 25.00
        expect(applyDiscount(1, 100)).toBe(0); // 100% sobre 1 → 0.00
    });

    test("Descuento global (Strategy A) no envía q- y refleja monto en líneas", async () => {
        const driver = new TfhkaDriver();
        driver.connection = new MockSerialConnection();
        driver.retryDelay = 0;

        await driver.connection.requestPort();
        driver.isConnected = true;

        // Strategy A: el PosStore ya aplicó la cascada y la tasa global al price_unit.
        // Cada línea positiva llega con su precio base ya neto de descuento.
        const orderWithGlobalDiscount = {
            partner: {
                vat: "J123456789",
                name: "CLIENTE DESCUENTO",
            },
            lines: [
                {
                    product_name: "Producto A",
                    product_code: "A001",
                    fiscal_code: "1",
                    quantity: 1,
                    price_unit: 85,   // 100 base - 15% (10% global sobre base 100)
                },
            ],
            payment_lines: [{ payment_method_code: "01", amount: 85 }],
            global_discount_amount: 15,
            global_discount_rate: 15,
            global_clamped: false,
            additional_lines: [],
            flag_21: "00",
            has_cashbox: false,
        };

        driver.connection.setNextResponse("STATUS");
        driver.connection.setResponseSequence(new Array(30).fill("ACK"));
        driver.connection.setS1Payload(buildS1Payload({
            lastInvoiceNumber: 999,
            dailyClosureCounter: 20,
            serialMachine: "Z1F0022949",
        }));

        const result = await driver.printInvoice(orderWithGlobalDiscount);
        expect(Boolean(result.success)).toBe(true); // Factura con descuento global impresa exitosamente

        const asciiHistory = driver.connection.getSentCommands().map((cmd) => cmd.ascii);
        const close101Count = asciiHistory.filter((cmd) => cmd.includes("<STX>101<ETX>")).length;
        expect(Boolean(asciiHistory.some((cmd) => cmd.includes("<STX>q-")))).toBe(false); // No se envía q- con Strategy A
        // Línea informativa de descuento global con porcentaje y monto presentes (formato venezolano: coma decimal)
        expect(Boolean(
            asciiHistory.some((cmd) => cmd.includes("i00DESC. GLOBAL = 15,00<ETX>"))
        )).toBe(true);
        expect(Boolean(asciiHistory.some((cmd) => cmd.includes("Descuento Global<ETX>")))).toBe(false); // No hay línea negativa enviada como item
        expect(Boolean(asciiHistory.some((cmd) => cmd.includes("<STX>201000000008500<ETX>")))).toBe(false); // Pago único no se envía como parcial 2XX
        expect(close101Count).toBe(1); // Pago único con método 01 envía 101 una sola vez
        expect(result.global_discount_amount).toBe(15); // Monto del descuento global retornado al caller
        expect(result.global_discount_rate).toBe(15); // Tasa del descuento global retornada al caller
        expect(Boolean(result.global_clamped)).toBe(false); // Sin clamp en este caso
    });

    test("Descuento por monto en ítem (mínimo fiscal) envía q- tras el ítem", async () => {
        const driver = new TfhkaDriver();
        driver.connection = new MockSerialConnection();
        driver.retryDelay = 0;

        await driver.connection.requestPort();
        driver.isConnected = true;

        // Línea de 10 unidades con descuento 100% en el PdV: se factura en el
        // mínimo fiscal como 10 × 0,01 con descuento de 0,09 sobre el ítem.
        const orderWithFiscalMinLine = {
            partner: {
                vat: "J123456789",
                name: "CLIENTE MINIMO FISCAL",
            },
            lines: [
                {
                    product_name: "Producto A",
                    product_code: "A001",
                    fiscal_code: "1",
                    quantity: 10,
                    price_unit: 0.01,
                    discount_amount: 0.09,
                },
                {
                    product_name: "Producto B",
                    product_code: "B001",
                    fiscal_code: "1",
                    quantity: 1,
                    price_unit: 5,
                },
            ],
            payment_lines: [{ payment_method_code: "01", amount: 5.01 }],
            additional_lines: [],
            flag_21: "00",
            has_cashbox: false,
        };

        driver.connection.setNextResponse("STATUS");
        driver.connection.setResponseSequence(new Array(30).fill("ACK"));
        driver.connection.setS1Payload(buildS1Payload({
            lastInvoiceNumber: 999,
            dailyClosureCounter: 20,
            serialMachine: "Z1F0022949",
        }));

        const result = await driver.printInvoice(orderWithFiscalMinLine);
        expect(Boolean(result.success)).toBe(true); // Factura con línea de mínimo fiscal impresa

        // Sólo tramas de comando (<STX>...), sin sondeos de estado intermedios
        const frames = driver.connection
            .getSentCommands()
            .map((cmd) => cmd.ascii)
            .filter((cmd) => cmd.includes("<STX>"));
        const itemIndex = frames.findIndex((cmd) =>
            cmd.includes("<STX>!000000000100010000|A001|Producto A<ETX>")
        );
        expect(itemIndex >= 0).toBe(true); // Ítem enviado como 0,01 × 10,000 (cantidad real)
        expect(frames[itemIndex + 1].includes("<STX>q-000000009<ETX>")).toBe(true); // q- de 0,09 justo después del ítem
        expect(frames.filter((cmd) => cmd.includes("<STX>q-")).length).toBe(1); // Solo el ítem con descuento lleva q-
    });

    test("Nota de crédito con descuento por monto en ítem envía q- tras el ítem", async () => {
        const driver = new TfhkaDriver();
        driver.connection = new MockSerialConnection();
        driver.retryDelay = 0;

        await driver.connection.requestPort();
        driver.isConnected = true;

        // Devolución de una línea de mínimo fiscal de 3 unidades: 3 × 0,01
        // con descuento de 0,02 sobre el ítem (neto 0,01).
        const creditNoteOrder = {
            partner: { vat: "V17527041", name: "Cliente NC Minimo Fiscal" },
            invoice_affected: {
                number: "900",
                serial_machine: "Z1F0022949",
                date: "20/06/2026",
            },
            lines: [
                {
                    product_name: "Producto Devuelto",
                    product_code: "P001",
                    fiscal_code: "1",
                    quantity: 3,
                    price_unit: 0.01,
                    discount_amount: 0.02,
                },
            ],
            payment_lines: [{ payment_method_code: "01", amount: 0.01 }],
            additional_lines: [],
            flag_21: "00",
            has_cashbox: false,
        };

        driver.connection.setNextResponse("STATUS");
        driver.connection.setResponseSequence(new Array(20).fill("ACK"));
        driver.connection.setS1Payload(buildS1Payload({
            lastInvoiceNumber: 900,
            lastNCNumber: 1235,
            dailyClosureCounter: 20,
            serialMachine: "Z1F0022949",
        }));

        const result = await driver.printCreditNote(creditNoteOrder);
        expect(Boolean(result.success)).toBe(true); // NC con línea de mínimo fiscal impresa

        const frames = driver.connection
            .getSentCommands()
            .map((cmd) => cmd.ascii)
            .filter((cmd) => cmd.includes("<STX>"));
        const itemIndex = frames.findIndex((cmd) =>
            cmd.includes("<STX>d1000000000100003000|P001|Producto Devuelto<ETX>")
        );
        expect(itemIndex >= 0).toBe(true); // Ítem devuelto como 0,01 × 3,000
        expect(frames[itemIndex + 1].includes("<STX>q-000000002<ETX>")).toBe(true); // q- de 0,02 justo después del ítem
    });

    test("Descuento global (Strategy A) emite aviso adicional cuando es clampado", async () => {
        const driver = new TfhkaDriver();
        driver.connection = new MockSerialConnection();
        driver.retryDelay = 0;

        await driver.connection.requestPort();
        driver.isConnected = true;

        const orderWithClampedDiscount = {
            partner: {
                vat: "J123456789",
                name: "CLIENTE DESCUENTO",
            },
            lines: [
                {
                    product_name: "Producto A",
                    product_code: "A001",
                    fiscal_code: "1",
                    quantity: 1,
                    price_unit: 0,    // Base reducida al 100% por el clamp del PosStore
                },
            ],
            payment_lines: [{ payment_method_code: "01", amount: 0 }],
            global_discount_amount: 50,
            global_discount_rate: 100,
            global_clamped: true,
            additional_lines: [],
            flag_21: "00",
            has_cashbox: false,
        };

        driver.connection.setNextResponse("STATUS");
        driver.connection.setResponseSequence(new Array(30).fill("ACK"));
        driver.connection.setS1Payload(buildS1Payload({
            lastInvoiceNumber: 1000,
            dailyClosureCounter: 21,
            serialMachine: "Z1F0022949",
        }));

        const result = await driver.printInvoice(orderWithClampedDiscount);
        expect(Boolean(result.success)).toBe(true); // Factura con descuento clampado impresa

        const asciiHistory = driver.connection.getSentCommands().map((cmd) => cmd.ascii);
        // Línea informativa del descuento clampado presente (formato venezolano: coma decimal)
        expect(Boolean(
            asciiHistory.some((cmd) => cmd.includes("i00DESC. GLOBAL = 50,00<ETX>"))
        )).toBe(true);
        // Línea de aviso por clamp emitida
        expect(Boolean(
            asciiHistory.some((cmd) => cmd.includes("i01DESC. GLOBAL EXCEDIO SUBTOTAL<ETX>"))
        )).toBe(true);
        expect(Boolean(result.global_clamped)).toBe(true); // Bandera global_clamped=true hacia el caller
    });

    test("Header y footer del POS se envían como iXX", async () => {
        const driver = new TfhkaDriver();
        driver.connection = new MockSerialConnection();
        driver.retryDelay = 0;

        await driver.connection.requestPort();
        driver.isConnected = true;

        const orderWithHeaderFooter = {
            partner: {
                vat: "V12345678",
                name: "CLIENTE HEADER",
                address: "Av Principal Torre A Piso 2",
                phone: "0212-0000000",
            },
            lines: [
                {
                    product_name: "Producto Header Footer",
                    product_code: "HF01",
                    fiscal_code: "1",
                    quantity: 1,
                    price_unit: 10,
                },
            ],
            payment_lines: [{ payment_method_code: "01", amount: 10 }],
            header_lines: ["ENCABEZADO 1", "ENCABEZADO 2"],
            footer_lines: ["PIE 1"],
            additional_lines: ["OPERADOR: QA"],
            flag_21: "00",
            has_cashbox: false,
        };

        driver.connection.setNextResponse("STATUS");
        driver.connection.setResponseSequence(new Array(30).fill("ACK"));
        driver.connection.setS1Payload(buildS1Payload({
            lastInvoiceNumber: 1000,
            dailyClosureCounter: 20,
            serialMachine: "Z1F0022949",
        }));

        const result = await driver.printInvoice(orderWithHeaderFooter);
        expect(Boolean(result.success)).toBe(true); // Factura con header/footer impresa exitosamente

        const fiscalCommands = driver.connection.getSentCommands().map((cmd) => cmd.ascii);

        expect(Boolean(fiscalCommands.some((cmd) => cmd.includes("<STX>i02ENCABEZADO 1<ETX>")))).toBe(true); // Header línea 1 enviada
        expect(Boolean(fiscalCommands.some((cmd) => cmd.includes("<STX>i03ENCABEZADO 2<ETX>")))).toBe(true); // Header línea 2 enviada
        expect(Boolean(fiscalCommands.some((cmd) => cmd.includes("<STX>i00PIE 1<ETX>")))).toBe(true); // Footer línea 1 enviada
        expect(Boolean(fiscalCommands.some((cmd) => cmd.includes("<STX>i01OPERADOR: QA<ETX>")))).toBe(true); // Línea adicional se envía después del footer
    });

    test("Lectura y parsing de S3", async () => {
        const driver = new TfhkaDriver();
        driver.connection = new MockSerialConnection();

        await driver.connection.requestPort();
        driver.isConnected = true;

        const s3Payload = "S311600\n20800\n10000\n101230405";
        driver.connection.setNextResponse(s3Payload);

        const result = await driver.readS3Data();

        expect(Boolean(result.success)).toBe(true); // S3 leído correctamente
        expect(result.data.tax1.type).toBe("1"); // Tipo tasa 1 parseado
        expect(result.data.tax1.value).toBe(16); // Valor tasa 1 parseado
        expect(result.data.tax2.typeLabel).toBe("Incluido"); // Tipo de tasa 2 interpretado
        expect(result.data.igtf.value).toBe(1.23); // IGTF parseado con 2 decimales implícitos
        expect(result.data.systemFlags).toEqual([4, 5]); // Flags de sistema parseados
    });

    test("Error de conexión a la máquina fiscal", async () => {
        const driver = new TfhkaDriver();
        driver.connection = new MockSerialConnection();
        driver.isConnected = false;

        const result = await driver.printInvoice({
            partner: { vat: "J000000001", name: "SIN CONEXION" },
            lines: [{ product_name: "Producto", fiscal_code: "1", quantity: 1, price_unit: 10 }],
            payment_lines: [{ payment_method_code: "01", amount: 10 }],
            additional_lines: [],
            flag_21: "00",
            has_cashbox: false,
        });

        expect(Boolean(result.success)).toBe(false); // No imprime si la impresora está desconectada
        expect(Boolean(result.error.includes("Impresora no conectada"))).toBe(true); // Retorna mensaje de conexión
    });

    // ============ LOST ACK (ticket #15814) ============

    test("_parseS2Data reads base, amount due and payment count from a real S2 frame", () => {
        const driver = new TfhkaDriver();
        const totals = driver._parseS2Data(
            "S2 0000000000200\n 0000000000032\n 0000000000239\n000000\n 0000000000232\n0000\n1\n"
        );

        expect(totals).toEqual({ base: 2, amountDue: 2.32, paymentCount: 0 });
        expect(driver._parseS2Data("ACK")).toBe(null);
    });

    test("Unanswered item registered by the printer is not resent", async () => {
        const driver = await connectedDriver();
        let itemAnswered = false;
        driver.connection.setResponseHandler((command) => {
            if (command.includes("|ECA96|") && !itemAnswered) {
                itemAnswered = true;
                return null;
            }
            if (command === "S2") {
                return FiscalProtocol.buildFrame(buildS2Payload({ base: 14927.58 }));
            }
            return undefined;
        });

        const result = await driver.printInvoice(lostAckOrder());

        expect(result.success).toBe(true);
        expect(result.invoiceNumber).toBe("455");
        const commands = sentCommands(driver);
        expect(commands.filter((cmd) => cmd.includes("|ECA96|")).length).toBe(1);
        expect(commands.includes("S2")).toBe(true);
        expect(commands.includes("7")).toBe(false);
    });

    test("Unanswered item not registered by the printer is resent once", async () => {
        const driver = await connectedDriver();
        let itemAnswered = false;
        let s2Reads = 0;
        driver.connection.setResponseHandler((command) => {
            if (command.includes("|ECA96|") && !itemAnswered) {
                itemAnswered = true;
                return null;
            }
            if (command === "S2") {
                s2Reads++;
                const base = s2Reads === 1 ? 9298.04 : 14927.58;
                return FiscalProtocol.buildFrame(buildS2Payload({ base }));
            }
            return undefined;
        });

        const result = await driver.printInvoice(lostAckOrder());

        expect(result.success).toBe(true);
        expect(sentCommands(driver).filter((cmd) => cmd.includes("|ECA96|")).length).toBe(2);
    });

    test("Unanswered item that S2 cannot explain cancels the document with 7", async () => {
        const driver = await connectedDriver();
        driver.connection.setResponseHandler((command) => {
            if (command.includes("|ECA96|")) {
                driver.connection.setStatus({ fiscalTransactionInProgress: true });
                return null;
            }
            if (command === "S2") {
                return FiscalProtocol.buildFrame(buildS2Payload({ base: 20557.12 }));
            }
            return undefined;
        });

        const result = await driver.printInvoice(lostAckOrder());

        expect(result.success).toBe(false);
        const commands = sentCommands(driver);
        expect(commands.filter((cmd) => cmd.includes("|ECA96|")).length).toBe(1);
        expect(commands.includes("7")).toBe(true);
        expect(commands.some((cmd) => /^1\d{2}$/.test(cmd))).toBe(false);
    });

    test("Unanswered partial payment registered by the printer is not resent", async () => {
        const driver = await connectedDriver();
        let paymentAnswered = false;
        driver.connection.setResponseHandler((command) => {
            if (command.startsWith("202") && !paymentAnswered) {
                paymentAnswered = true;
                return null;
            }
            if (command === "S2") {
                return FiscalProtocol.buildFrame(buildS2Payload({ base: 14927.58, paymentCount: 1 }));
            }
            return undefined;
        });

        const result = await driver.printInvoice(
            lostAckOrder([
                { payment_method_code: "01", amount: 10000.0 },
                { payment_method_code: "02", amount: 7316.0 },
            ])
        );

        expect(result.success).toBe(true);
        expect(sentCommands(driver).filter((cmd) => cmd.startsWith("202")).length).toBe(1);
    });

    test("abortTransaction cancels with 7 before trying 9", async () => {
        const driver = await connectedDriver();
        driver.connection.setStatus({ fiscalTransactionInProgress: true });

        const aborted = await driver.abortTransaction();

        expect(aborted).toBe(true);
        expect(sentCommands(driver)).toEqual(["7"]);
    });
});

/**
 * Respuestas S1 en orden: la primera es la foto previa al documento, las
 * siguientes las lecturas posteriores. `null` simula que S1 no responde.
 */
function s1Reads(payloads, extra = () => undefined) {
    let reads = 0;
    return (command) => {
        if (command === "S1") {
            const payload = payloads[Math.min(reads++, payloads.length - 1)];
            if (payload === null) {
                return null;
            }
            const build = payload.long ? buildS1LongPayload : buildS1Payload;
            return FiscalProtocol.buildFrame(build(payload));
        }
        return extra(command);
    };
}

const NAK = () => new Uint8Array([FiscalProtocol.NAK]);
const SERIAL = "Z7C7047972";

function twoPaymentOrder() {
    return lostAckOrder([
        { payment_method_code: "01", amount: 10000 },
        { payment_method_code: "02", amount: 7316 },
    ]);
}

// Ticket 17095: con vuelto en moneda nacional los pagos van como "2XX" por lo
// entregado y el "199" cierra, para que la máquina imprima el cambio. Base de
// la orden 14.927,58 y monto a pagar 17.316,00 (lostAckOrder).
function changeOrder(payment_lines, has_change = true) {
    return { ...lostAckOrder(payment_lines), has_change };
}

function answerS2(driver, totals) {
    driver.connection.setResponseHandler((command) =>
        command === "S2" ? FiscalProtocol.buildFrame(buildS2Payload(totals)) : undefined
    );
}

describe("TFHKA - vuelto en moneda nacional (ticket 17095)", () => {
    test("Con vuelto en un método el pago va como 2XX por lo entregado y cierra el 199", async () => {
        const driver = await connectedDriver();
        answerS2(driver, { base: 14927.58, amountDue: 17316.0 });

        const result = await driver.printInvoice(
            changeOrder([{ payment_method_code: "19", amount: 20000.0 }])
        );

        expect(result.success).toBe(true);
        const commands = sentCommands(driver);
        const payment = commands.indexOf("219000002000000");
        expect(payment > commands.indexOf("S2")).toBe(true);
        expect(commands.indexOf("S2") > commands.indexOf("3")).toBe(true);
        expect(commands.indexOf("199") > payment).toBe(true);
        expect(commands.some((cmd) => /^1\d\d$/.test(cmd) && cmd !== "199")).toBe(false);
    });

    test("Con vuelto en varios métodos el que cruza el total va al final, sin 1XX", async () => {
        const driver = await connectedDriver();
        answerS2(driver, { base: 14927.58, amountDue: 17316.0 });

        const result = await driver.printInvoice(
            changeOrder([
                { payment_method_code: "01", amount: 15000.0 },
                { payment_method_code: "02", amount: 5000.0 },
            ])
        );

        expect(result.success).toBe(true);
        const payments = sentCommands(driver).filter((cmd) => /^[12]\d\d/.test(cmd) && cmd !== "199");
        expect(payments).toEqual(["202000000500000", "201000001500000"]);
    });

    test("Si los pagos no superan el monto a pagar de la máquina cierra con 1XX como antes", async () => {
        const driver = await connectedDriver();
        answerS2(driver, { base: 14927.58, amountDue: 17316.01 });

        const result = await driver.printInvoice(
            changeOrder([{ payment_method_code: "01", amount: 17316.0 }])
        );

        expect(result.success).toBe(true);
        const commands = sentCommands(driver);
        expect(commands.includes("101")).toBe(true);
        expect(commands.some((cmd) => cmd.startsWith("201"))).toBe(false);
    });

    test("Sin vuelto no consulta S2 y cierra con 1XX", async () => {
        const driver = await connectedDriver();

        const result = await driver.printInvoice(
            changeOrder([{ payment_method_code: "01", amount: 17316.0 }], false)
        );

        expect(result.success).toBe(true);
        const commands = sentCommands(driver);
        expect(commands.includes("S2")).toBe(false);
        expect(commands.includes("101")).toBe(true);
    });

    test("Con divisa no consulta S2: los pagos ya van como 2XX", async () => {
        const driver = await connectedDriver();

        const result = await driver.printInvoice(
            changeOrder([{ payment_method_code: "20", amount: 20000.0 }])
        );

        expect(result.success).toBe(true);
        const commands = sentCommands(driver);
        expect(commands.includes("S2")).toBe(false);
        expect(commands.includes("220000002000000")).toBe(true);
    });

    test("_changePaymentSequence solo ordena cuando el último pago cruza el monto a pagar", () => {
        const driver = new TfhkaDriver();
        const cash = { methodCode: "01", amount: 15000 };
        const card = { methodCode: "02", amount: 5000 };

        expect(driver._changePaymentSequence([cash, card], 17316)).toEqual([card, cash]);
        expect(driver._changePaymentSequence([cash, card], null)).toBe(null);
        expect(driver._changePaymentSequence([cash, card], 0)).toBe(null);
        expect(driver._changePaymentSequence([cash, card], 20000)).toBe(null);
        // 18.000 ya cubre 17.316 antes del pago de 20.000: el último no cruza.
        expect(
            driver._changePaymentSequence(
                [
                    { methodCode: "01", amount: 20000 },
                    { methodCode: "02", amount: 18000 },
                ],
                17316
            )
        ).toBe(null);
    });

    test("Sin respuesta al pago que cruza el total, S2 lo da por registrado y no se reenvía", async () => {
        const driver = await connectedDriver();
        let paymentAnswered = false;
        driver.connection.setResponseHandler((command) => {
            if (command.startsWith("219") && !paymentAnswered) {
                paymentAnswered = true;
                return null;
            }
            if (command === "S2") {
                return FiscalProtocol.buildFrame(
                    buildS2Payload({
                        base: 14927.58,
                        amountDue: paymentAnswered ? 0 : 17316.0,
                        paymentCount: paymentAnswered ? 1 : 0,
                    })
                );
            }
            return undefined;
        });

        const result = await driver.printInvoice(
            changeOrder([{ payment_method_code: "19", amount: 20000.0 }])
        );

        expect(result.success).toBe(true);
        const commands = sentCommands(driver);
        expect(commands.filter((cmd) => cmd.startsWith("219")).length).toBe(1);
        expect(commands.lastIndexOf("199") > commands.indexOf("219000002000000")).toBe(true);
        expect(commands.includes("7")).toBe(false);
    });

    test("Si S2 no se puede leer cierra con 1XX como sin vuelto", async () => {
        const driver = await connectedDriver();
        driver.connection.setResponseHandler((command) => (command === "S2" ? NAK() : undefined));

        const result = await driver.printInvoice(
            changeOrder([{ payment_method_code: "19", amount: 20000.0 }])
        );

        expect(result.success).toBe(true);
        const commands = sentCommands(driver);
        expect(commands.includes("S2")).toBe(true);
        expect(commands.includes("119")).toBe(true);
        expect(commands.some((cmd) => cmd.startsWith("219"))).toBe(false);
    });

    test("Dos pagos del mismo método con vuelto van como un solo 2XX", async () => {
        const driver = await connectedDriver();
        answerS2(driver, { base: 14927.58, amountDue: 17316.0 });

        const result = await driver.printInvoice(
            changeOrder([
                { payment_method_code: "01", amount: 10000.0 },
                { payment_method_code: "01", amount: 10000.0 },
            ])
        );

        expect(result.success).toBe(true);
        const payments = sentCommands(driver).filter((cmd) => /^[12]\d\d/.test(cmd) && cmd !== "199");
        expect(payments).toEqual(["201000002000000"]);
    });

    test("Si un pago anterior al último ya cubre el monto a pagar, cierra con 1XX como sin vuelto", async () => {
        const driver = await connectedDriver();
        answerS2(driver, { base: 14927.58, amountDue: 17316.0 });

        const result = await driver.printInvoice(
            changeOrder([
                { payment_method_code: "01", amount: 20000.0 },
                { payment_method_code: "02", amount: 18000.0 },
            ])
        );

        expect(result.success).toBe(true);
        const payments = sentCommands(driver).filter((cmd) => /^[12]\d\d/.test(cmd) && cmd !== "199");
        expect(payments).toEqual(["202000001800000", "101"]);
    });

    test("Una nota de crédito no usa el monto a pagar aunque los datos traigan vuelto", async () => {
        const driver = await connectedDriver();

        await driver.printCreditNote({
            ...changeOrder([{ payment_method_code: "01", amount: 20000.0 }]),
            amount_due: 17316.0,
            invoice_affected: { number: "455", serial_machine: "Z7C7047972", date: "21/12/2026" },
        });

        const commands = sentCommands(driver);
        expect(commands.includes("S2")).toBe(false);
        expect(commands.includes("101")).toBe(true);
        expect(commands.some((cmd) => cmd.startsWith("201"))).toBe(false);
    });
});

// Tarea 85447: medido en una HKA80, desde el primer pago el documento queda
// comprometido (ni "7" ni un reinicio lo anulan) y el "Subtotal de Ventas" de
// S1 solo sube con una factura válida.
describe("TFHKA - resultado verificado del documento", () => {
    test("Una factura exitosa devuelve lo de siempre, con la foto S1 antes de abrir", async () => {
        const driver = await connectedDriver();

        const result = await driver.printInvoice(lostAckOrder());

        expect(result.success).toBe(true);
        expect(result.invoiceNumber).toBe("455");
        expect("printed" in result).toBe(false);
        const commands = sentCommands(driver);
        expect(commands[0]).toBe("S1");
        expect(commands[1]).toBe("iR*V14739206");
        expect(commands.filter((cmd) => cmd === "S1").length).toBe(2);
    });

    test("Un pago registrado que se reporta como fallido devuelve la factura emitida", async () => {
        const driver = await connectedDriver();
        driver.connection.setResponseHandler(
            s1Reads(
                [
                    { lastInvoiceNumber: 455, salesSubtotal: 100000, serialMachine: SERIAL },
                    { lastInvoiceNumber: 456, salesSubtotal: 1592758, serialMachine: SERIAL },
                ],
                (command) => (command.startsWith("202") ? NAK() : undefined)
            )
        );

        const result = await driver.printInvoice(twoPaymentOrder());

        expect(result.success).toBe(true);
        expect(result.printed).toBe(true);
        expect(result.recovered).toBe(true);
        expect(result.invoiceNumber).toBe("456");
        expect(result.recovered_error).toInclude("202");
        expect(result.global_clamped).toBe(false);
    });

    test("Un ítem que falla antes de pagar deja la factura anulada: se puede reimprimir", async () => {
        const driver = await connectedDriver();
        driver.connection.setResponseHandler(
            s1Reads(
                [
                    { lastInvoiceNumber: 455, salesSubtotal: 100000, serialMachine: SERIAL },
                    { lastInvoiceNumber: 456, salesSubtotal: 100000, serialMachine: SERIAL },
                ],
                (command) => (command.includes("|ECA96|") ? NAK() : undefined)
            )
        );

        const result = await driver.printInvoice(lostAckOrder());

        expect(result.success).toBe(false);
        expect(result.printed).toBe(false);
        expect(result.error).toInclude("ECA96");
        // Sin pagos no hace falta consultar la máquina: solo la foto previa.
        expect(sentCommands(driver).filter((cmd) => cmd === "S1").length).toBe(1);
    });

    test("Si después de un pago no se consumió número, la factura no se emitió", async () => {
        const driver = await connectedDriver();
        driver.connection.setResponseHandler(
            s1Reads(
                [
                    { lastInvoiceNumber: 455, salesSubtotal: 100000, serialMachine: SERIAL },
                    { lastInvoiceNumber: 455, salesSubtotal: 100000, serialMachine: SERIAL },
                ],
                (command) => (command.startsWith("202") ? NAK() : undefined)
            )
        );

        const result = await driver.printInvoice(twoPaymentOrder());

        expect(result.success).toBe(false);
        expect(result.printed).toBe(false);
    });

    test("Una factura con un pago que sale anulada (+1, mismo subtotal, sin 199) se puede reimprimir", async () => {
        const driver = await connectedDriver();
        driver.connection.setResponseHandler(
            s1Reads(
                [
                    { lastInvoiceNumber: 455, salesSubtotal: 100000, serialMachine: SERIAL },
                    { lastInvoiceNumber: 456, salesSubtotal: 100000, serialMachine: SERIAL },
                ],
                (command) => (command.startsWith("202") ? NAK() : undefined)
            )
        );

        const result = await driver.printInvoice(twoPaymentOrder());

        expect(result.success).toBe(false);
        expect(result.printed).toBe(false);
    });

    test("Sin respuesta de S1 al final queda por verificar y se resuelve después", async () => {
        const driver = await connectedDriver();
        driver.connection.setResponseHandler(
            s1Reads(
                [{ lastInvoiceNumber: 455, salesSubtotal: 100000, serialMachine: SERIAL }, null],
                (command) => (command.startsWith("202") ? NAK() : undefined)
            )
        );

        const result = await driver.printInvoice(twoPaymentOrder());

        expect(result.success).toBe(false);
        expect(result.printed).toBe(null);
        expect(result.reason).toBe("no_response");
        expect(result.original_error).toInclude("202");
        expect(result.verification).toEqual({
            docType: "invoice",
            before: { number: 455, salesSubtotal: "100000", dailyClosureCounter: 0, serial: SERIAL },
            paymentSent: true,
            closeAcked: false,
        });

        driver.connection.setResponseHandler(
            s1Reads([{ lastInvoiceNumber: 456, salesSubtotal: 1592758, serialMachine: SERIAL }])
        );
        const verified = await driver.verifyDocument(result.verification);

        expect(verified.success).toBe(true);
        expect(verified.printed).toBe(true);
        expect(verified.invoiceNumber).toBe("456");
    });

    test("La verificación no atribuye un documento si el contador avanzó más de uno", async () => {
        const driver = await connectedDriver();
        driver.connection.setResponseHandler(
            s1Reads([{ lastInvoiceNumber: 457, salesSubtotal: 2000000, serialMachine: SERIAL }])
        );
        const verification = {
            docType: "invoice",
            before: { number: 455, salesSubtotal: "100000", dailyClosureCounter: 0, serial: SERIAL },
            paymentSent: true,
            closeAcked: false,
        };

        const verified = await driver.verifyDocument(verification);

        expect(verified.success).toBe(false);
        expect(verified.printed).toBe(null);
        expect(verified.reason).toBe("unattributable");
    });

    test("La verificación con otra máquina no concluye nada", async () => {
        const driver = await connectedDriver();
        driver.connection.setResponseHandler(
            s1Reads([{ lastInvoiceNumber: 456, salesSubtotal: 1592758, serialMachine: "Z7C0000001" }])
        );
        const verification = {
            docType: "invoice",
            before: { number: 455, salesSubtotal: "100000", dailyClosureCounter: 0, serial: SERIAL },
            paymentSent: true,
            closeAcked: true,
        };

        const verified = await driver.verifyDocument(verification);

        expect(verified.printed).toBe(null);
        expect(verified.reason).toBe("other_printer");
    });

    test("S1 sin el contador del documento va a revisión manual, sin esperar a la máquina", async () => {
        const driver = await connectedDriver();
        const verification = {
            docType: "invoice",
            before: { number: 455, salesSubtotal: "100000", dailyClosureCounter: 0, serial: SERIAL },
            paymentSent: true,
            closeAcked: true,
        };
        driver._readS1Data = async () => ({
            success: true,
            data: { registeredMachineNumber: SERIAL, salesSubtotal: "1592758", dailyClosureCounter: 0 },
        });

        const verified = await driver.verifyDocument(verification);

        expect(verified.printed).toBe(null);
        expect(verified.reason).toBe("unattributable");
    });

    test("El serial de otra máquina se mira antes que el contador", async () => {
        const driver = await connectedDriver();
        const verification = {
            docType: "invoice",
            before: { number: 455, salesSubtotal: "100000", dailyClosureCounter: 0, serial: SERIAL },
            paymentSent: true,
            closeAcked: true,
        };
        driver._readS1Data = async () => ({
            success: true,
            data: { registeredMachineNumber: "Z7C0000001", dailyClosureCounter: 0 },
        });

        const verified = await driver.verifyDocument(verification);

        expect(verified.printed).toBe(null);
        expect(verified.reason).toBe("other_printer");
    });

    test("Con el 199 aceptado, un número o un subtotal sin cambio no se toman como no impresa", async () => {
        const driver = await connectedDriver();
        const verification = {
            docType: "invoice",
            before: { number: 455, salesSubtotal: "100000", dailyClosureCounter: 0, serial: SERIAL },
            paymentSent: true,
            closeAcked: true,
        };

        driver.connection.setResponseHandler(
            s1Reads([{ lastInvoiceNumber: 455, salesSubtotal: 100000, serialMachine: SERIAL }])
        );
        const sameNumber = await driver.verifyDocument(verification);
        expect(sameNumber.printed).toBe(null);
        expect(sameNumber.reason).toBe("unattributable");

        driver.connection.setResponseHandler(
            s1Reads([{ lastInvoiceNumber: 456, salesSubtotal: 100000, serialMachine: SERIAL }])
        );
        const sameSubtotal = await driver.verifyDocument(verification);
        expect(sameSubtotal.printed).toBe(null);
        expect(sameSubtotal.reason).toBe("unattributable");
    });

    test("Sin pagos enviados la verificación da no impresa aunque otro documento suba el contador", async () => {
        const driver = await connectedDriver();
        driver.connection.setResponseHandler(
            s1Reads([{ lastInvoiceNumber: 456, salesSubtotal: 1592758, serialMachine: SERIAL }])
        );

        const verified = await driver.verifyDocument({
            docType: "invoice",
            before: { number: 455, salesSubtotal: "100000", dailyClosureCounter: 0, serial: SERIAL },
            paymentSent: false,
            closeAcked: false,
        });

        expect(verified.success).toBe(false);
        expect(verified.printed).toBe(false);
    });

    test("Una verificación después de un cierre Z toma el Z de la foto", async () => {
        const driver = await connectedDriver();
        driver.connection.setResponseHandler(
            s1Reads([{ lastInvoiceNumber: 456, salesSubtotal: 0, dailyClosureCounter: 138, serialMachine: SERIAL }])
        );

        const verified = await driver.verifyDocument({
            docType: "invoice",
            before: { number: 455, salesSubtotal: "100000", dailyClosureCounter: 137, serial: SERIAL },
            paymentSent: true,
            closeAcked: true,
        });

        expect(verified.printed).toBe(true);
        expect(verified.invoiceNumber).toBe("456");
        expect(verified.reportZ).toBe(138);
    });

    test("Una nota de crédito que falla antes de pagar sale anulada", async () => {
        const driver = await connectedDriver();
        driver.connection.setResponseHandler(
            s1Reads(
                [
                    { lastNCNumber: 1234, serialMachine: SERIAL },
                    { lastNCNumber: 1235, serialMachine: SERIAL },
                ],
                (command) => (command.startsWith("d1") ? NAK() : undefined)
            )
        );

        const result = await driver.printCreditNote({
            ...lostAckOrder(),
            invoice_affected: { number: "863", serial_machine: SERIAL, date: "20/06/2026" },
        });

        expect(result.success).toBe(false);
        expect(result.printed).toBe(false);
    });

    test("Sin la máquina en reposo al empezar no hay foto y el resultado es el de siempre", async () => {
        const driver = await connectedDriver();
        driver.connection.setStatus({ fiscalTransactionInProgress: true });
        driver.connection.setResponseHandler((command) => (command.includes("|ECA96|") ? NAK() : undefined));

        const result = await driver.printInvoice(lostAckOrder());

        expect(result.success).toBe(false);
        expect("printed" in result).toBe(false);
        expect(sentCommands(driver)[0]).not.toBe("S1");
    });

    test("Una nota de crédito con un pago enviado y el número siguiente va a revisión manual", async () => {
        const driver = await connectedDriver();
        driver.connection.setResponseHandler(
            s1Reads(
                [
                    { lastNCNumber: 1234, serialMachine: SERIAL },
                    { lastNCNumber: 1235, serialMachine: SERIAL },
                ],
                (command) => (command.startsWith("202") ? NAK() : undefined)
            )
        );

        const result = await driver.printCreditNote({
            ...twoPaymentOrder(),
            invoice_affected: { number: "863", serial_machine: SERIAL, date: "20/06/2026" },
        });

        // Para NC no está medido que el subtotal la distinga: sin el cierre
        // confirmado no se concluye que se emitió ni que no.
        expect(result.success).toBe(false);
        expect(result.printed).toBe(null);
        expect(result.reason).toBe("unattributable");
        expect(result.verification.docType).toBe("credit_note");
        expect(result.verification.paymentSent).toBe(true);
    });

    test("Una nota de crédito con un pago enviado y el mismo número no se emitió", async () => {
        const driver = await connectedDriver();
        driver.connection.setResponseHandler(
            s1Reads(
                [
                    { lastNCNumber: 1234, serialMachine: SERIAL },
                    { lastNCNumber: 1234, serialMachine: SERIAL },
                ],
                (command) => (command.startsWith("202") ? NAK() : undefined)
            )
        );

        const result = await driver.printCreditNote({
            ...twoPaymentOrder(),
            invoice_affected: { number: "863", serial_machine: SERIAL, date: "20/06/2026" },
        });

        expect(result.success).toBe(false);
        expect(result.printed).toBe(false);
    });

    test("Una nota de crédito que sigue abierta después del 7 queda por verificar sin mirar S1", async () => {
        const driver = await connectedDriver();
        // El 7, el 9 y el 199 no la terminan: la máquina sigue en transacción.
        driver.connection.setStatus({ fiscalTransactionInProgress: true });
        driver.abortTransaction = async () => false;
        driver.connection.setResponseHandler(s1Reads([{ lastNCNumber: 1234, serialMachine: SERIAL }]));
        const verification = {
            docType: "credit_note",
            before: { number: 1234, salesSubtotal: null, dailyClosureCounter: 0, serial: SERIAL },
            paymentSent: true,
            closeAcked: false,
        };

        const open = await driver.verifyDocument(verification);

        // Con el mismo número en S1 antes concluía "no impresa" y dejaba reimprimir.
        expect(open.printed).toBe(null);
        expect(open.reason).toBe("document_open");
        expect(sentCommands(driver)).not.toInclude("S1");

        // Cuando la máquina termina el documento, se verifica con S1.
        driver.connection.setStatus({ fiscalTransactionInProgress: false });
        driver.connection.setResponseHandler(s1Reads([{ lastNCNumber: 1235, serialMachine: SERIAL }]));
        const closed = await driver.verifyDocument(verification);
        expect(closed.printed).toBe(null);
        expect(closed.reason).toBe("unattributable");
    });

    test("Una factura que sigue abierta después del 7 se mide con S1 como siempre", async () => {
        const driver = await connectedDriver();
        driver.connection.setStatus({ fiscalTransactionInProgress: true });
        driver.abortTransaction = async () => false;
        driver.connection.setResponseHandler(
            s1Reads([{ lastInvoiceNumber: 456, salesSubtotal: 1592758, serialMachine: SERIAL }])
        );

        const verified = await driver.verifyDocument({
            docType: "invoice",
            before: { number: 455, salesSubtotal: "100000", dailyClosureCounter: 0, serial: SERIAL },
            paymentSent: true,
            closeAcked: false,
        });

        // Medido en la HKA80: desde el primer pago S1 ya cuenta la factura abierta.
        expect(verified.printed).toBe(true);
        expect(verified.invoiceNumber).toBe("456");
    });

    test("Una NC o ND que sigue abierta después del ACK del 7 queda por verificar sin mirar S1", async () => {
        // La máquina acepta el "7" (ACK por defecto del mock) pero sigue en
        // transacción: con pagos el "7" no anula el documento (manual TFHKA).
        const cases = [
            { docType: "credit_note", s1: { lastNCNumber: 1234, serialMachine: SERIAL }, number: 1234 },
            {
                docType: "debit_note",
                s1: { long: true, lastDebitNoteNumber: 20, serialMachine: SERIAL },
                number: 20,
            },
        ];
        for (const { docType, s1, number } of cases) {
            const driver = await connectedDriver();
            driver.connection.setStatus({ fiscalTransactionInProgress: true });
            driver.connection.setResponseHandler(s1Reads([s1]));

            const open = await driver.verifyDocument({
                docType,
                before: { number, salesSubtotal: null, dailyClosureCounter: 0, serial: SERIAL },
                paymentSent: true,
                closeAcked: false,
            });

            // Con el mismo número en S1 concluía "no impresa" y dejaba reimprimir.
            expect(open.printed).toBe(null);
            expect(open.reason).toBe("document_open");
            expect(sentCommands(driver)).toInclude("7");
            expect(sentCommands(driver)).not.toInclude("S1");
        }
    });

    test("Una NC que el 7 deja en reposo se mide con S1 como antes", async () => {
        const verification = {
            docType: "credit_note",
            before: { number: 1234, salesSubtotal: null, dailyClosureCounter: 0, serial: SERIAL },
            paymentSent: true,
            closeAcked: false,
        };
        const closingWith7 = (driver) => (command) => {
            if (command === "7") {
                driver.connection.setStatus({ fiscalTransactionInProgress: false });
            }
            return undefined;
        };

        let driver = await connectedDriver();
        driver.connection.setStatus({ fiscalTransactionInProgress: true });
        driver.connection.setResponseHandler(
            s1Reads([{ lastNCNumber: 1234, serialMachine: SERIAL }], closingWith7(driver))
        );
        const notPrinted = await driver.verifyDocument(verification);
        expect(notPrinted.printed).toBe(false);
        expect(sentCommands(driver)).toInclude("S1");

        driver = await connectedDriver();
        driver.connection.setStatus({ fiscalTransactionInProgress: true });
        driver.connection.setResponseHandler(
            s1Reads([{ lastNCNumber: 1235, serialMachine: SERIAL }], closingWith7(driver))
        );
        const unknown = await driver.verifyDocument(verification);
        expect(unknown.printed).toBe(null);
        expect(unknown.reason).toBe("unattributable");
    });

    test("Una NC que no responde después del 7 queda sin respuesta, sin mirar S1", async () => {
        const driver = await connectedDriver();
        driver.connection.setStatus({ fiscalTransactionInProgress: true });
        driver.connection.setResponseHandler(s1Reads([{ lastNCNumber: 1234, serialMachine: SERIAL }]));
        const getStatus = driver.getStatus.bind(driver);
        let muted = false;
        driver.getStatus = async () => (muted ? null : getStatus());
        const abort = driver.abortTransaction.bind(driver);
        driver.abortTransaction = async () => {
            const closed = await abort();
            muted = true;
            return closed;
        };

        const result = await driver.verifyDocument({
            docType: "credit_note",
            before: { number: 1234, salesSubtotal: null, dailyClosureCounter: 0, serial: SERIAL },
            paymentSent: true,
            closeAcked: false,
        });

        expect(result.printed).toBe(null);
        expect(result.reason).toBe("no_response");
        expect(sentCommands(driver)).not.toInclude("S1");
    });

    test("Una factura que sigue abierta después del ACK del 7 se mide con S1 como siempre", async () => {
        const driver = await connectedDriver();
        driver.connection.setStatus({ fiscalTransactionInProgress: true });
        driver.connection.setResponseHandler(
            s1Reads([{ lastInvoiceNumber: 456, salesSubtotal: 1592758, serialMachine: SERIAL }])
        );

        const verified = await driver.verifyDocument({
            docType: "invoice",
            before: { number: 455, salesSubtotal: "100000", dailyClosureCounter: 0, serial: SERIAL },
            paymentSent: true,
            closeAcked: false,
        });

        // Las facturas no cambian: S1 ya cuenta la factura abierta desde el pago.
        expect(sentCommands(driver)).toInclude("7");
        expect(verified.printed).toBe(true);
        expect(verified.invoiceNumber).toBe("456");
    });

    test("Una nota de débito toma la foto con el S1 de 16 campos", async () => {
        const driver = await connectedDriver();
        driver.connection.setResponseHandler(
            s1Reads([
                { long: true, lastDebitNoteNumber: 20, serialMachine: SERIAL },
                { long: true, lastDebitNoteNumber: 21, serialMachine: SERIAL },
            ])
        );

        const result = await driver.printDebitNote({
            ...lostAckOrder(),
            invoice_affected: { number: "863", serial_machine: SERIAL, date: "20/06/2026" },
        });

        expect(result.success).toBe(true);
        expect(result.invoiceNumber).toBe("21");
        expect(sentCommands(driver)[0]).toBe("S1");
    });

    test("Una nota de débito con un pago enviado y el número siguiente va a revisión manual", async () => {
        const driver = await connectedDriver();
        driver.connection.setResponseHandler(
            s1Reads(
                [
                    { long: true, lastDebitNoteNumber: 20, serialMachine: SERIAL },
                    { long: true, lastDebitNoteNumber: 21, serialMachine: SERIAL },
                ],
                (command) => (command.startsWith("202") ? NAK() : undefined)
            )
        );

        const result = await driver.printDebitNote({
            ...twoPaymentOrder(),
            invoice_affected: { number: "863", serial_machine: SERIAL, date: "20/06/2026" },
        });

        expect(result.success).toBe(false);
        expect(result.printed).toBe(null);
        expect(result.reason).toBe("unattributable");
        expect(result.verification.docType).toBe("debit_note");
    });

    test("Un pago registrado que se reporta como fallido se recupera con el S1 de 16 campos", async () => {
        const driver = await connectedDriver();
        driver.connection.setResponseHandler(
            s1Reads(
                [
                    { long: true, lastInvoiceNumber: 455, salesSubtotal: 100000, serialMachine: SERIAL },
                    { long: true, lastInvoiceNumber: 456, salesSubtotal: 1592758, serialMachine: SERIAL },
                ],
                (command) => (command.startsWith("202") ? NAK() : undefined)
            )
        );

        const result = await driver.printInvoice(twoPaymentOrder());

        expect(result.success).toBe(true);
        expect(result.printed).toBe(true);
        expect(result.invoiceNumber).toBe("456");
    });

    test("Sin respuesta de S1 al empezar no hay foto y el resultado es el de siempre", async () => {
        const driver = await connectedDriver();
        driver.connection.setResponseHandler(
            s1Reads([null], (command) => (command.startsWith("202") ? NAK() : undefined))
        );

        const result = await driver.printInvoice(twoPaymentOrder());

        expect(result.success).toBe(false);
        expect("printed" in result).toBe(false);
    });

    test("Una verificación con datos dañados va a revisión manual sin consultar la máquina", async () => {
        const driver = await connectedDriver();
        const before = { number: 455, salesSubtotal: "100000", dailyClosureCounter: 0, serial: SERIAL };
        const damaged = [
            null,
            {},
            { docType: "invoice", paymentSent: true },
            { docType: "invoice", before },
            { docType: "invoice", before, paymentSent: "true" },
            { docType: "invoice", before, paymentSent: true },
            { docType: "receipt", before, paymentSent: true, closeAcked: false },
        ];

        for (const verification of damaged) {
            const verified = await driver.verifyDocument(verification);
            expect(verified.success).toBe(false);
            expect(verified.printed).toBe(null);
            expect(verified.reason).toBe("unattributable");
        }
        expect(sentCommands(driver)).toEqual([]);
    });

    test("S1 de 16 campos (HKA80) se lee con todos sus contadores", () => {
        const parsed = new TfhkaDriver()._parseS1Data(
            buildS1LongPayload({
                lastInvoiceNumber: 455,
                lastDebitNoteNumber: 20,
                lastNCNumber: 1234,
                dailyClosureCounter: 137,
                serialMachine: SERIAL,
                salesSubtotal: "1592758",
            })
        );

        expect(parsed.lastInvoiceNumber).toBe(455);
        expect(parsed.lastDebtNoteNumber).toBe(20);
        expect(parsed.lastNCNumber).toBe(1234);
        expect(parsed.dailyClosureCounter).toBe(137);
        expect(parsed.registeredMachineNumber).toBe(SERIAL);
        expect(parsed.salesSubtotal).toBe("1592758");
    });

    test("S1 lee el subtotal de ventas sin perder precisión", () => {
        const driver = new TfhkaDriver();
        const parsed = driver._parseS1Data(
            buildS1Payload({ lastInvoiceNumber: 10, salesSubtotal: "99999999999999999" })
        );

        expect(parsed.salesSubtotal).toBe("99999999999999999");
        expect(() => JSON.stringify(parsed)).not.toThrow();
    });
});

describe("TFHKA - SerialConnection", () => {
    test("read() returns an ACK delivered together with a late byte", async () => {
        const connection = new SerialConnection();
        connection.isConnected = true;
        connection.port = {
            readable: new ReadableStream({
                start(controller) {
                    controller.enqueue(new Uint8Array([FiscalProtocol.ACK, FiscalProtocol.ACK]));
                },
            }),
        };

        const response = await connection.read(200);

        expect(FiscalProtocol.isACK(response)).toBe(true);
    });
});
