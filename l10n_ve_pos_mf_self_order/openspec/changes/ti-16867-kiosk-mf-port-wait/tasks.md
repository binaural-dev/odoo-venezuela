# Tasks

## 1. Diagnóstico

- [x] 1.1 El aviso sale cuando `ensureFiscalPrinterConnected` no logra
      conectar. `TfhkaDriver.connect()` devuelve `false` sin lanzar error si
      el puerto está ocupado o la máquina no responde al estado.
- [x] 1.2 El comprobante NO FISCAL del pago lo imprime el VPOS de Megasoft
      por la misma máquina fiscal. `binaural_megasoft_self_order` no cede ni
      espera el puerto en el Kiosko; la caja sí lo hace
      (`_reclaimFiscalPrinterPort`).
- [x] 1.3 BD de MONFARMACIA: órdenes de Autopago con número fiscal fuera de
      secuencia (impresas tarde) en ambos kioscos, todas pagadas por Megasoft.
      No hay órdenes del 29/11 al 07/12 sin número fiscal.

## 2. Fix

- [x] 2.1 `ensureFiscalPrinterConnected({ waitForPort })` con reintentos
      acotados (10 × 1,5 s) y pausa en `_waitForFiscalPort`.
- [x] 2.2 `printKioskFiscalInvoice`, `reprintKioskFiscalCopy` y
      `printKioskReportZ` usan `waitForPort: true`.
- [x] 2.3 `checkFiscalPrinterConnection` sigue con un solo intento.
- [x] 2.4 Test unitario `kiosk_mf_port_wait.test.js`.

## 3. Verificación

- [ ] 3.1 Correr los unit tests de `l10n_ve_pos_mf_self_order` (hoot).
- [ ] 3.2 En el Autopago: pagar con tarjeta y confirmar que, tras el
      comprobante NO FISCAL, sale la factura fiscal sin el aviso. En la
      consola debe verse "máquina fiscal conectada en el intento N/10".
- [ ] 3.3 Con la máquina fiscal desenchufada, el aviso aparece unos 13,5 s
      después y la orden queda para reimprimir desde el Debug MF.
