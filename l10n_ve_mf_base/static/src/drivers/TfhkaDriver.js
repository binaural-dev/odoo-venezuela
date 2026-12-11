/** @odoo-module */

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

/**
 * Error de conexión bajo demanda: el puerto serial de la máquina fiscal no
 * pudo abrirse tras varios intentos (típicamente porque otro proceso, ej.
 * Megasoft VposUniversal, lo tiene abierto en ese instante).
 */
export class FiscalPrinterBusyError extends Error {
    constructor(message = "La máquina fiscal está en uso, intente de nuevo en unos segundos.") {
        super(message);
        this.name = "FiscalPrinterBusyError";
    }
}

export class TfhkaDriver {

    // Máximo de caracteres por línea que imprime la TFHKA
    static MAX_LINE_LEN = 40;

    constructor() {
        this.connection = new SerialConnection();
        this.isConnected = false;
        this.lastStatus = null;
        this.retryAttempts = 3;
        this.retryDelay = 500; // ms
        // Contador de referencias para withConnection(): permite que llamadas
        // anidadas (ej. imprimir un voucher y, en la misma operación de
        // negocio, disparar la impresión de la factura) reutilicen una sola
        // apertura de puerto en vez de abrir/cerrar dos veces.
        this._connectionRefCount = 0;
        // Distinto de `isConnected` (que solo es true mientras el puerto
        // está físicamente abierto, ventanas breves bajo demanda):
        // `isPaired` indica si el dispositivo ya fue autorizado por el
        // usuario en este navegador (navigator.serial.getPorts() no vacío),
        // sin necesidad de tener el puerto abierto en este instante. Es lo
        // que debe usarse para decidir "¿hay máquina fiscal disponible?" en
        // el resto del código (useFiscalMachine, etc.) — `isConnected` ya no
        // sirve para eso bajo el modelo de conexión bajo demanda.
        this.isPaired = false;
        // Actividad real de la conexión bajo demanda, para que el UI (botón
        // de pos_app.js) muestre algo mas util que "conectado" fijo:
        // "idle" (puerto libre, listo), "printing" (puerto abierto, en
        // medio de una operacion) o "waiting" (reintentando porque el
        // puerto esta ocupado por otro proceso, ej. Megasoft). Se notifica
        // via onActivityChange, que pos_app.js asigna al crear el driver.
        this.activity = "idle";
        this.onActivityChange = null;
    }

    _setActivity(activity) {
        this.activity = activity;
        if (typeof this.onActivityChange === "function") {
            this.onActivityChange(activity);
        }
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
    async connect({ requestPermission = false } = {}) {
        try {
            // Intentar reconexión automática primero
            let connected = await this.connection.autoConnect();
            
            // Solo solicitar permiso si se indica explícitamente
            // (requestPort() requiere un gesto del usuario)
            if (!connected && requestPermission) {
                connected = await this.connection.requestPort();
            }
            
            if (connected) {
                // Un connect() exitoso (autoConnect o requestPort) implica
                // que el dispositivo está autorizado en este navegador.
                this.isPaired = true;
                // Verificar que la impresora responda
                const status = await this.getStatus();
                this.isConnected = status !== null;
                return this.isConnected;
            }
            
            return false;
        } catch (error) {
            console.error("TfhkaDriver:: Error al conectar", error);
            return false;
        }
    }

    /**
     * Desconecta la impresora fiscal
     * @returns {Promise<void>}
     */
    async disconnect() {
        await this.connection.disconnect();
        this.isConnected = false;
    }

    /**
     * Ejecuta `fn` garantizando que el puerto esté abierto durante toda su
     * duración, y lo libera apenas termina — conexión "bajo demanda" en vez
     * de mantenerla abierta indefinidamente (evita disputar el puerto COM
     * con otros procesos que también hablan con la máquina fiscal, ej.
     * Megasoft VposUniversal).
     *
     * Reentrante: si ya hay una llamada a `withConnection` en curso (ej.
     * porque el caller externo también abrió su propio ciclo), esta
     * invocación solo incrementa el contador y reutiliza esa conexión —
     * no vuelve a abrir ni cierra hasta que la llamada más externa termine.
     * Nunca empaquetar manualmente dos operaciones distintas (ej. voucher +
     * factura) en un único `withConnection`: cada operación de impresión
     * completa debe pedir su propio ciclo: la reentrancia solo cubre el caso
     * de llamadas genuinamente anidadas, no una orquestación forzada desde
     * fuera.
     *
     * @param {() => Promise<any>} fn - Operación a ejecutar con el puerto abierto
     * @returns {Promise<any>} - Lo que retorne `fn`
     * @throws {FiscalPrinterBusyError} - Si no se pudo abrir el puerto tras los reintentos
     */
    async withConnection(fn) {
        const isOuter = this._connectionRefCount === 0;
        this._connectionRefCount++;
        try {
            if (isOuter) {
                await this._connectWithRetry();
            }
            this._setActivity("printing");
            return await fn();
        } finally {
            this._connectionRefCount--;
            if (this._connectionRefCount === 0) {
                await this.disconnect();
                this._setActivity("idle");
            }
        }
    }

    /**
     * Intenta conectar con reintentos cortos, absorbiendo el caso en que
     * otro proceso tiene el puerto abierto en ese instante puntual.
     * @param {number} maxAttempts
     * @param {number} delayMs
     * @throws {FiscalPrinterBusyError}
     */
    async _connectWithRetry(maxAttempts = 3, delayMs = 400) {
        for (let attempt = 1; attempt <= maxAttempts; attempt++) {
            if (await this.connect()) {
                return;
            }
            if (attempt < maxAttempts) {
                // El primer intento falló: el puerto está ocupado por otro
                // proceso (ej. Megasoft) en este instante puntual.
                this._setActivity("waiting");
                await new Promise((resolve) => setTimeout(resolve, delayMs));
            }
        }
        throw new FiscalPrinterBusyError();
    }

    /**
     * Adquiere una referencia manual a la conexión, para sesiones
     * interactivas (ej. el Fiscalizador de debug) que necesitan mantener el
     * puerto abierto mientras el usuario hace varias operaciones sueltas,
     * en vez de abrir y cerrar por cada comando como hace withConnection().
     *
     * Comparte el mismo contador que withConnection(): si una impresión
     * real (ej. una factura) ocurre mientras hay una sesión de debug
     * abierta, simplemente reutiliza esta misma conexión.
     *
     * SIEMPRE debe cerrarse con `releaseConnection()` (típicamente en
     * `onWillUnmount`/`finally`), o el puerto quedará abierto indefinidamente
     * otra vez, igual que con el modelo anterior.
     * @throws {FiscalPrinterBusyError}
     */
    async acquireConnection() {
        const isOuter = this._connectionRefCount === 0;
        this._connectionRefCount++;
        if (isOuter) {
            try {
                await this._connectWithRetry();
            } catch (error) {
                this._connectionRefCount--;
                throw error;
            }
        }
        this._setActivity("printing");
    }

    /**
     * Libera una referencia adquirida con `acquireConnection()`. Debe
     * llamarse exactamente una vez por cada `acquireConnection()` exitoso.
     */
    async releaseConnection() {
        if (this._connectionRefCount === 0) {
            return;
        }
        this._connectionRefCount--;
        if (this._connectionRefCount === 0) {
            await this.disconnect();
            this._setActivity("idle");
        }
    }

    /**
     * Envía un comando y espera respuesta (con reintentos en caso de NAK)
     * @param {string} command - Comando ASCII
     * @param {number} timeout - Timeout en ms
     * @param {boolean} checkStatus - Verificar status antes de enviar (default: true)
     * @param {boolean} skipFlush - Saltar flushBuffer (para comandos dentro de una transacción)
     * @returns {Promise<Object>} - { success: boolean, data: string, error: string }
     */
    async sendCommand(command, timeout = null, checkStatus = true, skipFlush = false) {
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
        // El Reporte Z no se puede repetir sin efecto: si la impresora recibió
        // el comando y no contestó a tiempo, puede que sí lo esté imprimiendo.
        // Reenviarlo emitiría un segundo Z en cero (ticket 16972).
        const isNonRepeatable = command.startsWith('I0Z');

        for (let attempt = 0; attempt < this.retryAttempts; attempt++) {
            let written = false;
            try {
                if (attempt === 0 && !skipFlush) {
                    await this.connection.flushBuffer();
                }

                const frame = FiscalProtocol.buildFrame(command);

                const sent = await this.connection.write(frame);
                if (!sent) {
                    throw new Error("Error al escribir en puerto serial");
                }
                written = true;

                await new Promise(resolve => setTimeout(resolve, cmdDelay));

                const response = await this.connection.read(timeout);
                if (!response) {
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
                if (written && isNonRepeatable) {
                    // No se reenvía: quien llama debe confirmar con S1 si el
                    // contador de Z avanzó.
                    return {
                        success: false,
                        data: "",
                        error: "La impresora no confirmó el Reporte Z. Puede que sí lo haya impreso.",
                        noResponse: true,
                    };
                }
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

            // Intentar cancelar el documento actual con "9" (Anular Documento)
            const frame9 = FiscalProtocol.buildFrame("9");
            await this.connection.write(frame9);
            const response9 = await this.connection.read(3000);
            
            if (response9 && FiscalProtocol.isACK(response9)) {
                await new Promise(resolve => setTimeout(resolve, 500));
                return true;
            }

            const statusAfter9 = await this.getStatus();
            const stsAfter9 = statusAfter9?.raw?.sts1;
            if (this._isWaitingState(stsAfter9)) {
                return true;
            }

            // Si "9" no funcionó, intentar con "199" (Fin de Documento)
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

    async _readS1Data() {
        const response = await this.sendCommand("S1", 5000, false);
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
    _formatAmount(num, intPart, decPart) {
        const fixed = Number(num).toFixed(decPart);
        const [integer, decimal] = fixed.split('.');

        return integer.padStart(intPart, '0') + (decimal || '').padStart(decPart, '0');
    }

    /**
     * Cantidad de la línea a registrar. Si no viene informada se asume 1 (los
     * llamadores históricos no siempre la mandan), pero una cantidad
     * EXPLÍCITA en 0 no se convierte en 1: esas líneas se omiten antes (ver
     * `_isZeroQuantityLine`).
     * @param {Object} line
     * @returns {number}
     */
    _lineQuantity(line) {
        return line.quantity == null || line.quantity === "" ? 1 : Number(line.quantity);
    }

    /**
     * ¿La línea trae cantidad 0? Odoo no la cobra ni mueve inventario, así que
     * no se registra en la máquina fiscal. Antes `line.quantity || 1` la
     * convertía en una unidad y la factura fiscal cobraba de más (ticket
     * Diesel Chacao, orden Tienda/0211).
     * @param {Object} line
     * @returns {boolean}
     */
    _isZeroQuantityLine(line) {
        return Math.abs(this._lineQuantity(line)) < 1e-9;
    }

    /**
     * ¿El número cabe en el campo de ancho fijo que el Flag 21 reserva?
     *
     * NO basta con comparar `num < 10 ** intPart`: `_formatAmount` redondea con
     * `toFixed(decPart)` ANTES de partir el número, y ese redondeo puede subir
     * un dígito entero justo en el borde. Ejemplo real:
     *
     *     9999999.996 < 1e7                       -> true  (la comparación deja pasar)
     *     _formatAmount(9999999.996, 7, 2)        -> "1000000000" (10 chars, no 9)
     *
     * Es decir, la comparación cruda deja pasar un valor que luego produce una
     * cadena MÁS LARGA de lo que el protocolo acepta, y la trama sale
     * malformada — el escenario que puede trabar la impresora en el cierre
     * `199`. La única guarda fiable es formatear primero y medir el resultado.
     *
     * @param {number} num
     * @param {number} intPart - Dígitos de la parte entera que reserva el Flag 21
     * @param {number} decPart - Dígitos de la parte decimal
     * @returns {boolean} true si la cadena formateada tiene exactamente el
     *                    ancho del campo (`intPart + decPart`)
     */
    _amountFitsField(num, intPart, decPart) {
        return this._formatAmount(num, intPart, decPart).length === intPart + decPart;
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

    /**
     * Pie de documento: línea informativa de descuento global (si aplica),
     * líneas de pie configuradas en el POS y líneas adicionales.
     *
     * La línea de monto se emite SIEMPRE, en los tres documentos. (Hubo un
     * parámetro `skipDiscountInfo` para suprimirla en la factura cuando el
     * descuento salía por línea con `q-`: se eliminó al separar campaña de
     * global, porque el agregado del pie dejó de ser redundante con los `q-`
     * — ahora representa algo genuinamente distinto, el descuento sobre el
     * TOTAL del pedido.)
     *
     * @param {Array} commands - Buffer de comandos fiscales
     * @param {Object} orderData - Datos de la orden. `printInvoice` con el
     *        interruptor en ON pasa aquí una copia con
     *        `global_discount_amount`/`_rate` ya sustituidos por la porción
     *        "solo global"; NC/ND pasan la orden tal cual.
     */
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
     * Formatea un monto para mostrar en líneas informativas del ticket
     * (NO usar para comandos de protocolo tipo 2XX, esos usan _formatAmount
     * con dígitos crudos). Formato venezolano: punto para miles, coma para
     * decimales. Ej: 39290.94 -> "39.290,94"
     *
     * `decimalPlaces` viene de la moneda de Odoo (`currency.decimal_places`,
     * propagada por `_convertOrderForDriver` como `orderData.currency_decimal_places`),
     * no de un literal fijo: es un MONTO, y una moneda con más o menos de 2
     * decimales no debe truncarse/rellenarse a 2 por default. Default `2` sólo
     * como último recurso si el llamador no lo provee.
     * @param {number} value
     * @param {number} [decimalPlaces=2]
     * @returns {string}
     */
    _formatDisplayAmount(value, decimalPlaces = 2) {
        const [intPart, decPart] = Number(value).toFixed(decimalPlaces).split(".");
        const intWithThousands = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
        return decPart ? `${intWithThousands},${decPart}` : intWithThousands;
    }

    /**
     * Emite las líneas informativas sobre el descuento global aplicado: el
     * MONTO ("DESC. GLOBAL = X") y, si el descuento se recortó, el AVISO
     * ("DESC. GLOBAL EXCEDIO SUBTOTAL").
     *
     * Se invoca desde `_appendFooterInfo`, es decir desde los tres documentos
     * (factura, NC y ND), y SIEMPRE emite las dos líneas que correspondan.
     *
     * (Nota histórica: este docstring afirmaba "Solo se invoca para facturas",
     * lo cual nunca fue cierto — `_appendFooterInfo` siempre se llamó también
     * desde printCreditNote/printDebitNote. Corregido al introducir el flag.
     * Hubo además un parámetro `skipAmountLine` que suprimía la línea de monto
     * en la factura cuando el descuento salía por línea vía `q-`; se eliminó
     * al separar el descuento de campaña del global: el agregado del pie ya no
     * duplica ningún `q-`, es el descuento sobre el TOTAL del pedido.)
     *
     * El cálculo de la tasa y del monto ya viene resuelto en el PosStore
     * (`global_discount_rate`, `global_discount_amount`, `global_clamped`).
     * Aquí se formatea y se infiere un índice `iXX` libre dentro del cupo de 10
     * líneas informativas. Avanza `counter.value` para que el resto del pie
     * continúe con índices consecutivos.
     *
     * @param {Array} commands - Buffer de comandos fiscales
     * @param {Object} orderData - Datos de la orden
     * @param {Object} counter - { value: number } mutable; índice actual
     * @returns {boolean} true si al menos una línea fue emitida
     */
    _appendDiscountInfoLine(commands, orderData, counter) {
        const rate = Number(orderData?.global_discount_rate || 0);
        const amount = Number(orderData?.global_discount_amount || 0);
        const clamped = Boolean(orderData?.global_clamped);

        if (!(rate > 0) && !(amount > 0) && !clamped) {
            return false;
        }

        const MAX_INFO_LINES = 10;
        let emitted = false;

        // El AVISO de clamp se evalúa aparte del monto, más abajo: es el único
        // rastro impreso de que el descuento se recortó, y debe salir incluso
        // si el monto agregado terminó en 0 (pedido cuyas líneas ya estaban
        // todas al 100% de campaña). El pop-up del POS sólo lo ve el cajero;
        // el ticket es lo que se lleva el cliente.
        if (rate > 0 && amount > 0) {
            if (counter.value >= MAX_INFO_LINES) {
                console.warn(
                    `TfhkaDriver:: No hay slot libre para línea informativa de descuento global (slots usados: ${counter.value}/10)`
                );
            } else {
                const decimalPlaces = Number(orderData?.currency_decimal_places ?? 2);
                const text = `DESC. GLOBAL = ${this._formatDisplayAmount(amount, decimalPlaces)}`;
                commands.push(`i${String(counter.value).padStart(2, '0')}${text.substring(0, 127)}`);
                counter.value++;
                emitted = true;
            }
        }

        if (clamped) {
            if (counter.value >= MAX_INFO_LINES) {
                console.warn(
                    `TfhkaDriver:: No hay slot libre para el aviso de clamp del descuento global (slots usados: ${counter.value}/10)`
                );
            } else {
                commands.push(
                    `i${String(counter.value).padStart(2, '0')}DESC. GLOBAL EXCEDIO SUBTOTAL`
                );
                counter.value++;
                emitted = true;
            }
        }

        return emitted;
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

    _appendPaymentCommands(commands, orderData, config) {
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
            for (const payment of payments) {
                const amount = Math.abs(Number(payment.amount || 0));
                if (amount <= 0) {
                    continue;
                }
                const methodCode = String(payment.payment_method_code || "01").padStart(2, '0');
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
            const sent2xx = (commands || []).filter(c => c.startsWith("2"));
            const total2xxAmount = sent2xx.reduce((sum, cmd) => {
                const amountStr = cmd.substring(3);
                return sum + parseInt(amountStr, 10);
            }, 0);
            console.log("TfhkaDriver::PaymentCommands - resumen 2XX:", {
                cantidad: sent2xx.length,
                comandos: sent2xx,
                suma_cruda: total2xxAmount,
            });
            // NO se envía "1XX": el "199" final cierra el documento con IGTF.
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
     * Imprime una factura fiscal (secuencia completa TFHKA)
     * @param {Object} orderData - Datos de la orden del POS
     * @param {Object} flag21Config - Configuración de formato numérico según flag 21
     * @returns {Promise<Object>} - { success: boolean, data: string, error: string }
     */
    async printInvoice(orderData, flag21Config = null) {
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
            //
            // Con `line_discount_via_q` en ON se registra el precio BRUTO del
            // ítem y, si la línea trae descuento PROPIO (el de su regla de
            // campaña), se emite inmediatamente después el comando `q-` con el
            // MONTO exacto. El protocolo aplica `q-` SOLO al ítem que lo
            // precede y lo imprime como "DESC" bajo ese producto, con su misma
            // tasa de impuesto (Manual V8.5.0, Tabla 29 pág. 34 y desglose por
            // tasa de la pág. 35).
            //
            // `discount_amount` lleva ÚNICAMENTE el descuento de campaña de la
            // línea. El descuento del botón "Descuento Global" NO se mezcla
            // aquí: se aplica agregado sobre el subtotal, más abajo (paso 7.1).
            //
            // Con el interruptor en OFF (default) se ignoran por completo
            // `gross_price_unit` y `discount_amount`: el ítem se registra con
            // `price_unit` (ya neto, con campaña y global embebidos) y el pie
            // emite la línea agregada "DESC. GLOBAL" con los montos
            // históricos. Es decir, el comportamiento histórico (Estrategia A)
            // byte por byte.
            //
            // ⚠ El camino `q-` por línea NO está validado contra impresora
            // física — ver DISCOUNT_STRATEGY.md, sección "Riesgo abierto".
            // Queda por confirmar contra hardware real que `q-` tras un ítem
            // positivo devuelva ACK y no NAK, también en combinación con
            // IGTF / pagos en divisa (Flag 50 = 01).
            let lineDiscountViaQ = Boolean(orderData.line_discount_via_q);
            const discountOverflowLines = [];
            const grossPriceOverflowLines = [];

            // C2 (revisión formal): pre-pasada de degradación de DOCUMENTO
            // COMPLETO. Antes, cuando el precio BRUTO de una línea no cabía en
            // los dígitos del Flag 21, esa línea SOLA se degradaba a precio
            // NETO sin `q-` (guarda que sigue abajo, ahora como red de
            // seguridad). El problema: `global_only_discount_amount` /
            // `global_only_discount_rate` (calculados en PosStore ANTES de que
            // el driver decida degradar nada) seguían incluyendo la porción
            // global de ESA línea degradada — que ya había quedado embebida
            // silenciosamente en su precio neto. El `q-` agregado del pie la
            // restaba OTRA VEZ: descuento duplicado para esa línea.
            //
            // Fix: si CUALQUIER línea del documento desbordaría en precio
            // BRUTO, se aborta el camino "q- por línea" para TODO el
            // documento (se fuerza `lineDiscountViaQ = false`, como si
            // `orderData.line_discount_via_q` hubiera venido en `false` desde
            // el origen). El documento completo cae, byte por byte, al
            // comportamiento histórico ya validado (Estrategia A: todos los
            // ítems a precio neto, sin `q-` por línea; el pie usa
            // `global_discount_amount`/`_rate` HISTÓRICOS, no los `_only`,
            // porque más abajo la copia de `orderData` para el pie sólo se
            // arma `if (lineDiscountViaQ)`).
            let documentGrossOverflow = false;
            if (lineDiscountViaQ) {
                for (const line of orderData.lines || []) {
                    if (this._isZeroQuantityLine(line)) continue;
                    if (line.gross_price_unit == null) {
                        continue;
                    }
                    const grossPrice = Number(line.gross_price_unit);
                    if (!this._amountFitsField(grossPrice, config.max_amount_int, config.max_amount_decimal)) {
                        grossPriceOverflowLines.push(line.product_name || "PRODUCTO");
                        documentGrossOverflow = true;
                    }
                }
                if (documentGrossOverflow) {
                    console.warn(
                        "TfhkaDriver:: El precio BRUTO de una o más líneas excede los dígitos del " +
                        `Flag 21 (${config.max_amount_int} enteros); TODO el documento se degrada a ` +
                        "Estrategia A (precio neto, sin q- por línea):",
                        grossPriceOverflowLines.join(", ")
                    );
                    lineDiscountViaQ = false;
                }
            }

            for (const line of orderData.lines || []) {
                if (this._isZeroQuantityLine(line)) continue;
                // `gross_price_unit` es el precio antes de descuento (lo pone
                // _convertOrderForDriver). Fallback a `price_unit` (neto) para
                // no romper si algún llamador no populó el campo nuevo.
                const netPrice = Number(line.price_unit || 0);
                const usesGrossPrice = lineDiscountViaQ && line.gross_price_unit != null;
                let linePrice = Number(usesGrossPrice ? line.gross_price_unit : netPrice);
                let emitLineDiscount = lineDiscountViaQ;

                // Guarda de desbordamiento del PRECIO del ítem, por línea.
                // Con la pre-pasada de arriba, este bloque es INALCANZABLE en
                // la práctica: si CUALQUIER línea desbordaba, `lineDiscountViaQ`
                // ya quedó forzado a `false` para todo el documento, así que
                // `usesGrossPrice` nunca vuelve a ser `true` aquí. Se deja
                // como red de seguridad silenciosa (no como código muerto: si
                // algún día este loop iterara una colección distinta de la de
                // la pre-pasada, o `_amountFitsField`/`config` cambiaran entre
                // medio, esta guarda sigue evitando construir una trama
                // malformada para esa línea puntual).
                if (
                    usesGrossPrice &&
                    !this._amountFitsField(linePrice, config.max_amount_int, config.max_amount_decimal)
                ) {
                    console.warn(
                        "TfhkaDriver:: (red de seguridad) Precio BRUTO excede los dígitos del Flag 21 " +
                        `(${config.max_amount_int} enteros); la línea se degrada a precio neto sin q-:`,
                        line.product_name || "PRODUCTO",
                        linePrice
                    );
                    if (!grossPriceOverflowLines.includes(line.product_name || "PRODUCTO")) {
                        grossPriceOverflowLines.push(line.product_name || "PRODUCTO");
                    }
                    linePrice = netPrice;
                    emitLineDiscount = false;
                }

                if (linePrice <= 0) continue;

                const taxChar = this._getTaxCharacter(line.fiscal_code || "1");
                const price = this._formatAmount(linePrice, config.max_amount_int, config.max_amount_decimal);
                const qty   = this._formatAmount(this._lineQuantity(line), config.max_qty_int, config.max_qty_decimal);
                const code  = line.product_code ? `|${line.product_code}|` : "";
                let desc  = (line.product_name || "PRODUCTO")
                    .replace(/Ñ/g, 'N')
                    .replace(/ñ/g, 'n')
                    .trim();

                const overhead = 1 + price.length + qty.length + code.length;
                const available = TfhkaDriver.MAX_LINE_LEN - overhead;
                if (available > 0 && desc.length > available) {
                    desc = desc.substring(0, available);
                }

                phase1Commands.push(`${taxChar}${price}${qty}${code}${desc}`);

                // Descuento por MONTO sobre el ítem recién registrado. El
                // formato de dígitos depende del Flag 21
                // (`config.disc_int`/`disc_decimal`) — el MISMO que ya usa el
                // descuento global agregado de NC/ND, documentado en la Tabla
                // 22 págs. 27-28 del Manual V8.5.0 ("DESCUENTO Y RECARGO POR
                // MONTO"). El monto viene ya calculado y redondeado por Odoo:
                // la impresora sólo lo resta, no rehace ninguna cuenta.
                const discountAmount = Number(line.discount_amount || 0);
                if (emitLineDiscount && discountAmount > 0) {
                    // Guarda: si el monto no cabe en los dígitos enteros que el
                    // Flag 21 reserva, `_formatAmount` NO truncaría — devolvería
                    // una cadena más larga y la trama saldría malformada, con
                    // riesgo de trabar la impresora en el cierre `199`. En ese
                    // caso extremo se omite el `q-` (el ítem queda impreso a su
                    // precio bruto) y se reporta la línea al caller.
                    //
                    // La comprobación se hace sobre la cadena YA FORMATEADA
                    // (`_amountFitsField`) y no contra `10 ** disc_int`: el
                    // `toFixed()` interno de `_formatAmount` puede subir un
                    // dígito entero en el borde y la comparación cruda lo
                    // dejaría pasar (ver docblock de `_amountFitsField`).
                    if (this._amountFitsField(discountAmount, config.disc_int, config.disc_decimal)) {
                        phase1Commands.push(
                            `q-${this._formatAmount(discountAmount, config.disc_int, config.disc_decimal)}`
                        );
                    } else {
                        console.warn(
                            "TfhkaDriver:: Monto de descuento excede los dígitos del Flag 21 " +
                            `(${config.disc_int} enteros); se omite el q- de la línea:`,
                            line.product_name || "PRODUCTO",
                            discountAmount
                        );
                        discountOverflowLines.push(line.product_name || "PRODUCTO");
                    }
                }
            }

            // 7. Subtotal
            phase1Commands.push("3");

            // 7.1 Descuento GLOBAL agregado (sólo en el camino `q-` por línea).
            //
            // Los `q-` de arriba llevan ÚNICAMENTE el descuento de campaña de
            // cada producto. El descuento del botón "Descuento Global" se
            // calcula sobre el TOTAL del pedido, así que se aplica aquí, sobre
            // el subtotal — exactamente el mismo comando y la misma posición
            // que ya usan `printCreditNote`/`printDebitNote` en producción.
            //
            // NO es decorativo: si sólo se imprimiera la línea informativa
            // `iXX` del pie, la impresora cobraría el subtotal neto de campaña
            // mientras los montos de pago `2XX` (calculados por Odoo) vendrían
            // ya netos también del global, y el cierre `199` sería rechazado
            // con NAK por descuadre.
            let globalOnlyAmount = Math.abs(Number(
                lineDiscountViaQ ? (orderData.global_only_discount_amount || 0) : 0
            ));
            if (globalOnlyAmount > 0) {
                if (this._amountFitsField(globalOnlyAmount, config.disc_int, config.disc_decimal)) {
                    phase1Commands.push(
                        `q-${this._formatAmount(globalOnlyAmount, config.disc_int, config.disc_decimal)}`
                    );
                } else {
                    // Mismo criterio que las guardas por línea: antes que
                    // construir una trama malformada (que puede trabar la
                    // impresora en el `199`), se omite el comando y se reporta.
                    console.warn(
                        "TfhkaDriver:: Monto de descuento global excede los dígitos del Flag 21 " +
                        `(${config.disc_int} enteros); se omite el q- agregado:`,
                        globalOnlyAmount
                    );
                    discountOverflowLines.push("DESCUENTO GLOBAL");
                    globalOnlyAmount = 0;
                }
            }

            console.log("TfhkaDriver::printInvoice - FASE 1: items:", orderData.lines?.length, "comandos:", phase1Commands.length);

            // Enviar FASE 1 a la impresora
            for (let i = 0; i < phase1Commands.length; i++) {
                const result = await this.sendCommand(phase1Commands[i], null, false, i > 0);
                if (!result.success) {
                    console.error("TfhkaDriver:: FASE 1 - comando falló:", phase1Commands[i], result.error);
                    await this.abortTransaction();
                    return { success: false, data: "", error: `Error en comando FASE 1 [${phase1Commands[i]}]: ${result.error}` };
                }
            }

            // ================================================================
            // FASE 2: Construir y enviar pagos + footer + cierre
            // ================================================================
            const phase2Commands = [];
            console.log("TfhkaDriver::printInvoice - payment_lines a enviar:", JSON.stringify(orderData.payment_lines));
            this._appendPaymentCommands(phase2Commands, orderData, config);
            // La línea agregada "DESC. GLOBAL = X" se emite SIEMPRE: ya no es
            // redundante con los `q-` por línea, porque esos llevan sólo el
            // descuento de campaña de cada producto y ésta el descuento sobre
            // el total del pedido.
            //
            // Con el interruptor en ON el monto y la tasa que se muestran son
            // los de la porción "solo global" (la que realmente se aplicó
            // arriba con el `q-` agregado); con el interruptor en OFF se
            // muestran los históricos, que ya venían embebidos en los precios
            // netos — Estrategia A, byte por byte. NC/ND llaman igual que
            // siempre, con la orden tal cual.
            this._appendFooterInfo(
                phase2Commands,
                lineDiscountViaQ
                    ? {
                        ...orderData,
                        global_discount_amount: globalOnlyAmount,
                        global_discount_rate: Number(orderData.global_only_discount_rate || 0),
                    }
                    : orderData
            );
            phase2Commands.push("199");

            const payment2xxCommands = phase2Commands.filter(c => c.startsWith("2"));
            const total2xx = payment2xxCommands.reduce((sum, cmd) => {
                const raw = cmd.substring(3) || "0";
                return sum + parseInt(raw, 10);
            }, 0) / 100;
            console.log("TfhkaDriver::printInvoice - total 2XX enviados a impresora:", total2xx, "cantidad:", payment2xxCommands.length);

            let payment199Result = null;
            for (let i = 0; i < phase2Commands.length; i++) {
                const cmd = phase2Commands[i];
                const result = await this.sendCommand(cmd, null, false, true);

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
            // Líneas cuyo MONTO de descuento no cabía en los dígitos enteros
            // del Flag 21 y por eso se imprimieron sin el renglón "DESC". El
            // PosStore levanta un pop-up con esta lista (mismo patrón que
            // `global_clamped`).
            fiscalResponse.line_discount_overflow_lines = discountOverflowLines;
            // Líneas cuyo PRECIO BRUTO no cabía en los dígitos del Flag 21 y
            // por eso se degradaron al precio neto (comportamiento histórico) y
            // sin renglón "DESC". Se reporta aparte de
            // `line_discount_overflow_lines` porque la consecuencia visible es
            // distinta: ahí el ítem sí sale a precio bruto, aquí sale a neto.
            fiscalResponse.line_gross_price_overflow_lines = grossPriceOverflowLines;
            // C2 (revisión formal): distingue la degradación de DOCUMENTO
            // COMPLETO (esta bandera) de una degradación de una sola línea.
            // Con el fix de arriba, `grossPriceOverflowLines` no vacío implica
            // SIEMPRE `line_discount_via_q_document_degraded = true` (todo el
            // documento cayó a Estrategia A) — no puede haber degradación
            // parcial. El PosStore la usa para dar un mensaje más preciso.
            fiscalResponse.line_discount_via_q_document_degraded = documentGrossOverflow;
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
    async printCreditNote(orderData) {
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
            //
            // `line.price_unit` (el que arma `_convertOrderForDriver`) ya viene
            // NETO de todo descuento (campaña + global, en cascada) — así es
            // como se diseñó para que `printInvoice` con el interruptor de
            // línea apagado imprima el total correcto usando solo ese precio.
            // Por eso aquí NO se resta ningún `q-` agregado adicional: hacerlo
            // (como hacía esta función antes) restaba el descuento global DOS
            // VECES — una implícita en `price_unit`, otra explícita vía `q-` —
            // y la nota de crédito/débito devolvía de menos. Confirmado con
            // hardware real: una NC de un pedido con 90% de campaña + Bs
            // 606,52 de descuento global daba Total = 3.283,32 en vez de los
            // 3.986,89 que cobró la factura original (ver DISCOUNT_STRATEGY.md).
            // La línea informativa "DESC. GLOBAL = X" del pie (`_appendFooterInfo`
            // más abajo) sigue mostrando el monto para referencia visual: es un
            // comando `iXX`, no mueve el total.
            for (const line of orderData.lines || []) {
                if (this._isZeroQuantityLine(line)) continue;
                const linePrice = Number(line.price_unit || 0);
                if (linePrice <= 0) continue;

                const fiscalCode = String(line.fiscal_code || "1");
                const price = this._formatAmount(linePrice, config.max_amount_int, config.max_amount_decimal);
                const qty   = this._formatAmount(this._lineQuantity(line), config.max_qty_int, config.max_qty_decimal);
                const code  = line.product_code ? `|${line.product_code}|` : "";
                let desc  = (line.product_name || "PRODUCTO")
                    .replace(/Ñ/g, 'N').replace(/ñ/g, 'n')
                    .trim();

                const overhead = 2 + price.length + qty.length + code.length;
                const available = TfhkaDriver.MAX_LINE_LEN - overhead;
                if (available > 0 && desc.length > available) {
                    desc = desc.substring(0, available);
                }

                phase1Commands.push(`d${fiscalCode}${price}${qty}${code}${desc}`);
            }

            // 9. Subtotal
            phase1Commands.push("3");

            // Enviar FASE 1
            for (let i = 0; i < phase1Commands.length; i++) {
                const result = await this.sendCommand(phase1Commands[i], null, false, i > 0);
                if (!result.success) {
                    console.error("TfhkaDriver:: NC FASE 1 - comando falló:", phase1Commands[i], result.error);
                    await this.abortTransaction();
                    return { success: false, data: "", error: `Error NC [${phase1Commands[i]}]: ${result.error}` };
                }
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
                const result = await this.sendCommand(cmd, null, false, true);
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
    async printDebitNote(orderData) {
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
            //
            // `line.price_unit` ya viene NETO de todo descuento (campaña +
            // global, en cascada) — ver el docblock equivalente en
            // `printCreditNote` para el detalle completo. No se resta ningún
            // `q-` agregado adicional aquí: hacerlo restaba el descuento
            // global DOS VECES y la nota de débito quedaba mal calculada. La
            // línea informativa "DESC. GLOBAL = X" del pie sigue mostrando el
            // monto para referencia visual sin afectar el total.
            for (const line of orderData.lines || []) {
                if (this._isZeroQuantityLine(line)) continue;
                const linePrice = Number(line.price_unit || 0);
                if (linePrice <= 0) continue;

                const fiscalCode = String(line.fiscal_code || "1");
                const price = this._formatAmount(linePrice, config.max_amount_int, config.max_amount_decimal);
                const qty   = this._formatAmount(this._lineQuantity(line), config.max_qty_int, config.max_qty_decimal);
                const code  = line.product_code ? `|${line.product_code}|` : "";
                let desc  = (line.product_name || "PRODUCTO")
                    .replace(/Ñ/g, 'N').replace(/ñ/g, 'n')
                    .trim();

                const overhead = 2 + price.length + qty.length + code.length;
                const available = TfhkaDriver.MAX_LINE_LEN - overhead;
                if (available > 0 && desc.length > available) {
                    desc = desc.substring(0, available);
                }

                phase1Commands.push(`\`${fiscalCode}${price}${qty}${code}${desc}`);
            }

            // 9. Subtotal
            phase1Commands.push("3");

            for (let i = 0; i < phase1Commands.length; i++) {
                const result = await this.sendCommand(phase1Commands[i], null, false, i > 0);
                if (!result.success) {
                    console.error("TfhkaDriver:: ND FASE 1 - comando falló:", phase1Commands[i], result.error);
                    await this.abortTransaction();
                    return { success: false, data: "", error: `Error ND [${phase1Commands[i]}]: ${result.error}` };
                }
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
                const result = await this.sendCommand(cmd, null, false, true);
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
