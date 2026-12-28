/** @odoo-module */

import { _t } from "@web/core/l10n/translation";
import { SerialConnection } from "../core/SerialConnection";
import { FiscalProtocol } from "../core/FiscalProtocol";

/**
 * TfhkaDriver - Driver de alto nivel para impresoras fiscales The Factory HKA
 * 
 * Implementa los comandos específicos del protocolo TFHKA basados en:
 * Manual de Protocolos y Comandos v8.4.2 - Venezuela
 * 
 * TIPOS DE COMANDOS:
 * 
 * 1. Comandos de IMPRESIÓN (esperan ACK, imprimen asincrónicamente):
 *    - D: Imprimir Programación (tasas, flags, cajeros, firmware)
 *    - I0X: Reporte X (consulta sin cerrar día)
 *    - I0Z: Reporte Z (cierre fiscal del día)
 *    - 0: Abrir gaveta
 *    - I01, I02, I03: Facturas y notas
 * 
 * 2. Comandos de DATOS (esperan trama con datos):
 *    - S1: Identificación de impresora
 *    - S2: Totales del documento actual
 *    - S3: Tasas de impuesto y flags
 *    - S4: Medios de pago
 *    - S5-S8P: Otros datos de status
 *    - U0X, U0Z: Extracción de reportes (datos, no impresión)
 * 
 * 3. Comandos de CONFIGURACIÓN (esperan ACK):
 *    - PJnnvv: Escribir flag (nn=número flag 00-99, vv=valor 00-99)
 *    - Otros comandos de setup
 * 
 * 4. Comando de STATUS (formato especial):
 *    - ENQ (0x05): Consulta estado (responde con 5 bytes: STX|STS1|STS2|ETX|LRC)
 */

export class TfhkaDriver {
    
    // Máximo de caracteres por línea que imprime la TFHKA
    static MAX_LINE_LEN = 40;

    // Longitud máxima del campo "Descripción Producto" en el comando de
    // registro de ítem (Tabla 27, Manual de Protocolos y Comandos V8.5.0 -
    // Venezuela). Es un límite propio del campo, independiente de
    // precio/cantidad/código: la impresora hace word-wrap automático en
    // varias líneas físicas de MAX_LINE_LEN al imprimir. Valor para SRP-812
    // (único modelo mapeado en getMachineModel/MODEL_MAP); otros modelos
    // TFHKA van de 116 a 140 según la misma tabla.
    static MAX_PRODUCT_DESC_LEN = 127;

    // Serials of the models that close a foreign currency payment with a
    // direct payment ("1XX") when the order asks for it. Z6C: Dascom Tally
    // 1140, left with the document open by a "199" that the partial payments
    // did not cover to the cent (ticket 15610). Every other model keeps the
    // all-"2XX" sequence.
    static DIRECT_CLOSE_SERIAL_PREFIXES = ["Z6C"];

    // Campo de S1 con el número del último documento de cada tipo.
    static DOCUMENT_NUMBER_FIELDS = {
        invoice: "lastInvoiceNumber",
        credit_note: "lastNCNumber",
        debit_note: "lastDebtNoteNumber",
    };

    static DOCUMENT_PRINTED_MESSAGES = {
        invoice: "Factura impresa correctamente",
        credit_note: "Nota de crédito impresa correctamente",
        debit_note: "Nota de débito impresa correctamente",
    };

    constructor() {
        this.connection = new SerialConnection();
        this.isConnected = false;
        this.lastStatus = null;
        this.retryAttempts = 3;
        this.retryDelay = 500; // ms
        // Promesa de conexión en curso (mutex): serializa a los múltiples
        // llamadores de connect() (montaje, listener USB, click, reclaim).
        this._connecting = null;
        // Pagos y cierre del documento en curso (ver `_printWithOutcome`).
        this._documentTrack = null;
        // Serial of the printer of the document in progress, "" if unknown.
        this._printerSerial = "";
    }

    _isWaitingState(sts1) {
        return [0x40, 0x60, 0x64].includes(sts1);
    }

    _isTransactionState(sts1) {
        return [0x41, 0x61, 0x65, 0x62, 0x42].includes(sts1);
    }

    _formatSts(sts1) {
        return typeof sts1 === "number" ? `0x${sts1.toString(16)}` : "N/A";
    }

    /**
     * Divide un texto en líneas de máximo maxLen caracteres,
     * respetando límites de palabra cuando sea posible.
     * @param {string} text - texto a dividir
     * @param {number} maxLen - caracteres máximos por línea
     * @returns {string[]} - array de líneas
     */
    _wordWrap(text, maxLen) {
        if (!text) return [""];
        if (text.length <= maxLen) return [text];
        const lines = [];
        const words = text.split(" ");
        let current = "";
        for (const word of words) {
            const candidate = current ? current + " " + word : word;
            if (candidate.length > maxLen) {
                if (current) lines.push(current);
                // Si la palabra sola excede maxLen, partir por caracteres
                if (word.length > maxLen) {
                    for (let i = 0; i < word.length; i += maxLen) {
                        lines.push(word.substring(i, i + maxLen));
                    }
                } else {
                    current = word;
                }
            } else {
                current = candidate;
            }
        }
        if (current) lines.push(current);
        return lines;
    }

    /**
     * Conecta con la impresora fiscal
     * @returns {Promise<boolean>}
     */
    async connect(opts = {}) {
        // Mutex: varias rutas (montaje, listener USB "connect", click del botón,
        // reclaim del hand-off) pueden llamar connect() casi a la vez. Sin
        // serializar, dos autoConnect() se interleavean en
        // SerialConnection._openPort (uno abre, el otro cierra+reabre) y
        // corrompen el estado. Reusar la promesa en curso evita la carrera.
        if (this._connecting) {
            return this._connecting;
        }
        this._connecting = this._doConnect(opts).finally(() => {
            this._connecting = null;
        });
        return this._connecting;
    }

    async _doConnect({ requestPermission = false } = {}) {
        try {
            // 1) Reconexión silenciosa a un puerto ya autorizado (por VID/PID).
            let connected = await this.connection.autoConnect();
            if (connected) {
                if (await this._verifyAndPersist()) {
                    return true;
                }
                // El puerto abrió pero no responde como máquina fiscal (p.ej.
                // autoConnect adoptó otro serial, como la balanza). Soltarlo
                // para no retener el COM ni ensuciar nada, y seguir al prompt.
                // Nota: connection.disconnect() (nivel bajo), NO this.disconnect(),
                // que esperaría a este mismo _connecting y haría deadlock.
                await this.connection.disconnect();
                this.isConnected = false;
                connected = false;
            }

            // 2) Prompt de selección de puerto (requiere gesto del usuario).
            if (!connected && requestPermission) {
                connected = await this.connection.requestPort();
                if (connected) {
                    if (await this._verifyAndPersist()) {
                        return true;
                    }
                    // connection.disconnect() (nivel bajo): ver nota arriba.
                    await this.connection.disconnect();
                    this.isConnected = false;
                }
            }

            this.isConnected = false;
            return false;
        } catch (error) {
            console.error("TfhkaDriver:: Error al conectar", error);
            this.isConnected = false;
            return false;
        }
    }

    /**
     * Verifica que el puerto abierto responda como máquina fiscal (getStatus)
     * y SOLO entonces marca conectado y persiste la identidad USB (VID/PID).
     * Persistir únicamente tras verificar evita guardar la balanza (u otro
     * serial que autoConnect pudo adoptar) como identidad de la MF.
     * @private
     * @returns {Promise<boolean>}
     */
    async _verifyAndPersist() {
        const status = await this.getStatus();
        if (status !== null) {
            this.isConnected = true;
            this.connection._saveDeviceInfo();
            return true;
        }
        this.isConnected = false;
        return false;
    }

    /**
     * Desconecta la impresora fiscal
     * @returns {Promise<void>}
     */
    async disconnect() {
        // Si hay una conexión en curso, esperarla para no cerrar el puerto
        // mientras otra ruta lo está abriendo (corrompería los streams/locks).
        if (this._connecting) {
            try {
                await this._connecting;
            } catch (e) {
                // da igual el resultado del connect; igual vamos a cerrar
            }
        }
        await this.connection.disconnect();
        this.isConnected = false;
    }

    /**
     * Verifica si hay un puerto pareado (autorizado en una sesión anterior)
     * SIN abrirlo/reservarlo. Útil para chequeos de arranque que no deben
     * competir por el puerto con otro consumidor (ver `isPaired` en
     * `SerialConnection`).
     * @returns {Promise<boolean>}
     */
    async isPaired() {
        return await this.connection.isPaired();
    }

    /**
     * Envía un comando y espera respuesta (con reintentos en caso de NAK)
     * @param {string} command - Comando ASCII
     * @param {number} timeout - Timeout en ms
     * @param {boolean} checkStatus - Verificar status antes de enviar (default: true)
     * @param {boolean} skipFlush - Saltar flushBuffer (para comandos dentro de una transacción)
     * @param {Object} [options]
     * @param {boolean} [options.resendOnNoResponse=true] - When false, a
     *   missing answer returns `{ noResponse: true }` instead of resending:
     *   the printer may have executed the command and only its ACK was lost.
     * @returns {Promise<Object>} - { success: boolean, data: string, error: string, noResponse?: boolean }
     */
    async sendCommand(command, timeout = null, checkStatus = true, skipFlush = false, { resendOnNoResponse = true } = {}) {
        if (!this.isConnected) {
            return { success: false, data: "", error: "Impresora no conectada" };
        }

        const skipStatusCheck = ['9', '199', 'w'].includes(command);
        if (checkStatus && command !== 'ENQ' && !skipStatusCheck) {
            const status = await this.getStatus();
            if (!status) {
                return { success: false, data: "", error: "No se pudo leer el estado de la impresora" };
            }

            if (status.errors && status.errors.length > 0) {
                const errorMsg = status.errors.join(', ');
                console.error("TfhkaDriver:: Impresora tiene errores:", errorMsg);
                return { success: false, data: "", error: `Error de impresora: ${errorMsg}` };
            }

            const sts1 = status.raw?.sts1;
            const isWaiting = this._isWaitingState(sts1);
            const isInTransaction = this._isTransactionState(sts1);

            if (isInTransaction) {
                console.warn("TfhkaDriver:: Impresora tiene transacción abierta (STS1:", this._formatSts(sts1), "). Intentando abortar...");
                const aborted = await this.abortTransaction();
                if (!aborted) {
                    return {
                        success: false,
                        data: "",
                        error: `Impresora ocupada (STS1=${this._formatSts(sts1)}). Transacción previa no pudo ser cancelada. Reinicia la impresora.`
                    };
                }
            } else if (!isWaiting && sts1 !== undefined) {
                console.warn("TfhkaDriver:: Estado inesperado STS1:", this._formatSts(sts1), "- continuando de todas formas");
            }
        }

        if (timeout === null) {
            if (command.startsWith('PJ')) {
                timeout = 60000;
            } else if (command.startsWith('I0X') || command.startsWith('I0Z')) {
                timeout = 30000;
            } else if (command === '101' || command === '199' || command === '3') {
                timeout = 15000;
            } else {
                timeout = 5000;
            }
        }

        const isHeavyCommand = command === '101' || command === '199' || command === '3' || command.startsWith('2');
        const cmdDelay = isHeavyCommand ? 500 : 100;

        for (let attempt = 0; attempt < this.retryAttempts; attempt++) {
            try {
                if (attempt === 0 && !skipFlush) {
                    await this.connection.flushBuffer();
                }

                const frame = FiscalProtocol.buildFrame(command);

                const sent = await this.connection.write(frame);
                if (!sent) {
                    throw new Error("Error al escribir en puerto serial");
                }

                await new Promise(resolve => setTimeout(resolve, cmdDelay));

                const response = await this.connection.read(timeout);
                if (!response) {
                    if (!resendOnNoResponse) {
                        return {
                            success: false,
                            data: "",
                            error: "No se recibió respuesta de la impresora",
                            noResponse: true,
                        };
                    }
                    throw new Error("No se recibió respuesta de la impresora");
                }

                if (FiscalProtocol.isACK(response)) {
                    if (command === "199") {
                        console.log("TfhkaDriver::sendCommand - 199 ACK (cierre aceptado)");
                    }
                    return { success: true, data: "ACK", error: "" };
                }

                if (FiscalProtocol.isNAK(response)) {
                    if (command === "199") {
                        console.error("TfhkaDriver::sendCommand - 199 NAK: la impresora rechazó el cierre. Los montos 2XX no coinciden con subtotal+IVA+IGTF calculado por la impresora.");
                    } else {
                        console.warn(`TfhkaDriver:: NAK recibido para [${command}], reintentando...`);
                    }
                    await new Promise(resolve => setTimeout(resolve, this.retryDelay));
                    continue;
                }

                const parsed = FiscalProtocol.parseResponse(response);
                if (parsed.valid) {
                    return { success: true, data: parsed.data, error: "" };
                } else {
                    return { success: false, data: "", error: parsed.error };
                }

            } catch (error) {
                console.error(`TfhkaDriver:: Error en intento ${attempt + 1}:`, error);
                if (attempt < this.retryAttempts - 1) {
                    await new Promise(resolve => setTimeout(resolve, this.retryDelay));
                }
            }
        }

        return { success: false, data: "", error: "Máximo de reintentos alcanzado" };
    }

    /**
     * Aborta una transacción fiscal que quedó abierta
     * Se usa para recuperar la impresora cuando un intento anterior falló a mitad
     *
     * The open document is cancelled with "7" first and "9" as fallback:
     * TFHKA printers with serial prefix Z7C answer NAK to "9" with or without
     * payments and only cancel with "7" (verified on hardware, ticket
     * #15814), so trying "9" alone left the document open and the next sale
     * blocked until the printer was restarted.
     *
     * @returns {Promise<boolean>} - true si se abortó exitosamente
     */
    async abortTransaction() {
        try {
            const statusBefore = await this.getStatus();
            const stsBefore = statusBefore?.raw?.sts1;
            if (this._isWaitingState(stsBefore)) {
                return true;
            }

            await this.connection.flushBuffer();

            for (const cancelCommand of ["7", "9"]) {
                await this.connection.write(FiscalProtocol.buildFrame(cancelCommand));
                const cancelResponse = await this.connection.read(3000);

                if (cancelResponse && FiscalProtocol.isACK(cancelResponse)) {
                    await new Promise(resolve => setTimeout(resolve, 500));
                    return true;
                }

                const statusAfterCancel = await this.getStatus();
                if (this._isWaitingState(statusAfterCancel?.raw?.sts1)) {
                    return true;
                }
            }

            // Si "7" y "9" no funcionaron, intentar con "199" (Fin de Documento)
            console.warn("TfhkaDriver:: Comando 9 no respondió, intentando 199...");
            const frame199 = FiscalProtocol.buildFrame("199");
            await this.connection.write(frame199);
            const response199 = await this.connection.read(3000);

            if (response199 && FiscalProtocol.isACK(response199)) {
                await new Promise(resolve => setTimeout(resolve, 500));
                return true;
            }

            // Verificar si la impresora ya está en reposo después de los intentos
            await new Promise(resolve => setTimeout(resolve, 1000));
            const statusCheck = await this.getStatus();
            if (statusCheck) {
                const sts1 = statusCheck.raw?.sts1;
                const isNowWaiting = this._isWaitingState(sts1);
                if (isNowWaiting) {
                    return true;
                }
                console.error("TfhkaDriver:: Abort falló. STS1 actual:", this._formatSts(sts1));
            }

            console.error("TfhkaDriver:: No se pudo abortar la transacción");
            return false;

        } catch (error) {
            console.error("TfhkaDriver:: Error al abortar transacción:", error);
            return false;
        }
    }

    /**
     * Envía una secuencia de líneas/comandos crudos al protocolo TFHKA, en el
     * mismo orden y sin transformarlas — equivalente Web Serial de la acción
     * "logger_multi" del driver IoT legacy (ver `SerialFiscalDriver.py`,
     * método `logger_multi`: por cada línea del array llama `SendCmd(line)`
     * tal cual, sin validar el resultado individualmente).
     *
     * Uso: módulos que imprimen vouchers de pago o reportes de cierre con
     * líneas de formato libre (ej. "800REPORTE DE VENTAS", "810") que no
     * son una factura/NC/ND fiscal completa (para eso usar printInvoice/
     * printCreditNote/printDebitNote).
     *
     * A diferencia del driver legacy, aquí SÍ se valida cada comando: si
     * una línea falla se aborta la transacción y se retorna error (evita
     * dejar la impresora en un estado intermedio silenciosamente, cosa que
     * el driver IoT legacy no detectaba).
     *
     * @param {Array<string>} lines - Líneas de comando en el orden a enviar
     * @returns {Promise<Object>} - { success: boolean, error: string }
     */
    async printRawLines(lines) {
        if (!this.isConnected) {
            return { success: false, error: "Impresora no conectada" };
        }

        if (!Array.isArray(lines) || lines.length === 0) {
            return { success: false, error: "No hay líneas para imprimir" };
        }

        const statusBefore = await this.getStatus();
        if (!statusBefore) {
            return { success: false, error: "No se puede leer el estado de la impresora" };
        }

        const sts1Before = statusBefore.raw?.sts1;
        if (!this._isWaitingState(sts1Before)) {
            console.warn(
                "TfhkaDriver:: printRawLines - impresora no está en reposo (STS1=" +
                    this._formatSts(sts1Before) +
                    "), intentando abortar..."
            );
            const aborted = await this.abortTransaction();
            if (!aborted) {
                return {
                    success: false,
                    error: `La impresora tiene una transacción previa abierta (STS1=${this._formatSts(sts1Before)}). Reiníciala.`,
                };
            }
        }

        for (let i = 0; i < lines.length; i++) {
            const line = String(lines[i]);
            const result = await this.sendCommand(line, null, false, i > 0);
            if (!result.success) {
                console.error("TfhkaDriver:: printRawLines - comando falló:", line, result.error);
                await this.abortTransaction();
                return { success: false, error: `Error en línea [${line}]: ${result.error}` };
            }
        }

        return { success: true, error: "" };
    }

    /**
     * Consulta el estado de la impresora (comando ENQ)
     * @returns {Promise<Object|null>} - Estado parseado o null si falla
     */
    async getStatus() {
        try {
            // Limpiar buffer antes de enviar ENQ
            await this.connection.flushBuffer();
            
            const enqFrame = new Uint8Array([FiscalProtocol.ENQ]);
            await this.connection.write(enqFrame);
            
            // Esperar 50ms como hace el SDK Python
            await new Promise(resolve => setTimeout(resolve, 50));
            
            // Leer exactamente 5 bytes (formato ENQ: STX|STS1|STS2|ETX|LRC)
            const response = await this.connection.read(500); // Timeout corto para ENQ
            if (!response) {
                console.error("TfhkaDriver:: No se recibió respuesta al ENQ");
                return null;
            }

            // Parsear respuesta ENQ (formato especial, no es un frame normal)
            const status = FiscalProtocol.parseStatusENQ(response);
            this.lastStatus = status;
            return status;
        } catch (error) {
            console.error("TfhkaDriver:: Error al leer estado", error);
            return null;
        }
    }

    /**
     * Imprime Reporte X (consulta sin cerrar día)
     * @returns {Promise<Object>}
     */
    async printReportX() {
        return await this.sendCommand("I0X");
    }

    /**
     * Imprime Reporte Z (cierre diario)
     * @returns {Promise<Object>}
     */
    async printReportZ() {
        return await this.sendCommand("I0Z");
    }

    /**
     * Abre la gaveta de dinero
     * @returns {Promise<Object>}
     */
    async openDrawer() {
        return await this.sendCommand("0");
    }

    /**
     * Consulta país y modelo de la máquina fiscal (comando SV).
     *
     * Respuesta típica: "SVZ1FVE" → modelCode="Z1F" (SRP-812), country="VE".
     *
     * @returns {Promise<Object>} - { success, data: { modelCode, model, country, raw }, error }
     */
    async getMachineModel() {
        if (!this.isConnected) {
            return { success: false, data: null, error: "Impresora no conectada" };
        }

        const response = await this.sendCommand("SV", 5000, false);
        if (!response.success) {
            return { success: false, data: null, error: response.error || "No se pudo leer SV" };
        }

        const payload = String(response.data || "")
            .replace(/^\u0002/, "")
            .replace(/\u0003$/, "")
            .replace(/^SV/, "")
            .trim();

        if (!payload || payload.length < 3) {
            return {
                success: false,
                data: null,
                error: "Respuesta SV inválida de la impresora",
            };
        }

        const country = payload.slice(-2);
        const modelCode = payload.slice(0, -2);
        const MODEL_MAP = {
            Z1F: "SRP-812",
        };

        return {
            success: true,
            data: {
                modelCode,
                model: MODEL_MAP[modelCode] || modelCode,
                country,
                raw: payload,
            },
            error: "",
        };
    }

    /**
     * Reimprime un documento fiscal ya emitido (paridad con flujo IoT legacy).
     *
     * Comandos TFHKA:
     * - RF: reimpresión de facturas (out_invoice, incluye ND emitidas por diario débito)
     * - RC: reimpresión de notas de crédito (out_refund)
     *
     * Formato legacy: MODE + número.zfill(7) + número.zfill(7) (rango desde/hasta).
     *
     * @param {Object} params
     * @param {string} params.type - Tipo de documento Odoo ("out_invoice" | "out_refund")
     * @param {string|number} params.number - Número fiscal del documento (mf_invoice_number)
     * @returns {Promise<Object>} - { success: boolean, data: string, error: string }
     */
    async reprintDocument({ type, number }) {
        if (!this.isConnected) {
            return { success: false, data: "", error: "Impresora no conectada" };
        }

        const MODES = {
            out_invoice: "RF",
            out_refund: "RC",
        };
        const mode = MODES[type];
        if (!mode) {
            return { success: false, data: "", error: `Tipo de documento no soportado para reimpresión: ${type}` };
        }

        const cleaned = String(number || "").replace(/[^0-9]/g, "");
        if (!cleaned) {
            return { success: false, data: "", error: "Número fiscal inválido para reimpresión" };
        }

        const n = cleaned.padStart(7, "0");
        const command = `${mode}${n}${n}`;

        // La reimpresión puede tardar (imprime el documento completo)
        const result = await this.sendCommand(command, 30000);
        if (!result.success) {
            return { success: false, data: "", error: result.error || "Error al reimprimir documento" };
        }

        return { success: true, data: "Documento reimpreso correctamente", error: "" };
    }


    // ========== UTILIDADES PRIVADAS ==========


    _toCounter(value) {
        const cleaned = String(value || "").replace(/[^0-9]/g, "");
        if (!cleaned) {
            return null;
        }
        const parsed = parseInt(cleaned, 10);
        return Number.isNaN(parsed) ? null : parsed;
    }

    /**
     * Como `_toCounter`, pero como texto: el "Subtotal de Ventas" de S1 trae
     * 17 dígitos (céntimos), más de lo que un Number representa con exactitud.
     * Se compara con BigInt (`_compareDocumentSnapshot`); como texto se puede
     * serializar (JSON, localStorage, RPC).
     */
    _toDigitsCounter(value) {
        const cleaned = String(value || "").replace(/[^0-9]/g, "");
        return cleaned ? BigInt(cleaned).toString() : null;
    }

    _parseS1Data(rawData) {
        if (!rawData) {
            return null;
        }

        const payload = String(rawData)
            .replace(/^\u0002/, "")
            .replace(/\u0003$/, "")
            .replace(/^S1/, "");

        const fields = payload
            .split("\n")
            .map((value) => value.replace(/\r/g, "").trim())
            .filter((value) => value.length > 0);

        if (fields.length < 10) {
            return null;
        }

        const shortFormat = fields.length <= 15;
        const parsed = {
            cashierNumber: fields[0] || "",
            // Base acumulada de las facturas válidas del día (sin IVA). Las
            // anuladas y las notas de crédito no la mueven (medido en una
            // HKA80). Mismo campo en los dos formatos de S1 del manual.
            salesSubtotal: this._toDigitsCounter(fields[1]),
            lastInvoiceNumber: null,
            lastDebtNoteNumber: null,
            lastNCNumber: null,
            dailyClosureCounter: null,
            fiscalReportsCounter: null,
            rif: "",
            registeredMachineNumber: "",
            raw: fields,
        };

        if (shortFormat) {
            parsed.lastInvoiceNumber = this._toCounter(fields[2]);
            parsed.dailyClosureCounter = this._toCounter(fields[6]);
            parsed.fiscalReportsCounter = this._toCounter(fields[7]);
            parsed.rif = fields[8] || "";
            parsed.registeredMachineNumber = fields[9] || "";
            parsed.lastNCNumber = this._toCounter(fields[12]);
        } else {
            parsed.lastInvoiceNumber = this._toCounter(fields[2]);
            parsed.lastDebtNoteNumber = this._toCounter(fields[4]);
            parsed.lastNCNumber = this._toCounter(fields[6]);
            parsed.dailyClosureCounter = this._toCounter(fields[11]);
            parsed.rif = fields[12] || "";
            parsed.registeredMachineNumber = fields[13] || "";
        }

        return parsed;
    }

    /**
     * @param {Object} [options]
     * @param {boolean} [options.resend=true] - Reenviar S1 si no hay respuesta
     *   (comportamiento de siempre). La foto previa a un documento lo pide una
     *   sola vez para no demorar la venta si la máquina no responde.
     */
    async _readS1Data({ resend = true } = {}) {
        const response = await this.sendCommand("S1", 5000, false, false, {
            resendOnNoResponse: resend,
        });
        if (!response.success) {
            return { success: false, data: null, error: response.error || "No se pudo leer S1" };
        }

        const data = this._parseS1Data(response.data);
        if (!data) {
            return {
                success: false,
                data: null,
                error: "No se pudo parsear la respuesta S1 de la impresora",
            };
        }

        return { success: true, data, error: "" };
    }

    _decodeImplicit2Decimals(rawValue) {
        const cleaned = String(rawValue || "").replace(/[^0-9]/g, "");
        if (!cleaned) {
            return 0;
        }

        if (cleaned.length <= 2) {
            return Number(cleaned) / 100;
        }

        const integer = Number(cleaned.slice(0, -2));
        const decimal = Number(cleaned.slice(-2)) / 100;
        return integer + decimal;
    }

    _getTaxTypeLabel(type) {
        if (String(type) === "1") {
            return "Excluido";
        }
        if (String(type) === "2") {
            return "Incluido";
        }
        return "No definido";
    }

    _parseS3RateLine(rawLine, removePrefix = false) {
        const line = removePrefix
            ? String(rawLine || "").replace(/^S3/, "")
            : String(rawLine || "");
        const type = line.charAt(0) || "";
        const value = this._decodeImplicit2Decimals(line.slice(1));

        return {
            type,
            typeLabel: this._getTaxTypeLabel(type),
            value,
        };
    }

    _parseS3Data(rawData) {
        if (!rawData) {
            return null;
        }

        const payload = String(rawData)
            .replace(/^\u0002/, "")
            .replace(/\u0003$/, "");

        const lines = payload
            .split("\n")
            .map((value) => value.replace(/\r/g, "").trim())
            .filter((value) => value.length > 0);

        if (lines.length < 4) {
            return null;
        }

        const tax1 = this._parseS3RateLine(lines[0], true);
        const tax2 = this._parseS3RateLine(lines[1]);
        const tax3 = this._parseS3RateLine(lines[2]);

        const tax4Line = String(lines[3] || "");
        const igtfType = tax4Line.charAt(0) || "";
        const numericTail = tax4Line.slice(1).replace(/[^0-9]/g, "");
        const igtfRaw = numericTail.slice(0, 4);
        const flagsRaw = numericTail.slice(4);
        const systemFlags = [];

        for (let i = 0; i + 1 < flagsRaw.length; i += 2) {
            const flag = parseInt(flagsRaw.slice(i, i + 2), 10);
            if (!Number.isNaN(flag)) {
                systemFlags.push(flag);
            }
        }

        return {
            tax1,
            tax2,
            tax3,
            igtf: {
                type: igtfType,
                typeLabel: this._getTaxTypeLabel(igtfType),
                value: this._decodeImplicit2Decimals(igtfRaw),
            },
            systemFlags,
            raw: lines,
        };
    }

    async readS3Data() {
        const response = await this.sendCommand("S3", 5000, false);
        if (!response.success) {
            return { success: false, data: null, error: response.error || "No se pudo leer S3" };
        }

        const data = this._parseS3Data(response.data);
        if (!data) {
            return {
                success: false,
                data: null,
                error: "No se pudo parsear la respuesta S3 de la impresora",
            };
        }

        return { success: true, data, error: "" };
    }

    /**
     * Parsea la respuesta del comando S25 (manual IGTF TFHKA v1.1.0, Tabla 10).
     * S25 informa el desglose IGTF del documento fiscal EN CURSO (factura,
     * NC o ND abierta). Si no hay documento abierto, los valores vienen en 0.
     *
     * Campos (en orden, separados por 0x0A al igual que S1/S3):
     *   1. Subtotal de bases imponibles
     *   2. Subtotal de Impuesto
     *   3. Monto a Pagar Incluyendo IGTF
     *   4. Cantidad de Artículos
     *   5. Monto a Pagar (sin IGTF)
     *   6. Cantidad de pagos realizados
     *   7. Tipo de Documento (0=Ninguno, 1=Factura, 2=NC, 3=ND)
     *
     * El monto de IGTF se calcula como la diferencia entre "Monto a Pagar
     * Incluyendo IGTF" y "Monto a Pagar".
     * @param {string} rawData
     * @returns {Object|null}
     */
    _parseS25Data(rawData) {
        if (!rawData) {
            return null;
        }

        const payload = String(rawData)
            .replace(/^\u0002/, "")
            .replace(/\u0003$/, "")
            .replace(/^S2/, "");

        const fields = payload
            .split("\n")
            .map((value) => value.replace(/\r/g, "").trim())
            .filter((value) => value.length > 0);

        if (fields.length < 6) {
            return null;
        }

        const documentTypeLabels = {
            "0": "Ninguno",
            "1": "Factura",
            "2": "Nota de Crédito",
            "3": "Nota de Débito",
        };

        const subtotalBases = this._decodeImplicit2Decimals(fields[0]);
        const subtotalTax = this._decodeImplicit2Decimals(fields[1]);
        const totalWithIgtf = this._decodeImplicit2Decimals(fields[2]);
        const itemCount = parseInt(fields[3], 10) || 0;
        const totalWithoutIgtf = this._decodeImplicit2Decimals(fields[4]);
        const paymentCount = parseInt(fields[5], 10) || 0;
        const documentTypeCode = fields[6] !== undefined ? String(fields[6]).trim() : "";
        const igtfAmount = Number((totalWithIgtf - totalWithoutIgtf).toFixed(2));

        return {
            subtotalBases,
            subtotalTax,
            totalWithIgtf,
            totalWithoutIgtf,
            igtfAmount,
            itemCount,
            paymentCount,
            documentType: documentTypeCode,
            documentTypeLabel: documentTypeLabels[documentTypeCode] || "Desconocido",
            raw: fields,
        };
    }

    /**
     * Lee el status S25 (desglose IGTF del documento fiscal en curso).
     * Solo tiene datos significativos si hay una transacción fiscal abierta
     * (factura/NC/ND iniciada). Fuera de una transacción retorna ceros.
     * @returns {Promise<Object>} - { success, data, error }
     */
    async readS25Data() {
        const response = await this.sendCommand("S25", 5000, false);
        if (!response.success) {
            return { success: false, data: null, error: response.error || "No se pudo leer S25" };
        }

        const data = this._parseS25Data(response.data);
        if (!data) {
            return {
                success: false,
                data: null,
                error: "No se pudo parsear la respuesta S25 de la impresora",
            };
        }

        return { success: true, data, error: "" };
    }

    /**
     * Parses the S2 answer (totals of the document in progress). Only the
     * fields the driver relies on are returned: the base subtotal (first
     * field, two implicit decimals), the amount still due (fifth field,
     * "Monto a Pagar", what is left after the partial payments) and the
     * number of payments (sixth field). The article count (fourth field) is
     * not used because TFHKA printers with serial prefix Z7C always report
     * it as zero.
     *
     * @param {string} rawData - Frame data, starting with "S2"
     * @returns {{base: number, amountDue: number, paymentCount: number}|null}
     */
    _parseS2Data(rawData) {
        const payload = String(rawData || "");
        if (!payload.startsWith("S2")) {
            return null;
        }

        const fields = payload
            .slice(2)
            .split("\n")
            .map((value) => value.replace(/\r/g, "").trim())
            .filter((value) => value.length > 0);
        if (fields.length < 6) {
            return null;
        }

        return {
            base: this._decodeImplicit2Decimals(fields[0]),
            amountDue: this._decodeImplicit2Decimals(fields[4]),
            paymentCount: parseInt(fields[5], 10) || 0,
        };
    }

    /**
     * Reads S2 for the document in progress. The query is idempotent, so it
     * is repeated when the answer is not an S2 frame (e.g. a late ACK of the
     * unanswered command arriving right before it).
     *
     * @returns {Promise<{base: number, amountDue: number, paymentCount: number}|null>}
     */
    async _readS2Data() {
        for (let attempt = 0; attempt < this.retryAttempts; attempt++) {
            const response = await this.sendCommand("S2", 5000, false);
            const parsed = response.success ? this._parseS2Data(response.data) : null;
            if (parsed) {
                return parsed;
            }
        }
        return null;
    }

    _parseS4Data(rawData) {
        if (!rawData) {
            return null;
        }

        const payload = String(rawData)
            .replace(/^\u0002/, "")
            .replace(/\u0003$/, "")
            .replace(/^S4/, "");

        const lines = payload
            .split("\n")
            .map((value) => value.replace(/\r/g, "").trim())
            .filter((value) => value.length > 0);

        const methods = [];
        for (const line of lines) {
            const match = line.match(/^(\d{2})(.*)$/);
            if (match) {
                methods.push({
                    code: match[1],
                    name: match[2].trim(),
                    raw: line,
                });
            } else {
                methods.push({
                    code: "",
                    name: line,
                    raw: line,
                });
            }
        }

        return {
            methods,
            raw: lines,
        };
    }

    async readS4Data() {
        const response = await this.sendCommand("S4", 5000, false);
        if (!response.success) {
            return { success: false, data: null, error: response.error || "No se pudo leer S4" };
        }

        const data = this._parseS4Data(response.data);
        if (!data) {
            return {
                success: false,
                data: null,
                error: "No se pudo parsear la respuesta S4 de la impresora",
            };
        }

        return { success: true, data, error: "" };
    }

    _buildFiscalResponse(message, documentNumber, s1Data) {
        const invoiceNumber = documentNumber ? String(documentNumber) : "";
        const serial = s1Data?.registeredMachineNumber || "";
        const reportCounter = s1Data?.dailyClosureCounter;
        const reportZ = Number.isInteger(reportCounter) ? reportCounter + 1 : "";

        return {
            success: true,
            data: message,
            error: "",
            invoiceNumber,
            invoice_number: invoiceNumber,
            serial,
            serial_machine: serial,
            reportZ,
            mf_reportz: reportZ,
        };
    }

    // ============================================================================
    // MÉTODOS DE FACTURACIÓN (INVOICE, CREDIT NOTE, DEBIT NOTE)
    // ============================================================================

    /**
     * Formatea un número con ceros a la izquierda
     * @param {number} num - Número a formatear
     * @param {number} intPart - Dígitos de la parte entera
     * @param {number} decPart - Dígitos de la parte decimal
     * @returns {string} - Número formateado (ej: "0000010050" para 100.50)
     */
    /**
     * Descuento por monto sobre el ítem recién agregado a `commands`: `q-`
     * enviado antes del subtotal (`3`) rebaja el último ítem (manual HKA
     * V8.5.0, págs. 27 y 34-35; válido también en nota de crédito, pág. 37).
     * Lo usa el PdV para las líneas de mínimo fiscal: N × 0,01 con descuento
     * (N − 1) × 0,01 → la línea suma 0,01 mostrando la cantidad real.
     *
     * @param {Array} commands - Buffer de comandos fiscales
     * @param {Object} line - Línea del documento (`discount_amount` opcional)
     * @param {Object} config - Formato numérico según flag 21
     */
    _appendItemDiscount(commands, line, config) {
        const amount = Number(line?.discount_amount || 0);
        if (amount > 0) {
            commands.push(`q-${this._formatAmount(amount, config.disc_int, config.disc_decimal)}`);
        }
    }

    _formatAmount(num, intPart, decPart) {
        const fixed = Number(num).toFixed(decPart);
        const [integer, decimal] = fixed.split('.');
        
        return integer.padStart(intPart, '0') + (decimal || '').padStart(decPart, '0');
    }

    /**
     * Mapea código de impuesto de Odoo a código TFHKA
     * @param {string} fiscalCode - Código fiscal (0=Exento, 1=General, 2=Reducido, 3=Adicional)
     * @returns {string} - Carácter TFHKA (" ", "!", '"', "#")
     */
    _getTaxCharacter(fiscalCode) {
        const normalizedCode = String(fiscalCode ?? "1").replace(/^t/i, "");
        const TAX_MAP = {
            "0": " ",   // Exento (0x20)
            "1": "!",   // Tasa 1 General (0x21)
            "2": '"',   // Tasa 2 Reducida (0x22)
            "3": "#"    // Tasa 3 Adicional (0x23)
        };
        
        return TAX_MAP[normalizedCode] || "!";
    }

    _appendHeaderInfo(commands, orderData, startIndex = 0) {
        let infoIndex = startIndex;

        if (orderData.partner?.address) {
            const addr = String(orderData.partner.address || "");
            const firstLine = addr.substring(0, 30);
            if (firstLine) {
                commands.push(`i${String(infoIndex).padStart(2, '0')}Direccion:${firstLine}`);
                infoIndex++;
            }

            const secondLine = addr.substring(30, 70);
            if (secondLine) {
                commands.push(`i${String(infoIndex).padStart(2, '0')}${secondLine}`);
                infoIndex++;
            }
        }

        if (orderData.partner?.phone) {
            commands.push(`i${String(infoIndex).padStart(2, '0')}Telefono:${orderData.partner.phone}`);
            infoIndex++;
        }

        for (const line of orderData.header_lines || []) {
            commands.push(`i${String(infoIndex).padStart(2, '0')}${String(line).substring(0, 127)}`);
            infoIndex++;
        }

        return infoIndex;
    }

    _appendFooterInfo(commands, orderData) {
        const counter = { value: 0 };
        this._appendDiscountInfoLine(commands, orderData, counter);

        for (const line of orderData.footer_lines || []) {
            commands.push(`i${String(counter.value).padStart(2, '0')}${String(line).substring(0, 127)}`);
            counter.value++;
        }

        for (const line of orderData.additional_lines || []) {
            commands.push(`i${String(counter.value).padStart(2, '0')}${String(line).substring(0, 127)}`);
            counter.value++;
        }
    }

    /**
     * Emite UNA línea informativa sobre el descuento global aplicado.
     *
     * Solo se invoca para facturas (no para NC ni ND). El cálculo de la
     * tasa y del monto ya viene resuelto en el PosStore (`global_discount_rate`,
     * `global_discount_amount`, `global_clamped`). Aquí se formatea y se
     * infiere un índice `iXX` libre dentro del cupo de 10 líneas informativas.
     * Avanza `counter.value` para que el resto del pie de factura continúe con
     * índices consecutivos.
     *
     * @param {Array} commands - Buffer de comandos fiscales
     * @param {Object} orderData - Datos de la orden
     * @param {Object} counter - { value: number } mutable; índice actual
     * @returns {boolean} true si al menos una línea fue emitida
     */

    /**
     * Formatea un monto para mostrar en líneas informativas del ticket
     * (NO usar para comandos de protocolo tipo 2XX, esos usan _formatAmount
     * con dígitos crudos). Formato venezolano: punto para miles, coma para
     * decimales. Ej: 39290.94 -> "39.290,94"
     * @param {number} value
     * @returns {string}
     */
    _formatDisplayAmount(value) {
        const [intPart, decPart] = Number(value).toFixed(2).split(".");
        const intWithThousands = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
        return `${intWithThousands},${decPart}`;
    }

    _appendDiscountInfoLine(commands, orderData, counter) {
        const rate = Number(orderData?.global_discount_rate || 0);
        const amount = Number(orderData?.global_discount_amount || 0);
        const clamped = Boolean(orderData?.global_clamped);

        if (!(rate > 0) || amount <= 0) {
            return false;
        }

        const MAX_INFO_LINES = 10;
        const startIndex = counter.value;
        if (startIndex >= MAX_INFO_LINES) {
            console.warn(
                `TfhkaDriver:: No hay slot libre para línea informativa de descuento global (slots usados: ${startIndex}/10)`
            );
            return false;
        }

        const amountStr = this._formatDisplayAmount(amount);
        const text = `DESC. GLOBAL = ${amountStr}`;
        commands.push(`i${String(startIndex).padStart(2, '0')}${text.substring(0, 127)}`);
        counter.value++;

        if (clamped && counter.value < MAX_INFO_LINES) {
            commands.push(
                `i${String(counter.value).padStart(2, '0')}DESC. GLOBAL EXCEDIO SUBTOTAL`
            );
            counter.value++;
        }

        return true;
    }

    /**
     * Determina si un código de método de pago corresponde a un medio en
     * DIVISAS según el manual IGTF de TFHKA (v1.1.0, sección 7):
     *   - 01 a 19: PAGO EN MONEDA NACIONAL (no aplica IGTF)
     *   - 20 a 24: PAGO EN DIVISAS (aplica IGTF si Flag 50 = 01)
     * @param {string|number} methodCode
     * @returns {boolean}
     */
    _isDivisaPaymentMethod(methodCode) {
        const code = parseInt(String(methodCode).replace(/[^0-9]/g, ""), 10);
        return Number.isInteger(code) && code >= 20 && code <= 24;
    }

    /**
     * Determina si el conjunto de pagos de la orden contiene al menos un
     * medio de pago en divisas (códigos 20-24). Si es así, el cierre fiscal
     * DEBE usar el comando "199" (obligatorio con Flag 50=01) en vez del
     * cierre directo "1XX", según el manual IGTF de TFHKA.
     * @param {Array} payments - orderData.payment_lines
     * @returns {boolean}
     */
    _hasDivisaPayment(payments) {
        return (payments || []).some((payment) =>
            this._isDivisaPaymentMethod(payment.payment_method_code)
        );
    }

    /**
     * Payments of a document with foreign currency, in the order they are
     * sent, and which one closes it as a direct payment ("1XX", the printer
     * collects whatever is left, IGTF included). Only for the models of
     * `DIRECT_CLOSE_SERIAL_PREFIXES` and when the order allows it
     * (`close_with_direct_payment`): national payments first and the last
     * foreign one closes, since it carries the IGTF of all of them. Otherwise
     * the payments go untouched and nothing closes but the "199".
     *
     * @param {Object} orderData
     * @returns {{payments: Array, closing: Object|null}}
     */
    _foreignPaymentSequence(orderData) {
        const payments = (orderData.payment_lines || []).filter(
            (payment) => Math.abs(Number(payment.amount || 0)) > 0
        );
        const closesDirectly =
            Boolean(orderData.close_with_direct_payment) &&
            TfhkaDriver.DIRECT_CLOSE_SERIAL_PREFIXES.some((prefix) =>
                this._printerSerial.startsWith(prefix)
            );
        const foreign = payments.filter((payment) =>
            this._isDivisaPaymentMethod(payment.payment_method_code)
        );
        if (!closesDirectly || !foreign.length) {
            return { payments, closing: null };
        }
        const national = payments.filter((payment) => !foreign.includes(payment));
        return { payments: [...national, ...foreign], closing: foreign[foreign.length - 1] };
    }

    /**
     * @param {string[]} commands - Commands of the document, appended in place
     * @param {Object} orderData
     * @param {Object} config
     * @param {number|null} [amountDue=null] - "Monto a Pagar" read from S2.
     *        Only `printInvoice` passes it, for a sale with change; credit
     *        and debit notes never do, whatever `orderData` carries.
     */
    _appendPaymentCommands(commands, orderData, config, amountDue = null) {
        const payments = orderData.payment_lines || [];

        console.log("TfhkaDriver::PaymentCommands - payment_lines recibidos:", JSON.stringify(payments));
        const totalPayments = payments.reduce((sum, p) => sum + Math.abs(Number(p.amount || 0)), 0);
        console.log("TfhkaDriver::PaymentCommands - suma total de pagos:", totalPayments);

        if (orderData.has_cashbox) {
            commands.push("w");
        }

        const hasDivisa = this._hasDivisaPayment(payments);
        console.log("TfhkaDriver::PaymentCommands - hasDivisa:", hasDivisa,
            "codigos:", (payments || []).map(p => p.payment_method_code));

        if (!payments.length) {
            commands.push("101");
            return;
        }

        // IGTF (manual TFHKA v1.1.0): si hay pago en divisas (20-24), el
        // cierre NO puede ser "1XX" — se deben enviar TODOS los métodos
        // como "2XX" (incluido el que normalmente cerraría) y dejar que el
        // comando "199" final (ya emitido al final de cada documento fiscal
        // en printInvoice/printCreditNote/printDebitNote) haga el cierre.
        //
        // IMPORTANTE (ver manual impuesto_igtf.md, seccion 7, punto 5): el
        // comando "199" SOLO es aceptado por la impresora si el documento
        // fue pagado en su totalidad (según el cálculo interno de LA
        // IMPRESORA, que incluye su propio cálculo de IGTF sobre el monto en
        // divisas). Si la suma de los montos 2XX enviados no coincide
        // exactamente con lo que la impresora espera (subtotal + IVA + IGTF
        // calculado por ELLA), rechaza el "199" con NAK y el documento no se
        // cierra (no se corta el papel).
        //
        // NO se agrupan los pagos por método aquí: el IGTF se calcula por
        // cada pago en divisa que la impresora recibe individualmente. Si
        // hay 2 pagos con el mismo método en divisa, deben enviarse como 2
        // comandos "2XX" separados (no sumados en uno solo), para que el
        // cálculo de IGTF de la impresora sea fiel a cómo se recibieron los
        // pagos realmente.
        if (hasDivisa) {
            const sequence = this._foreignPaymentSequence(orderData);
            for (const payment of sequence.payments) {
                const amount = Math.abs(Number(payment.amount || 0));
                const methodCode = String(payment.payment_method_code || "01").padStart(2, '0');
                if (payment === sequence.closing) {
                    commands.push(`1${methodCode}`);
                    continue;
                }
                const amountStr = this._formatAmount(
                    amount,
                    config.max_payment_amount_int,
                    config.max_payment_amount_decimal
                );
                const paymentCmd = `2${methodCode}${amountStr}`;
                console.log("TfhkaDriver::PaymentCommands - enviando pago:", {
                    metodo: methodCode,
                    monto: amount,
                    cmd: paymentCmd
                });
                commands.push(paymentCmd);
            }
            console.log("TfhkaDriver::PaymentCommands - total comandos 2XX:", (commands || []).filter(c => c.startsWith("2")).length);
            // Salvo `sequence.closing`, NO se envía "1XX": el "199" final
            // cierra el documento con IGTF.
            return;
        }

        // Sin divisas: se puede agrupar por método de pago con seguridad,
        // ya que no hay cálculo de IGTF involucrado.
        const groupedPayments = {};
        for (const payment of payments) {
            const methodCode = String(payment.payment_method_code || "01").padStart(2, '0');
            const amount = Math.abs(Number(payment.amount || 0));
            groupedPayments[methodCode] = (groupedPayments[methodCode] || 0) + amount;
        }

        const paymentEntries = Object.entries(groupedPayments)
            .filter(([, amount]) => amount > 0)
            .map(([methodCode, amount]) => ({ methodCode, amount }));

        if (!paymentEntries.length) {
            commands.push("101");
            return;
        }

        // Con vuelto, cada método va como pago parcial por lo entregado y el
        // "199" final cierra el documento: la máquina calcula e imprime el
        // cambio. Un "1XX" cobraría el total exacto y el vuelto no saldría
        // ni en la factura ni en el Z (ticket 17095).
        const changeSequence = this._changePaymentSequence(paymentEntries, amountDue);
        if (changeSequence) {
            for (const { methodCode, amount } of changeSequence) {
                const amountStr = this._formatAmount(
                    amount,
                    config.max_payment_amount_int,
                    config.max_payment_amount_decimal
                );
                commands.push(`2${methodCode}${amountStr}`);
            }
            return;
        }

        const closingPayment = paymentEntries.reduce((max, current) =>
            current.amount > max.amount ? current : max
        );
        const closingMethod = closingPayment.methodCode;

        for (const { methodCode, amount } of paymentEntries) {
            if (methodCode === closingMethod) {
                continue;
            }
            const amountStr = this._formatAmount(
                amount,
                config.max_payment_amount_int,
                config.max_payment_amount_decimal
            );
            commands.push(`2${methodCode}${amountStr}`);
        }

        commands.push(`1${closingMethod}`);
    }

    /**
     * Order of the partial payments ("2XX") of a national-currency invoice
     * whose payments exceed what the printer has to collect, so that the
     * printer prints the change. Smallest first: only the last payment may
     * reach the amount due. Returns null, and the caller keeps the direct
     * close ("1XX"), when the amount due is unknown, when the payments do not
     * exceed it (a rounding gap the "1XX" absorbs) or when a payment before
     * the last one already covers it.
     *
     * @param {Array<{methodCode: string, amount: number}>} entries - Payments grouped by method
     * @param {number|null|undefined} amountDue - "Monto a Pagar" read from S2
     * @returns {Array<{methodCode: string, amount: number}>|null}
     */
    _changePaymentSequence(entries, amountDue) {
        const due = Number(amountDue);
        if (!entries.length || !Number.isFinite(due) || due <= 0) {
            return null;
        }

        const cents = (value) => Math.round(value * 100);
        const sequence = [...entries].sort((a, b) => a.amount - b.amount);
        const paidCents = sequence.reduce((sum, entry) => sum + cents(entry.amount), 0);
        if (paidCents <= cents(due)) {
            return null;
        }

        const beforeLastCents = paidCents - cents(sequence[sequence.length - 1].amount);
        if (beforeLastCents >= cents(due)) {
            console.warn(
                "TfhkaDriver:: the payments before the last one already cover the amount due; closing with the largest payment as 1XX, as without change.",
                { amountDue: due, payments: sequence }
            );
            return null;
        }
        return sequence;
    }

    /**
     * Ajusta los montos de pago en divisa para incluir el IGTF calculado
     * por la impresora (leído vía S25). Suma el IGTF al primer pago cuyo
     * código de método esté en el rango 20-24.
     *
     * @param {Array} paymentLines - payment_lines originales
     * @param {Object} s25Data - datos del S25 (con igtfAmount)
     * @returns {Array} - payment_lines ajustados
     */
    _adjustPaymentsWithIGTF(paymentLines, s25Data) {
        const igtfAmount = Number(s25Data?.igtfAmount || 0);
        if (igtfAmount <= 0) {
            return paymentLines;
        }

        const adjusted = paymentLines.map(p => ({ ...p }));
        for (const line of adjusted) {
            if (this._isDivisaPaymentMethod(line.payment_method_code)) {
                const original = line.amount;
                line.amount = Number((line.amount + igtfAmount).toFixed(2));
                console.log("TfhkaDriver:: Ajustando pago divisa con IGTF:", {
                    codigo: line.payment_method_code,
                    monto_original: original,
                    igtf: igtfAmount,
                    monto_ajustado: line.amount,
                });
                break;
            }
        }
        return adjusted;
    }

    /**
     * Running state of the fiscal document in progress, built from the
     * commands the printer acknowledged: base subtotal, number of partial
     * payments, amount commands added since the last S2 reading, and whether
     * an unanswered command had to be recovered.
     *
     * @returns {Object}
     */
    _newDocumentLedger() {
        return { base: 0, payments: 0, unsyncedAmounts: 0, recovered: false };
    }

    /**
     * Base subtotal change produced by an item (invoice, credit or debit
     * note) or by an amount discount (`q-`), or null for any other command.
     *
     * @param {string} command
     * @param {Object} config - Number format for the active flag 21
     * @returns {number|null}
     */
    _commandBaseDelta(command, config) {
        const priceDigits = config.max_amount_int + config.max_amount_decimal;
        const qtyDigits = config.max_qty_int + config.max_qty_decimal;
        const item = new RegExp(
            `^(?:[ !"#]|[d\`]t?[0-3])(\\d{${priceDigits}})(\\d{${qtyDigits}})`
        ).exec(command);
        if (item) {
            const price = Number(item[1]) / 10 ** config.max_amount_decimal;
            const quantity = Number(item[2]) / 10 ** config.max_qty_decimal;
            return Math.round(price * quantity * 100) / 100;
        }

        const discount = /^q-(\d+)$/.exec(command);
        if (discount) {
            return -Number(discount[1]) / 10 ** config.disc_decimal;
        }
        return null;
    }

    _isPartialPaymentCommand(command) {
        return /^2\d{2}\d{10,}$/.test(command);
    }

    _addToLedger(ledger, baseDelta, isPayment) {
        if (isPayment) {
            ledger.payments += 1;
            return;
        }
        ledger.base = Math.round((ledger.base + baseDelta) * 100) / 100;
        ledger.unsyncedAmounts += 1;
    }

    /**
     * The printer rounds every line to cents, so the base built by the
     * driver may drift one cent per amount command not yet checked against
     * S2.
     */
    _ledgerTolerance(ledger) {
        return 0.01 * (ledger.unsyncedAmounts + 1) + 1e-9;
    }

    /**
     * Tells from S2 whether an unanswered command was registered, and
     * realigns `ledger` with the printer. Items and discounts are compared by
     * base subtotal, payments by count. Returns null when S2 cannot be read
     * or matches neither case.
     *
     * @param {Object} ledger
     * @param {number|null} baseDelta - See `_commandBaseDelta`
     * @param {boolean} isPayment
     * @returns {Promise<boolean|null>}
     */
    async _wasCommandRegistered(ledger, baseDelta, isPayment) {
        const totals = await this._readS2Data();
        if (!totals) {
            return null;
        }

        if (isPayment) {
            if (![ledger.payments, ledger.payments + 1].includes(totals.paymentCount)) {
                return null;
            }
            const registered = totals.paymentCount === ledger.payments + 1;
            ledger.payments = totals.paymentCount;
            return registered;
        }

        const tolerance = this._ledgerTolerance(ledger);
        const matchesRegistered = Math.abs(totals.base - (ledger.base + baseDelta)) <= tolerance;
        const matchesPending = Math.abs(totals.base - ledger.base) <= tolerance;
        if (matchesRegistered === matchesPending) {
            return null;
        }
        ledger.base = totals.base;
        ledger.unsyncedAmounts = 0;
        return matchesRegistered;
    }

    /**
     * Sends a command of the fiscal document in progress and keeps `ledger`
     * up to date.
     *
     * Items, amount discounts and partial payments are not idempotent: when
     * the printer registers one but its ACK is lost, resending it blindly
     * prints the line again and the document closes with a total Odoo does
     * not know (ticket #15814). For those commands a missing answer is
     * resolved by reading S2: the command is resent only if the printer did
     * not register it, and the call fails, so the caller cancels the
     * document, when S2 cannot tell. Any other command keeps the generic
     * retry of `sendCommand`.
     *
     * @param {string} command
     * @param {Object} ledger - See `_newDocumentLedger`
     * @param {Object} config - Number format for the active flag 21
     * @param {boolean} skipFlush - Forwarded to `sendCommand`
     * @returns {Promise<Object>} - Same shape as `sendCommand`
     */
    async _sendDocumentCommand(command, ledger, config, skipFlush = true) {
        const baseDelta = this._commandBaseDelta(command, config);
        const isPayment = this._isPartialPaymentCommand(command);
        // Para `_printWithOutcome`: desde el primer pago el documento queda
        // comprometido, y el ACK del "199" es el cierre. Cuenta todo comando
        // "2XX…" o "1XX" (pagos y cierre; ningún ítem, descuento, línea
        // informativa ni "3" empieza así), y se marca antes de enviarlo.
        const track = this._documentTrack;
        if (track && /^[12]\d\d/.test(command)) {
            track.paymentSent = true;
        }
        if (baseDelta === null && !isPayment) {
            const result = await this.sendCommand(command, null, false, skipFlush);
            if (track && command === "199" && result.success) {
                track.closeAcked = true;
            }
            return result;
        }

        for (let attempt = 0; attempt < this.retryAttempts; attempt++) {
            const result = await this.sendCommand(command, null, false, skipFlush || attempt > 0, {
                resendOnNoResponse: false,
            });
            if (!result.noResponse) {
                if (result.success) {
                    this._addToLedger(ledger, baseDelta, isPayment);
                }
                return result;
            }

            ledger.recovered = true;
            const registered = await this._wasCommandRegistered(ledger, baseDelta, isPayment);
            if (registered === null) {
                return {
                    success: false,
                    data: "",
                    error: _t(
                        "The fiscal printer did not confirm the command and it could not be verified whether it was registered."
                    ),
                };
            }
            if (registered) {
                console.warn(`TfhkaDriver:: [${command}] got no answer but the printer registered it, not resending`);
                return { success: true, data: "ACK", error: "" };
            }
            console.warn(`TfhkaDriver:: [${command}] got no answer and the printer did not register it, resending`);
        }

        return { success: false, data: "", error: "Máximo de reintentos alcanzado" };
    }

    /**
     * After a recovered command, checks before the payments that the base
     * subtotal of the printer matches the one built from the acknowledged
     * commands, so a desynchronized document is cancelled instead of
     * charged. Documents without recoveries skip the S2 reading, keeping the
     * normal sale as fast as before.
     *
     * @param {Object} ledger
     * @returns {Promise<Object>} - { success: boolean, error: string }
     */
    async _verifyRecoveredDocument(ledger) {
        if (!ledger.recovered) {
            return { success: true, error: "" };
        }

        const totals = await this._readS2Data();
        if (totals && Math.abs(totals.base - ledger.base) <= this._ledgerTolerance(ledger)) {
            return { success: true, error: "" };
        }
        return {
            success: false,
            error: _t(
                "The fiscal printer subtotal (%s) does not match the document sent (%s).",
                totals ? totals.base.toFixed(2) : "?",
                ledger.base.toFixed(2)
            ),
        };
    }

    // ============================================================================
    // RESULTADO VERIFICADO DEL DOCUMENTO FISCAL
    // ============================================================================

    /**
     * Imprime una factura fiscal. Ver `_printWithOutcome`.
     * @param {Object} orderData - Datos de la orden del POS
     * @param {Object} flag21Config - Configuración de formato numérico según flag 21
     * @returns {Promise<Object>}
     */
    async printInvoice(orderData, flag21Config = null) {
        return this._printWithOutcome(
            "invoice",
            () => this._printInvoiceDocument(orderData, flag21Config),
            (response) => ({
                ...response,
                global_discount_amount: Number(orderData?.global_discount_amount || 0),
                global_discount_rate: Number(orderData?.global_discount_rate || 0),
                global_clamped: Boolean(orderData?.global_clamped),
            })
        );
    }

    /**
     * Imprime una nota de crédito fiscal. Ver `_printWithOutcome`.
     * @param {Object} orderData - Datos de la orden
     * @returns {Promise<Object>}
     */
    async printCreditNote(orderData) {
        return this._printWithOutcome("credit_note", () => this._printCreditNoteDocument(orderData));
    }

    /**
     * Imprime una nota de débito fiscal. Ver `_printWithOutcome`.
     * @param {Object} orderData - Datos de la orden
     * @returns {Promise<Object>}
     */
    async printDebitNote(orderData) {
        return this._printWithOutcome("debit_note", () => this._printDebitNoteDocument(orderData));
    }

    /**
     * Imprime un documento y, si la impresión reporta un error, averigua con
     * la máquina qué quedó emitido. Medido en una HKA80 (tarea 85447):
     *
     * - Desde el primer pago el documento queda comprometido: S1 ya lo cuenta
     *   y ni el "7" ni un reinicio lo anulan, la máquina lo termina válido.
     * - Sin pagos, el "7" o un reinicio lo anulan: sale "FACTURA ANULADA" y
     *   también se consume el número.
     * - El "Subtotal de Ventas" de S1 solo sube con una factura válida.
     *
     * Antes de abrir el documento se toma una foto de S1. Si la impresión
     * falla sin haber enviado ningún pago, el documento no se emitió (o sale
     * anulado) y no se consulta nada más. Si ya se envió un pago, se compara
     * la foto con S1 al terminar (`_documentOutcome`). Un resultado exitoso
     * se devuelve tal cual. Si la máquina no está en reposo al empezar o S1
     * no responde, no hay foto y el resultado es el de siempre.
     *
     * Con la máquina muda, la consulta agrega hasta ~10 s (10 lecturas de
     * estado) a la falla antes de devolver `printed: null`.
     *
     * @param {string} docType - "invoice" | "credit_note" | "debit_note"
     * @param {Function} print - Secuencia de impresión del documento
     * @param {Function} [decorate] - Completa una respuesta exitosa recuperada
     * @returns {Promise<Object>} El resultado de `print`, o:
     *   - `{ success: true, printed: true, recovered: true, ... }`: el
     *     documento quedó válido aunque la impresión reportó un error;
     *   - `{ success: false, printed: false, ... }`: no se emitió o salió
     *     anulado, se puede volver a imprimir;
     *   - `{ success: false, printed: null, reason, verification, ... }`: no
     *     se pudo saber. NO se debe volver a imprimir: hay que llamar a
     *     `verifyDocument(verification)` antes de imprimir otro documento.
     *     `reason`: "no_response" (la máquina no respondió el estado o S1:
     *     se puede reintentar), "other_printer" (S1 es de otra máquina) o
     *     "unattributable" (se emitió algo más, los contadores no cuadran o
     *     S1 vino sin el contador del documento: solo se resuelve a mano) o
     *     "document_open" (una NC o ND sigue abierta después del "7": se
     *     reintenta como "no_response").
     */
    async _printWithOutcome(docType, print, decorate = (response) => response) {
        this._printerSerial = "";
        const snapshot = this.isConnected ? await this._readDocumentSnapshot(docType) : null;
        this._documentTrack = { paymentSent: false, closeAcked: false };
        try {
            const result = await print();
            if (result.success || !snapshot) {
                return result;
            }
            if (!this._documentTrack.paymentSent) {
                // Sin pagos el documento no pudo quedar comprometido: no se
                // abrió, o sale anulado (con el "7" de la secuencia, o al
                // empezar la próxima impresión o al reiniciar la máquina).
                return { ...result, printed: false };
            }
            const verification = { docType, before: snapshot, ...this._documentTrack };
            console.warn("TfhkaDriver:: la impresión reportó un error, verificando con la máquina:", result.error);
            const outcome = await this._documentOutcome(verification);
            return this._outcomeResponse(outcome, verification, result, decorate);
        } finally {
            this._documentTrack = null;
            this._printerSerial = "";
        }
    }

    /**
     * Resuelve un documento que quedó sin confirmar (`printed: null`).
     * Hay que llamarlo antes de imprimir cualquier otro documento en la
     * máquina: compara S1 con la foto tomada antes de esa impresión. Si el
     * documento sigue abierto, lo termina con "7".
     *
     * @param {Object} verification - El `verification` de esa respuesta
     * @returns {Promise<Object>} Igual que `_printWithOutcome`
     */
    async verifyDocument(verification) {
        if (
            !verification?.before ||
            typeof verification.paymentSent !== "boolean" ||
            typeof verification.closeAcked !== "boolean" ||
            !(verification.docType in TfhkaDriver.DOCUMENT_NUMBER_FIELDS)
        ) {
            // Datos dañados: sin `paymentSent` o `closeAcked` la comparación
            // podría concluir "no impreso", y eso habilita reimprimir. Va a
            // revisión manual.
            return this._outcomeResponse({ printed: null, reason: "unattributable" }, verification || {}, {
                success: false,
                data: "",
                error: "",
            });
        }
        if (!this.isConnected) {
            return {
                success: false,
                data: "",
                error: "Impresora no conectada",
                printed: null,
                reason: "no_response",
                verification,
            };
        }
        // Se llama antes de cada impresión mientras haya algo por verificar:
        // con la máquina muda no se espera tanto como justo después de una
        // falla (ahí puede estar reiniciando), para no demorar cada venta.
        const outcome = await this._documentOutcome(verification, { statusAttempts: 3 });
        return this._outcomeResponse(outcome, verification, { success: false, data: "", error: "" });
    }

    /**
     * Foto de los contadores de S1 antes de abrir un documento.
     * @returns {Promise<Object|null>} null si la máquina no está en reposo o
     *   S1 no responde (se lee una sola vez para no demorar la venta)
     */
    async _readDocumentSnapshot(docType) {
        const status = await this.getStatus();
        if (!status || !this._isWaitingState(status.raw?.sts1)) {
            return null;
        }
        const s1 = await this._readS1Data({ resend: false });
        if (!s1.success) {
            return null;
        }
        // Kept even without a snapshot: the short S1 has no debit note counter.
        this._printerSerial = s1.data.registeredMachineNumber || "";
        const number = s1.data[TfhkaDriver.DOCUMENT_NUMBER_FIELDS[docType]];
        if (!Number.isInteger(number)) {
            return null;
        }
        return {
            number,
            salesSubtotal: s1.data.salesSubtotal ?? null,
            dailyClosureCounter: s1.data.dailyClosureCounter,
            serial: s1.data.registeredMachineNumber || "",
        };
    }

    /**
     * Lee el estado, reintentando solo mientras la máquina no responde (por
     * ejemplo, mientras arranca). Cada consulta sin respuesta tarda ~1 s.
     * @param {number} [attempts=10] - Consultas como máximo
     * @returns {Promise<Object|null>}
     */
    async _readStatusWhenAvailable(attempts = 10) {
        for (let attempt = 0; attempt < attempts; attempt++) {
            const status = await this.getStatus();
            if (status) {
                return status;
            }
            await new Promise((resolve) => setTimeout(resolve, this.retryDelay));
        }
        return null;
    }

    /**
     * Averigua con la máquina qué quedó emitido después de un documento que
     * reportó un error. S1 se puede leer en cualquier estado y ya cuenta un
     * documento comprometido aunque siga abierto, así que no hace falta
     * esperar a que la máquina quede en reposo.
     * @returns {Promise<Object>} `{ printed: true|false|null, reason?, s1 }`
     */
    async _documentOutcome(verification, { statusAttempts = 10 } = {}) {
        let status = await this._readStatusWhenAvailable(statusAttempts);
        if (!status) {
            return { printed: null, reason: "no_response", s1: null };
        }
        // Después de un "7" la máquina sigue un momento en 0x61 mientras
        // imprime: se le da tiempo antes de tratarlo como documento abierto,
        // para no mandar otro "7" (o el "199" de respaldo) a mitad de eso.
        for (let attempt = 0; attempt < 4 && this._isTransactionState(status.raw?.sts1); attempt++) {
            await new Promise((resolve) => setTimeout(resolve, this.retryDelay));
            status = (await this.getStatus()) || status;
        }
        if (this._isTransactionState(status.raw?.sts1)) {
            // Quedó abierto: "7" lo anula si no hubo pagos y lo termina como
            // válido si los hubo. Lo que haya pasado se mide con S1.
            const closed = await this.abortTransaction();
            if (verification.docType !== "invoice") {
                // Que S1 ya cuente el documento abierto está medido solo para
                // facturas: con una NC o ND, "mismo número" no prueba que no
                // se emitió, así que S1 solo se mira con la máquina en reposo.
                // `abortTransaction` da true con el ACK del "7" (o del "9" o
                // el "199"), y con pagos el "7" no anula el documento: sigue
                // en la totalización (manual TFHKA, medios de pago). Se
                // reintenta antes de la siguiente impresión, que tampoco
                // podría salir con el documento abierto (el PdV lo trata
                // como `no_response`).
                const after = closed ? await this._statusAfterAbort() : status;
                if (!after) {
                    return { printed: null, reason: "no_response", s1: null };
                }
                if (!this._isWaitingState(after.raw?.sts1)) {
                    return { printed: null, reason: "document_open", s1: null };
                }
            }
        }
        const s1 = await this._readS1Data();
        if (!s1.success) {
            return { printed: null, reason: "no_response", s1: null };
        }
        return { ...this._compareDocumentSnapshot(verification, s1.data), s1: s1.data };
    }

    /**
     * Estado después del "7" de `_documentOutcome`, con el mismo margen que
     * antes del "7" para que la máquina termine de imprimir el cierre.
     * @returns {Promise<Object|null>} null si la máquina no respondió
     */
    async _statusAfterAbort() {
        let status = await this.getStatus();
        for (let attempt = 0; attempt < 4 && status && this._isTransactionState(status.raw?.sts1); attempt++) {
            await new Promise((resolve) => setTimeout(resolve, this.retryDelay));
            status = await this.getStatus();
        }
        return status;
    }

    /**
     * Compara la foto previa con S1 actual. Ante una contradicción (por
     * ejemplo, el "199" aceptado sin que avance el número) no concluye: un
     * "no impreso" equivocado lleva a reimprimir.
     * @returns {Object} `{ printed: true }` emitido y válido; `{ printed:
     *   false }` no se emitió o salió anulado; `{ printed: null, reason }` no
     *   se puede saber (ver `_printWithOutcome`)
     */
    _compareDocumentSnapshot({ docType, before, paymentSent, closeAcked }, s1) {
        if (!paymentSent) {
            // Sin ningún pago el documento no pudo quedar comprometido.
            return { printed: false };
        }
        if (before.serial && s1.registeredMachineNumber && before.serial !== s1.registeredMachineNumber) {
            // Otra máquina: sus contadores no dicen nada de este documento.
            return { printed: null, reason: "other_printer" };
        }
        const numberAfter = s1[TfhkaDriver.DOCUMENT_NUMBER_FIELDS[docType]];
        if (!Number.isInteger(numberAfter)) {
            // S1 respondió, pero sin el contador del documento: esperar a que
            // la máquina responda no lo arregla, así que va a revisión manual
            // y no frena las impresiones siguientes.
            return { printed: null, reason: "unattributable" };
        }
        if (numberAfter === before.number) {
            return closeAcked ? { printed: null, reason: "unattributable" } : { printed: false };
        }
        if (numberAfter !== before.number + 1) {
            // Se emitió algo más en la máquina: no se puede atribuir.
            return { printed: null, reason: "unattributable" };
        }
        const sameDay = before.dailyClosureCounter === s1.dailyClosureCounter;
        if (docType === "invoice" && sameDay && before.salesSubtotal != null && s1.salesSubtotal != null) {
            const subtotalBefore = BigInt(before.salesSubtotal);
            const subtotalAfter = BigInt(s1.salesSubtotal);
            if (subtotalAfter > subtotalBefore) {
                return { printed: true };
            }
            if (subtotalAfter === subtotalBefore && !closeAcked) {
                return { printed: false };
            }
            return { printed: null, reason: "unattributable" };
        }
        return closeAcked ? { printed: true } : { printed: null, reason: "unattributable" };
    }

    _outcomeResponse(outcome, verification, result, decorate = (response) => response) {
        if (outcome.printed === true) {
            const docType = verification.docType;
            const number = outcome.s1[TfhkaDriver.DOCUMENT_NUMBER_FIELDS[docType]];
            console.warn("TfhkaDriver:: la máquina emitió el documento", number, "aunque se reportó:", result.error);
            // El Z del documento es el que estaba en curso al abrirlo (la
            // foto): si se verifica después de un cierre Z, el de S1 ya es otro.
            const closures = verification.before?.dailyClosureCounter;
            const s1 = Number.isInteger(closures) ? { ...outcome.s1, dailyClosureCounter: closures } : outcome.s1;
            return decorate({
                ...this._buildFiscalResponse(TfhkaDriver.DOCUMENT_PRINTED_MESSAGES[docType], number, s1),
                printed: true,
                recovered: true,
                recovered_error: result.error,
            });
        }
        if (outcome.printed === false) {
            return { ...result, printed: false };
        }
        const reason = outcome.reason || "unattributable";
        console.error("TfhkaDriver:: no se pudo confirmar si se emitió el documento", reason, verification);
        // `_t` devuelve un texto diferido: se arma con parámetros, sin
        // convertirlo aquí (no siempre hay traducciones cargadas).
        const error = result.error
            ? _t(
                  "The fiscal printer did not confirm whether the document was printed. Do not print it again until it is verified. Detail: %(error)s",
                  { error: result.error }
              )
            : _t(
                  "The fiscal printer did not confirm whether the document was printed. Do not print it again until it is verified."
              );
        return {
            success: false,
            data: "",
            error,
            original_error: result.error,
            printed: null,
            reason,
            verification,
        };
    }

    /**
     * Imprime una factura fiscal (secuencia completa TFHKA)
     * @param {Object} orderData - Datos de la orden del POS
     * @param {Object} flag21Config - Configuración de formato numérico según flag 21
     * @returns {Promise<Object>} - { success: boolean, data: string, error: string }
     */
    async _printInvoiceDocument(orderData, flag21Config = null) {
        if (!this.isConnected) {
            return { success: false, data: "", error: "Impresora no conectada" };
        }

        // Paso 0: Verificar que la impresora esté libre antes de empezar
        const statusBefore = await this.getStatus();
        if (!statusBefore) {
            return { success: false, data: "", error: "No se puede leer el estado de la impresora" };
        }

        const sts1Before = statusBefore.raw?.sts1;
        const isWaiting = this._isWaitingState(sts1Before);
        if (!isWaiting) {
            console.warn("TfhkaDriver:: Impresora no está en reposo (STS1=" + this._formatSts(sts1Before) + "), intentando abortar...");
            const aborted = await this.abortTransaction();
            if (!aborted) {
                return {
                    success: false,
                    data: "",
                    error: `La impresora tiene una transacción previa abierta (STS1=${this._formatSts(sts1Before)}). Reiníciala y vuelve a intentarlo.`
                };
            }
        }

        try {
            // Formato de números según flag 21 (default: "00" = estándar)
            const FLAG21_CONFIGS = {
                "00": { max_amount_int: 8,  max_amount_decimal: 2, max_qty_int: 5,  max_qty_decimal: 3, max_payment_amount_int: 10, max_payment_amount_decimal: 2, disc_int: 7, disc_decimal: 2 },
                "01": { max_amount_int: 7,  max_amount_decimal: 3, max_qty_int: 5,  max_qty_decimal: 3, max_payment_amount_int: 10, max_payment_amount_decimal: 2, disc_int: 7, disc_decimal: 2 },
                "02": { max_amount_int: 6,  max_amount_decimal: 4, max_qty_int: 5,  max_qty_decimal: 3, max_payment_amount_int: 10, max_payment_amount_decimal: 2, disc_int: 7, disc_decimal: 2 },
                "30": { max_amount_int: 14, max_amount_decimal: 2, max_qty_int: 14, max_qty_decimal: 3, max_payment_amount_int: 15, max_payment_amount_decimal: 2, disc_int: 15, disc_decimal: 2 },
            };
            const flag21Key = String(orderData.flag_21 || "00");
            const config = flag21Config || FLAG21_CONFIGS[flag21Key] || FLAG21_CONFIGS["00"];

            // ================================================================
            // FASE 1: Construir y enviar comandos de apertura (RIF, nombre,
            // encabezado, items, subtotal)
            // ================================================================
            const phase1Commands = [];

            // 1. RIF del cliente
            const vat = orderData.partner?.vat || "V00000000";
            phase1Commands.push(`iR*${vat}`);

            // 2. Razón social del cliente (word-wrap: primera línea como iS*,
            // continuaciones como informativas iNN ANTES del header)
            const nameLines = this._wordWrap(
                orderData.partner?.name || "CLIENTE GENERICO",
                TfhkaDriver.MAX_LINE_LEN
            );
            phase1Commands.push(`iS*${nameLines[0]}`);
            let nameInfoCount = 0;
            const MAX_INFO_LINES = 10;
            for (let i = 1; i < nameLines.length && nameInfoCount < MAX_INFO_LINES; i++) {
                phase1Commands.push(`i${String(nameInfoCount++).padStart(2, '0')}${nameLines[i]}`);
            }

            // 3. Información adicional del encabezado (continúa después de las
            // líneas del nombre)
            this._appendHeaderInfo(phase1Commands, orderData, nameInfoCount);

            // 5. Items de la orden (truncado simple — el protocolo no permite
            // continuar items en líneas informativas iNN)
            for (const line of orderData.lines || []) {
                const linePrice = Number(line.price_unit || 0);
                if (linePrice <= 0) continue;

                const taxChar = this._getTaxCharacter(line.fiscal_code || "1");
                const price = this._formatAmount(linePrice, config.max_amount_int, config.max_amount_decimal);
                const qty   = this._formatAmount(line.quantity || 1, config.max_qty_int, config.max_qty_decimal);
                const code  = line.product_code ? `|${line.product_code}|` : "";
                let desc  = (line.product_name || "PRODUCTO")
                    .replace(/Ñ/g, 'N')
                    .replace(/ñ/g, 'n')
                    .trim();

                if (desc.length > TfhkaDriver.MAX_PRODUCT_DESC_LEN) {
                    desc = desc.substring(0, TfhkaDriver.MAX_PRODUCT_DESC_LEN);
                }

                phase1Commands.push(`${taxChar}${price}${qty}${code}${desc}`);
                this._appendItemDiscount(phase1Commands, line, config);
            }

            // 7. Subtotal
            phase1Commands.push("3");
            console.log("TfhkaDriver::printInvoice - FASE 1: items:", orderData.lines?.length, "comandos:", phase1Commands.length);

            // Enviar FASE 1 a la impresora
            const ledger = this._newDocumentLedger();
            for (let i = 0; i < phase1Commands.length; i++) {
                const result = await this._sendDocumentCommand(phase1Commands[i], ledger, config, i > 0);
                if (!result.success) {
                    console.error("TfhkaDriver:: FASE 1 - comando falló:", phase1Commands[i], result.error);
                    await this.abortTransaction();
                    return { success: false, data: "", error: `Error en comando FASE 1 [${phase1Commands[i]}]: ${result.error}` };
                }
            }

            const verification = await this._verifyRecoveredDocument(ledger);
            if (!verification.success) {
                console.error("TfhkaDriver:: printInvoice - document out of sync with the printer:", verification.error);
                await this.abortTransaction();
                return { success: false, data: "", error: verification.error };
            }

            // ================================================================
            // FASE 1.5: Leer S25 para obtener IGTF si hay pagos en divisa
            // ================================================================
            let paymentLines = orderData.payment_lines || [];
            const hasDivisa = this._hasDivisaPayment(paymentLines);
            console.log("TfhkaDriver::printInvoice - hasDivisa:", hasDivisa, "payment_lines originales:", JSON.stringify(paymentLines));

            if (hasDivisa) {
                const s25Result = await this.readS25Data();
                console.log("TfhkaDriver::printInvoice - S25 result:", s25Result);
                if (s25Result.success && s25Result.data) {
                    console.log("TfhkaDriver::printInvoice - S25 data:", JSON.stringify(s25Result.data));
                } else {
                    console.warn("TfhkaDriver::printInvoice - No se pudo leer S25, continuando sin ajuste IGTF:", s25Result.error);
                }
            }

            // Venta con vuelto en moneda nacional: el monto a pagar de S2
            // decide si los pagos van como 2XX para que la máquina imprima el
            // cambio (ver `_changePaymentSequence`). Sin vuelto no se lee S2.
            let amountDue = null;
            if (orderData.has_change && !hasDivisa) {
                const totals = await this._readS2Data();
                if (totals) {
                    amountDue = totals.amountDue;
                } else {
                    console.warn("TfhkaDriver::printInvoice - S2 could not be read; closing with 1XX without change.");
                }
            }

            // ================================================================
            // FASE 2: Construir y enviar pagos + footer + cierre
            // ================================================================
            const phase2Commands = [];
            this._appendPaymentCommands(
                phase2Commands,
                { ...orderData, payment_lines: paymentLines },
                config,
                amountDue
            );
            this._appendFooterInfo(phase2Commands, orderData);
            phase2Commands.push("199");

            let payment199Result = null;
            for (let i = 0; i < phase2Commands.length; i++) {
                const cmd = phase2Commands[i];
                const result = await this._sendDocumentCommand(cmd, ledger, config);

                if (cmd === "199") {
                    payment199Result = result;
                }

                const is1xx = cmd.length === 3 && cmd.startsWith("1");
                if (!result.success) {
                    if (is1xx) {
                        console.warn("TfhkaDriver:: Comando 1XX falló (no fatal):", cmd, result.error);
                        continue;
                    }
                    if (cmd === "199") {
                        console.error("TfhkaDriver:: Comando 199 falló (NAK) — la impresora rechazó el cierre. Montos 2XX no coinciden con su cálculo interno (subtotal+IVA+IGTF).");
                    }
                    console.error("TfhkaDriver:: Comando falló:", cmd, result.error);
                    await this.abortTransaction();
                    return {
                        success: false,
                        data: "",
                        error: `Error en comando [${cmd}]: ${result.error}`
                    };
                }
            }

            console.log("TfhkaDriver::printInvoice - resultado del 199:", payment199Result);

            const s1Result = await this._readS1Data();
            if (!s1Result.success) {
                return {
                    success: false,
                    data: "",
                    error: `Factura impresa, pero no se pudo leer S1: ${s1Result.error}`,
                };
            }

            const invoiceNumber = s1Result.data.lastInvoiceNumber;
            if (!invoiceNumber) {
                return {
                    success: false,
                    data: "",
                    error: "Factura impresa, pero S1 no devolvió número de factura",
                };
            }

            const fiscalResponse = this._buildFiscalResponse(
                "Factura impresa correctamente",
                invoiceNumber,
                s1Result.data
            );
            fiscalResponse.global_discount_amount = Number(orderData?.global_discount_amount || 0);
            fiscalResponse.global_discount_rate = Number(orderData?.global_discount_rate || 0);
            fiscalResponse.global_clamped = Boolean(orderData?.global_clamped);
            if (fiscalResponse.global_clamped) {
                console.warn(
                    "TfhkaDriver:: Descuento global clampeado a 100%. Monto POS:",
                    fiscalResponse.global_discount_amount,
                    "Tasa aplicada:",
                    fiscalResponse.global_discount_rate
                );
            }
            return fiscalResponse;

        } catch (error) {
            console.error("TfhkaDriver:: Error al imprimir factura", error);
            await this.abortTransaction();
            return { success: false, data: "", error: error.message };
        }
    }

    /**
     * Imprime una nota de crédito fiscal (devolución/NC)
     * 
     * Diferencias con factura:
     * - Items usan prefijo "d" + código_fiscal_numérico (no "!" / '"' / "#")
     * - Requiere datos de la factura afectada: número, fecha, serial MF
     * 
     * @param {Object} orderData - Datos de la orden
     * @returns {Promise<Object>}
     */
    async _printCreditNoteDocument(orderData) {
        if (!this.isConnected) {
            return { success: false, data: "", error: "Impresora no conectada" };
        }

        // Validar que tenga factura afectada
        const affected = orderData.invoice_affected;
        if (!affected?.number) {
            return { success: false, data: "", error: "Nota de crédito requiere número de factura afectada" };
        }
        if (!affected?.date) {
            return { success: false, data: "", error: "Nota de crédito requiere fecha de factura afectada" };
        }
        if (!affected?.serial_machine) {
            return { success: false, data: "", error: "Nota de crédito requiere serial de máquina fiscal de la factura afectada" };
        }

        // Verificar estado de la impresora
        const statusBefore = await this.getStatus();
        if (!statusBefore) {
            return { success: false, data: "", error: "No se puede leer el estado de la impresora" };
        }
        const sts1 = statusBefore.raw?.sts1;
        if (!this._isWaitingState(sts1)) {
            const aborted = await this.abortTransaction();
            if (!aborted) {
                return {
                    success: false,
                    data: "",
                    error: `La impresora tiene una transacción previa abierta (STS1=${this._formatSts(sts1)}). Reiníciala.`,
                };
            }
        }

        try {
            const FLAG21_CONFIGS = {
                "00": { max_amount_int: 8,  max_amount_decimal: 2, max_qty_int: 5,  max_qty_decimal: 3, max_payment_amount_int: 10, max_payment_amount_decimal: 2, disc_int: 7, disc_decimal: 2 },
                "01": { max_amount_int: 7,  max_amount_decimal: 3, max_qty_int: 5,  max_qty_decimal: 3, max_payment_amount_int: 10, max_payment_amount_decimal: 2, disc_int: 7, disc_decimal: 2 },
                "02": { max_amount_int: 6,  max_amount_decimal: 4, max_qty_int: 5,  max_qty_decimal: 3, max_payment_amount_int: 10, max_payment_amount_decimal: 2, disc_int: 7, disc_decimal: 2 },
                "30": { max_amount_int: 14, max_amount_decimal: 2, max_qty_int: 14, max_qty_decimal: 3, max_payment_amount_int: 15, max_payment_amount_decimal: 2, disc_int: 15, disc_decimal: 2 },
            };
            const config = FLAG21_CONFIGS[String(orderData.flag_21 || "00")] || FLAG21_CONFIGS["00"];

            // ================================================================
            // FASE 1: Construir y enviar comandos de apertura
            // ================================================================
            const phase1Commands = [];

            // 1. RIF del cliente
            const vat = orderData.partner?.vat || "V00000000";
            phase1Commands.push(`iR*${vat}`);

            // 2. Razón social del cliente
            const nameLines = this._wordWrap(
                orderData.partner?.name || "CLIENTE GENERICO",
                TfhkaDriver.MAX_LINE_LEN
            );
            phase1Commands.push(`iS*${nameLines[0]}`);
            let nameInfoCount = 0;
            const MAX_INFO_LINES = 10;
            for (let i = 1; i < nameLines.length && nameInfoCount < MAX_INFO_LINES; i++) {
                phase1Commands.push(`i${String(nameInfoCount++).padStart(2, '0')}${nameLines[i]}`);
            }

            // 3. Número de factura afectada
            const invoiceNumber = String(affected.number).padStart(8, '0');
            phase1Commands.push(`iF*${invoiceNumber}`);

            // 4. Serial de la máquina fiscal
            phase1Commands.push(`iI*${affected.serial_machine}`);

            // 5. Fecha de factura afectada
            phase1Commands.push(`iD*${affected.date}`);

            // 6. Encabezado
            this._appendHeaderInfo(phase1Commands, orderData, nameInfoCount);

            // 8. Items de la devolución ("d" + código_fiscal + precio + qty + desc)
            let globalDiscountAmount = Math.abs(Number(orderData.global_discount_amount || 0));
            for (const line of orderData.lines || []) {
                const linePrice = Number(line.price_unit || 0);
                if (linePrice < 0) {
                    globalDiscountAmount += Math.abs(linePrice);
                    continue;
                }
                if (linePrice <= 0) continue;

                const fiscalCode = String(line.fiscal_code || "1");
                const price = this._formatAmount(linePrice, config.max_amount_int, config.max_amount_decimal);
                const qty   = this._formatAmount(line.quantity || 1, config.max_qty_int, config.max_qty_decimal);
                const code  = line.product_code ? `|${line.product_code}|` : "";
                let desc  = (line.product_name || "PRODUCTO")
                    .replace(/Ñ/g, 'N').replace(/ñ/g, 'n')
                    .trim();

                if (desc.length > TfhkaDriver.MAX_PRODUCT_DESC_LEN) {
                    desc = desc.substring(0, TfhkaDriver.MAX_PRODUCT_DESC_LEN);
                }

                phase1Commands.push(`d${fiscalCode}${price}${qty}${code}${desc}`);
                this._appendItemDiscount(phase1Commands, line, config);
            }

            // 9. Subtotal
            phase1Commands.push("3");

            // 9.1 Descuento global
            if (globalDiscountAmount > 0) {
                const discount = this._formatAmount(globalDiscountAmount, config.disc_int, config.disc_decimal);
                phase1Commands.push(`q-${discount}`);
            }

            // Enviar FASE 1
            const ledger = this._newDocumentLedger();
            for (let i = 0; i < phase1Commands.length; i++) {
                const result = await this._sendDocumentCommand(phase1Commands[i], ledger, config, i > 0);
                if (!result.success) {
                    console.error("TfhkaDriver:: NC FASE 1 - comando falló:", phase1Commands[i], result.error);
                    await this.abortTransaction();
                    return { success: false, data: "", error: `Error NC [${phase1Commands[i]}]: ${result.error}` };
                }
            }

            const verification = await this._verifyRecoveredDocument(ledger);
            if (!verification.success) {
                console.error("TfhkaDriver:: printCreditNote - document out of sync with the printer:", verification.error);
                await this.abortTransaction();
                return { success: false, data: "", error: verification.error };
            }

            // ================================================================
            // FASE 1.5: Leer S25 para IGTF
            // ================================================================
            let paymentLines = orderData.payment_lines || [];
            const hasDivisa = this._hasDivisaPayment(paymentLines);
            if (hasDivisa) {
                const s25Result = await this.readS25Data();
                if (!s25Result.success) {
                    console.warn("TfhkaDriver::printCreditNote - No se pudo leer S25:", s25Result.error);
                }
            }

            // ================================================================
            // FASE 2: Pagos + footer + cierre
            // ================================================================
            const phase2Commands = [];
            this._appendPaymentCommands(phase2Commands, { ...orderData, payment_lines: paymentLines }, config);
            this._appendFooterInfo(phase2Commands, orderData);
            phase2Commands.push("199");

            for (let i = 0; i < phase2Commands.length; i++) {
                const cmd = phase2Commands[i];
                const result = await this._sendDocumentCommand(cmd, ledger, config);
                const is1xx = cmd.length === 3 && cmd.startsWith("1");
                if (!result.success) {
                    if (is1xx) {
                        console.warn("TfhkaDriver:: NC - Comando 1XX falló (no fatal):", cmd, result.error);
                        continue;
                    }
                    console.error("TfhkaDriver:: NC - Comando falló:", cmd, result.error);
                    await this.abortTransaction();
                    return { success: false, data: "", error: `Error NC [${cmd}]: ${result.error}` };
                }
            }

            const s1Result = await this._readS1Data();
            if (!s1Result.success) {
                return {
                    success: false,
                    data: "",
                    error: `Nota de crédito impresa, pero no se pudo leer S1: ${s1Result.error}`,
                };
            }

            const creditNoteNumber = s1Result.data.lastNCNumber;
            if (!creditNoteNumber) {
                return {
                    success: false,
                    data: "",
                    error: "Nota de crédito impresa, pero S1 no devolvió número de NC",
                };
            }

            return this._buildFiscalResponse("Nota de crédito impresa correctamente", creditNoteNumber, s1Result.data);

        } catch (error) {
            console.error("TfhkaDriver:: Error al imprimir nota de crédito", error);
            await this.abortTransaction();
            return { success: false, data: "", error: error.message };
        }
    }

    /**
     * Imprime una nota de débito fiscal (ND)
     * 
     * Diferencias con factura:
     * - Items usan prefijo backtick (`) + código_fiscal_texto + precio + qty + desc
     * - Requiere datos de la factura afectada: número, fecha, serial MF
     * 
     * @param {Object} orderData - Datos de la orden
     * @returns {Promise<Object>}
     */
    async _printDebitNoteDocument(orderData) {
        if (!this.isConnected) {
            return { success: false, data: "", error: "Impresora no conectada" };
        }

        // Validar factura afectada
        const affected = orderData.invoice_affected;
        if (!affected?.number) {
            return { success: false, data: "", error: "Nota de débito requiere número de factura afectada" };
        }
        if (!affected?.date) {
            return { success: false, data: "", error: "Nota de débito requiere fecha de factura afectada" };
        }
        if (!affected?.serial_machine) {
            return { success: false, data: "", error: "Nota de débito requiere serial de máquina fiscal de la factura afectada" };
        }

        // Verificar estado de la impresora
        const statusBefore = await this.getStatus();
        if (!statusBefore) {
            return { success: false, data: "", error: "No se puede leer el estado de la impresora" };
        }
        const sts1 = statusBefore.raw?.sts1;
        if (!this._isWaitingState(sts1)) {
            const aborted = await this.abortTransaction();
            if (!aborted) {
                return {
                    success: false,
                    data: "",
                    error: `La impresora tiene una transacción previa abierta (STS1=${this._formatSts(sts1)}). Reiníciala.`,
                };
            }
        }

        try {
            const FLAG21_CONFIGS = {
                "00": { max_amount_int: 8,  max_amount_decimal: 2, max_qty_int: 5,  max_qty_decimal: 3, max_payment_amount_int: 10, max_payment_amount_decimal: 2, disc_int: 7, disc_decimal: 2 },
                "01": { max_amount_int: 7,  max_amount_decimal: 3, max_qty_int: 5,  max_qty_decimal: 3, max_payment_amount_int: 10, max_payment_amount_decimal: 2, disc_int: 7, disc_decimal: 2 },
                "02": { max_amount_int: 6,  max_amount_decimal: 4, max_qty_int: 5,  max_qty_decimal: 3, max_payment_amount_int: 10, max_payment_amount_decimal: 2, disc_int: 7, disc_decimal: 2 },
                "30": { max_amount_int: 14, max_amount_decimal: 2, max_qty_int: 14, max_qty_decimal: 3, max_payment_amount_int: 15, max_payment_amount_decimal: 2, disc_int: 15, disc_decimal: 2 },
            };
            const config = FLAG21_CONFIGS[String(orderData.flag_21 || "00")] || FLAG21_CONFIGS["00"];

            // ================================================================
            // FASE 1: RIF, razón social, factura afectada, encabezado, items
            // ================================================================
            const phase1Commands = [];

            // 1. RIF del cliente (ND: va primero, antes de la factura afectada)
            const vat = orderData.partner?.vat || "V00000000";
            phase1Commands.push(`iR*${vat}`);

            // 2. Razón social del cliente
            const nameLines = this._wordWrap(
                orderData.partner?.name || "CLIENTE GENERICO",
                TfhkaDriver.MAX_LINE_LEN
            );
            phase1Commands.push(`iS*${nameLines[0]}`);
            let nameInfoCount = 0;
            const MAX_INFO_LINES = 10;
            for (let i = 1; i < nameLines.length && nameInfoCount < MAX_INFO_LINES; i++) {
                phase1Commands.push(`i${String(nameInfoCount++).padStart(2, '0')}${nameLines[i]}`);
            }

            // 3. Número de factura afectada
            const invoiceNumber = String(affected.number).padStart(8, '0');
            phase1Commands.push(`iF*${invoiceNumber}`);

            // 4. Serial de la máquina fiscal afectada
            phase1Commands.push(`iI*${affected.serial_machine}`);

            // 5. Fecha de factura afectada
            phase1Commands.push(`iD*${affected.date}`);

            // 6. Encabezado
            this._appendHeaderInfo(phase1Commands, orderData, nameInfoCount);

            // 8. Items de la nota de débito (backtick + código_fiscal + precio + qty + desc)
            let globalDiscountAmount = Math.abs(Number(orderData.global_discount_amount || 0));
            for (const line of orderData.lines || []) {
                const linePrice = Number(line.price_unit || 0);
                if (linePrice < 0) {
                    globalDiscountAmount += Math.abs(linePrice);
                    continue;
                }
                if (linePrice <= 0) continue;

                const fiscalCode = String(line.fiscal_code || "1");
                const price = this._formatAmount(linePrice, config.max_amount_int, config.max_amount_decimal);
                const qty   = this._formatAmount(line.quantity || 1, config.max_qty_int, config.max_qty_decimal);
                const code  = line.product_code ? `|${line.product_code}|` : "";
                let desc  = (line.product_name || "PRODUCTO")
                    .replace(/Ñ/g, 'N').replace(/ñ/g, 'n')
                    .trim();

                if (desc.length > TfhkaDriver.MAX_PRODUCT_DESC_LEN) {
                    desc = desc.substring(0, TfhkaDriver.MAX_PRODUCT_DESC_LEN);
                }

                phase1Commands.push(`\`${fiscalCode}${price}${qty}${code}${desc}`);
            }

            // 9. Subtotal
            phase1Commands.push("3");

            // 9.1 Descuento global
            if (globalDiscountAmount > 0) {
                const discount = this._formatAmount(globalDiscountAmount, config.disc_int, config.disc_decimal);
                phase1Commands.push(`q-${discount}`);
            }

            const ledger = this._newDocumentLedger();
            for (let i = 0; i < phase1Commands.length; i++) {
                const result = await this._sendDocumentCommand(phase1Commands[i], ledger, config, i > 0);
                if (!result.success) {
                    console.error("TfhkaDriver:: ND FASE 1 - comando falló:", phase1Commands[i], result.error);
                    await this.abortTransaction();
                    return { success: false, data: "", error: `Error ND [${phase1Commands[i]}]: ${result.error}` };
                }
            }

            const verification = await this._verifyRecoveredDocument(ledger);
            if (!verification.success) {
                console.error("TfhkaDriver:: printDebitNote - document out of sync with the printer:", verification.error);
                await this.abortTransaction();
                return { success: false, data: "", error: verification.error };
            }

            // ================================================================
            // FASE 1.5: Leer S25 para IGTF
            // ================================================================
            let paymentLines = orderData.payment_lines || [];
            const hasDivisa = this._hasDivisaPayment(paymentLines);
            if (hasDivisa) {
                const s25Result = await this.readS25Data();
                if (!s25Result.success) {
                    console.warn("TfhkaDriver::printDebitNote - No se pudo leer S25:", s25Result.error);
                }
            }

            // ================================================================
            // FASE 2: Pagos + footer + cierre
            // ================================================================
            const phase2Commands = [];
            this._appendPaymentCommands(phase2Commands, { ...orderData, payment_lines: paymentLines }, config);
            this._appendFooterInfo(phase2Commands, orderData);
            phase2Commands.push("199");

            for (let i = 0; i < phase2Commands.length; i++) {
                const cmd = phase2Commands[i];
                const result = await this._sendDocumentCommand(cmd, ledger, config);
                const is1xx = cmd.length === 3 && cmd.startsWith("1");
                if (!result.success) {
                    if (is1xx) {
                        console.warn("TfhkaDriver:: ND - Comando 1XX falló (no fatal):", cmd, result.error);
                        continue;
                    }
                    console.error("TfhkaDriver:: ND - Comando falló:", cmd, result.error);
                    await this.abortTransaction();
                    return { success: false, data: "", error: `Error ND [${cmd}]: ${result.error}` };
                }
            }

            const s1Result = await this._readS1Data();
            if (!s1Result.success) {
                return {
                    success: false,
                    data: "",
                    error: `Nota de débito impresa, pero no se pudo leer S1: ${s1Result.error}`,
                };
            }

            const debitNoteNumber = s1Result.data.lastDebtNoteNumber;
            if (!debitNoteNumber) {
                return {
                    success: false,
                    data: "",
                    error: "Nota de débito impresa, pero S1 no devolvió número de ND",
                };
            }

            return this._buildFiscalResponse("Nota de débito impresa correctamente", debitNoteNumber, s1Result.data);

        } catch (error) {
            console.error("TfhkaDriver:: Error al imprimir nota de débito", error);
            await this.abortTransaction();
            return { success: false, data: "", error: error.message };
        }
    }
}
