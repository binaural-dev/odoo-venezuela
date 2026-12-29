# Fix: el Kiosko espera el puerto de la máquina fiscal antes de imprimir la factura

## Why

Ticket 16867 (MONFARMACIA, Autopago CCCT 2, máquina Z7C7047888): después de
pagar con tarjeta, el Kiosko muestra seguido "Factura fiscal no se pudo
imprimir (motivo: Máquina fiscal no conectada)". La orden y la factura quedan
en Odoo, pero sin factura fiscal impresa, y hay que reimprimirla desde el menú
Debug MF.

Causa: el puerto serial de la máquina fiscal lo usan dos procesos:

1. El software VPOS de Megasoft (proceso de Windows, fuera del navegador)
   imprime el comprobante NO FISCAL del pago por la misma máquina fiscal.
2. El Kiosko (`self_order_fiscal.js`) abre el puerto bajo demanda para
   imprimir la factura, justo al llegar a `confirmationPage`.

El VPOS responde la aprobación (`codRespuesta "00"`) y el Kiosko registra la
orden enseguida. Si para entonces el VPOS todavía tiene el puerto tomado, o la
máquina sigue ocupada con el documento no fiscal, `TfhkaDriver.connect()`
devuelve `false` sin lanzar error. El Kiosko hacía **un solo intento**, así
que la factura fallaba.

`binaural_megasoft_self_order/megasoft_vpos.js` asume que "en el kiosko NO hay
máquina fiscal por Web Serial", algo que ya no es cierto desde este módulo. La
caja sí lo resuelve: `binaural_megasoft/PosState.js` espera y reintenta
reclamar el puerto después de cada operación con Megasoft
(`_reclaimFiscalPrinterPort`).

Evidencia en la BD de MONFARMACIA: el 100 % de las órdenes de los Autopagos se
pagan por Megasoft. Del 29/11 al 07/12 hay al menos 18 órdenes cuyo número
fiscal es mayor que el de órdenes posteriores de la misma máquina, es decir,
que se imprimieron tarde desde el Debug. Los casos reimpresos enseguida no se
pueden detectar así, como la orden del reporte (Autopago CCCT 2 - 000311,
factura fiscal 286).

## What Changes

- `ensureFiscalPrinterConnected({ waitForPort })`: con `waitForPort: true`
  reintenta la conexión hasta `KIOSK_MF_PORT_WAIT_ATTEMPTS` (10) veces, con
  `KIOSK_MF_PORT_RETRY_DELAY_MS` (1,5 s) entre intentos, unos 13,5 s como
  máximo. Sin la opción hace un solo intento, como antes.
- Usan la espera: `printKioskFiscalInvoice` (impresión en confirmación,
  reimpresión de pendientes y camino offline), `reprintKioskFiscalCopy` y
  `printKioskReportZ`. `checkFiscalPrinterConnection` (botón "Comprobar estado
  de conexión" del Debug) sigue con un solo intento para responder rápido.
- Solo se reintenta **conectar**, nunca `printInvoice`, así que un reintento
  no puede emitir dos documentos fiscales.
- Durante la espera sigue visible el overlay "espere mientras se imprime su
  factura" (`printingFiscalInvoice`), que ya cubre toda la impresión.

## Impact

- **Módulo**: `l10n_ve_pos_mf_self_order`
  (`static/src/overrides/self_order_fiscal.js`, test nuevo
  `static/tests/unit/kiosk_mf_port_wait.test.js`). No cambia
  `l10n_ve_mf_base` ni la caja (`l10n_ve_pos_mf`).
- **Capability afectada**: `pos-self-order-kiosk-fiscal-print` (delta en
  `specs/`).
- **Riesgo**: bajo. Si la máquina realmente no está conectada, el aviso
  aparece unos 13,5 s después en lugar de enseguida.
- **Fuera de alcance**: el comentario desactualizado de
  `binaural_megasoft_self_order/megasoft_vpos.js` (integra-addons) y el
  ticket 16814 (comprobantes de tarjeta impresos como NO FISCAL).

References: ti 16867
