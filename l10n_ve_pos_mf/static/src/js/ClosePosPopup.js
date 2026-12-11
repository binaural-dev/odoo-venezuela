/** @odoo-module **/

import { ClosePosPopup } from "@point_of_sale/app/navbar/closing_popup/closing_popup";
import { patch } from "@web/core/utils/patch";
import { useService } from "@web/core/utils/hooks";
import { ErrorPopup } from "@point_of_sale/app/errors/popups/error_popup";
import { ConfirmPopup } from "@point_of_sale/app/utils/confirm_popup/confirm_popup";
import { _t } from "@web/core/l10n/translation";

patch(ClosePosPopup.prototype, {
  setup() {
    super.setup(...arguments);
    this.orm = useService("orm");
    this.popup = useService("popup");
    this.state.isPrintingReport = false;
  },
  getFiscalPrinter() {
    return this.pos.getFiscalPrinter?.() || window.fiscalPrinter || null;
  },

  /**
   * En Odoo 17 este popup se confirma con Enter (AbstractAwaitablePopup
   * escucha keyup en toda la ventana) y el confirm() nativo cierra la sesión
   * sin imprimir el Reporte Z. Tras pulsar "Reporte X" el foco queda en ese
   * botón, así que un Enter (o un lector que envía Enter) cerraba la sesión
   * sin Z y el POS abría otra al volver (ticket 16649).
   * Enter queda deshabilitado aquí; Escape sigue funcionando.
   */
  _onWindowKeyup(event) {
    if (event.key === "Enter" || event.key === this.props.confirmKey) {
      return;
    }
    return super._onWindowKeyup(event);
  },

  /**
   * Cualquier confirmación del popup pasa por el flujo fiscal (pedidos sin
   * facturar → Reporte Z → cierre), nunca por el cierre nativo sin Z.
   */
  async confirm() {
    return await this.closeSessionAndPrintZ();
  },

  async generate_report_x() {
    if (this.state.isPrintingReport) {
      return;
    }

    const fiscalPrinter = this.getFiscalPrinter();
    if (!fiscalPrinter) {
      await this.popup.add(ErrorPopup, {
        title: _t("Maquina Fiscal no configurada"),
        body: _t("No hay una maquina fiscal configurada para esta caja."),
      });
      return;
    }

    this.state.isPrintingReport = true;
    try {
      // withConnection abre el puerto bajo demanda solo por esta impresión
      // y lo libera al terminar (evita disputar el puerto con Megasoft).
      const result = await fiscalPrinter.withConnection(() => fiscalPrinter.printReportX());
      if (!result.success) {
        await this.popup.add(ErrorPopup, {
          title: _t("Error al imprimir Reporte X"),
          body: _t(result.error || "Error desconocido"),
        });
      }
    } catch (error) {
      await this.popup.add(ErrorPopup, {
        title: _t("Error al imprimir Reporte X"),
        body: _t(error.message || "Error interno"),
      });
    } finally {
      this.state.isPrintingReport = false;
      // Sin foco en el botón, un Enter posterior no vuelve a imprimir el X.
      document.activeElement?.blur?.();
    }
  },

  /**
   * Lee S1 con reintentos. Justo después de un Reporte Z la impresora puede
   * seguir ocupada terminando de imprimirlo: no contesta, o contesta todavía
   * con el contador de Z anterior.
   * Cada _readS1Data() ya reintenta por dentro (sendCommand), así que aquí
   * se usan pocos intentos para no dejar el PdV esperando minutos.
   * Debe llamarse dentro de un withConnection().
   * @param {number} [minCounter] - si se indica, solo da la lectura por buena
   *   cuando el contador de Z es mayor que este valor (el Z ya se registró
   *   en la máquina); si nunca lo supera, devuelve la última lectura válida.
   * @returns {Promise<{success: boolean, data: Object|null, error: string}>}
   */
  async _readS1WithRetry(fiscalPrinter, attempts = 1, delayMs = 2000, minCounter = null) {
    let result = { success: false, data: null, error: "No se pudo leer S1" };
    let lastValid = null;
    for (let attempt = 1; attempt <= attempts; attempt++) {
      result = await fiscalPrinter._readS1Data();
      const counter = result.data?.dailyClosureCounter;
      if (result.success && result.data?.registeredMachineNumber && Number.isInteger(counter)) {
        lastValid = result;
        if (minCounter === null || counter > minCounter) {
          return result;
        }
      }
      if (attempt < attempts) {
        await new Promise((resolve) => setTimeout(resolve, delayMs));
      }
    }
    return lastValid || { success: false, data: null, error: result.error || "No se pudo leer S1" };
  },

  /**
   * Registra en Odoo el Z que reporta S1 (facturas/pedidos y sesión).
   */
  async _syncReportZ(s1Data) {
    const value = {
      valid: true,
      data: {
        _registeredMachineNumber: s1Data.registeredMachineNumber,
        _dailyClosureCounter: s1Data.dailyClosureCounter,
      },
    };
    await this.orm.call("account.move", "report_z", [[], this.pos.config.serial_machine, value]);
    await this.orm.call("pos.session", "set_report_z", [[this.pos.pos_session.id], value]);
  },

  /**
   * Imprime el Reporte Z de la sesión y lo registra en Odoo. No cierra la
   * sesión — solo se encarga de la parte fiscal.
   *
   * Garantiza un solo Z por sesión (ticket 16972):
   * - Si la sesión ya tiene Z registrado, no imprime nada.
   * - Antes de imprimir, guarda en la sesión el contador de Z de la máquina.
   *   Si un intento anterior imprimió el Z pero no pudo registrarlo, el
   *   contador ya avanzó: se registra ese Z y no se imprime otro.
   * - Después de imprimir, reintenta S1 mientras la impresora termina.
   * @returns {Promise<boolean>} true si el Z de la sesión quedó registrado
   */
  async _printFiscalReportZ() {
    const fiscalPrinter = this.getFiscalPrinter();
    if (!fiscalPrinter) {
      await this.popup.add(ErrorPopup, {
        title: _t("Maquina Fiscal no configurada"),
        body: _t("No hay una maquina fiscal configurada para esta caja."),
      });
      return false;
    }

    const sessionId = this.pos.pos_session.id;
    this.state.isPrintingReport = true;
    try {
      const zState = await this.orm.call("pos.session", "mf_get_report_z_state", [[sessionId]]);
      if (zState.report_z) {
        // El Z ya quedó registrado en un intento anterior; solo falta cerrar.
        return true;
      }

      const before = await fiscalPrinter.withConnection(() => this._readS1WithRetry(fiscalPrinter, 1));
      if (!before.success) {
        await this.popup.add(ErrorPopup, {
          title: _t("No se pudo leer la maquina fiscal"),
          body: _t(
            "No se pudo leer el estado (S1) de la maquina fiscal. No se imprimio el Reporte Z. Revisa la conexion e intenta de nuevo."
          ),
        });
        return false;
      }
      const counterBefore = before.data.dailyClosureCounter;

      if (zState.requested && counterBefore > zState.counter_before) {
        // El Z de esta sesión ya salió en un intento anterior: se registra
        // ese y no se manda otro a la máquina.
        await this._syncReportZ(before.data);
        return true;
      }
    } catch (error) {
      await this.popup.add(ErrorPopup, {
        title: _t("Error al preparar el Reporte Z"),
        body: _t(error.message || "Error interno"),
      });
      return false;
    } finally {
      this.state.isPrintingReport = false;
    }

    const { confirmed } = await this.popup.add(ConfirmPopup, {
      title: _t("Confirmar Reporte Z"),
      body: _t("El Reporte Z cerrara el dia fiscal actual. Esta accion es irreversible. Deseas continuar?"),
    });
    if (!confirmed) {
      return false;
    }

    this.state.isPrintingReport = true;
    try {
      const outcome = await fiscalPrinter.withConnection(async () => {
        // Contador justo antes de imprimir, guardado en la sesión antes de
        // mandar el I0Z para poder reconocer este Z en un reintento.
        const before = await this._readS1WithRetry(fiscalPrinter, 1);
        if (!before.success) {
          return { error: "read_before" };
        }
        const counterBefore = before.data.dailyClosureCounter;
        await this.orm.call("pos.session", "mf_mark_report_z_requested", [[sessionId], counterBefore]);

        const zResult = await fiscalPrinter.printReportZ();
        if (!zResult.success && !zResult.noResponse) {
          // La impresora rechazó el Z o no se llegó a enviar (sin papel,
          // tapa abierta, memoria fiscal llena, ocupada...): no se imprimió.
          // Se muestra su mensaje tal cual para que el cajero sepa qué hacer.
          return { error: "printer_error", detail: zResult.error };
        }
        // El Z se aceptó (ACK) o se envió sin respuesta: el contador de S1
        // dice si ya se emitió. Se espera a que suba.
        const after = await this._readS1WithRetry(fiscalPrinter, 2, 2000, counterBefore);
        if (after.success && after.data.dailyClosureCounter > counterBefore) {
          return { s1Data: after.data };
        }
        return { error: "unconfirmed" };
      });

      if (outcome.s1Data) {
        await this._syncReportZ(outcome.s1Data);
        return true;
      }

      const messages = {
        read_before: [
          _t("No se pudo leer la maquina fiscal"),
          _t("No se pudo leer el estado (S1) de la maquina fiscal. No se imprimio el Reporte Z. Intenta de nuevo."),
        ],
        printer_error: [
          _t("Error al imprimir Reporte Z"),
          outcome.detail || _t("La maquina fiscal no imprimio el Reporte Z."),
        ],
        unconfirmed: [
          _t("Reporte Z sin confirmar"),
          _t(
            "No se pudo confirmar con la maquina fiscal si el Reporte Z se imprimio. Revisa si salio el Z y vuelve a pulsar «Cerrar sesion e imprimir Z»: si el Z ya salio, se registrara sin imprimir otro; si no salio, se pedira confirmar para imprimirlo."
          ),
        ],
      };
      const [title, body] = messages[outcome.error];
      await this.popup.add(ErrorPopup, { title, body });
      return false;
    } catch (error) {
      await this.popup.add(ErrorPopup, {
        title: _t("Error al imprimir Reporte Z"),
        body: _t(error.message || "Error interno"),
      });
      return false;
    } finally {
      this.state.isPrintingReport = false;
    }
  },

  /**
   * Busca en la sesión actual pedidos que no tengan número de factura de
   * la máquina fiscal (mf_invoice_number). Se excluyen los pedidos
   * cancelados.
   * @returns {Promise<Array<{id: number, name: string}>>}
   */
  async _getUnfiscalizedOrders() {
    return await this.orm.searchRead(
      "pos.order",
      [
        ["session_id", "=", this.pos.pos_session.id],
        ["mf_invoice_number", "=", false],
        ["state", "!=", "cancel"],
      ],
      ["name"],
      { order: "id asc" }
    );
  },

  /**
   * Botón unificado: valida que todos los pedidos de la sesión estén
   * facturados en la máquina fiscal, imprime el Reporte Z, y solo si todo
   * fue exitoso continúa con el cierre nativo de la sesión de Odoo.
   */
  async closeSessionAndPrintZ() {
    if (this.state.isPrintingReport) {
      return;
    }

    const unfiscalizedOrders = await this._getUnfiscalizedOrders();
    if (unfiscalizedOrders.length > 0) {
      const MAX_SHOWN = 10;
      const shownNames = unfiscalizedOrders.slice(0, MAX_SHOWN).map((o) => o.name);
      let body = _t(
        "Existen %s pedido(s) sin facturar en esta sesion. Debes facturarlos antes de cerrar:\n\n%s",
        unfiscalizedOrders.length,
        shownNames.join("\n")
      );
      if (unfiscalizedOrders.length > MAX_SHOWN) {
        body += _t("\n\n... y %s mas", unfiscalizedOrders.length - MAX_SHOWN);
      }
      await this.popup.add(ErrorPopup, {
        title: _t("No se puede cerrar la sesion"),
        body,
      });

      // Tras aceptar el aviso, cerramos el popup de cierre y llevamos al
      // cajero directo a la lista de pedidos, filtrada para mostrar solo
      // los pendientes por facturar, de manera que pueda ubicarlos e
      // imprimirlos sin tener que buscarlos manualmente.
      this.cancel();
      this.pos.showScreen("TicketScreen", { ui: { filter: "UNFISCALIZED" } });
      return;
    }

    const zPrinted = await this._printFiscalReportZ();
    if (!zPrinted) {
      return;
    }

    // Flujo nativo de cierre de Odoo (respeta otros overrides encadenados,
    // por ejemplo binaural_pos_close para efectivo en moneda extranjera).
    await this.closeSession();
  },
});
