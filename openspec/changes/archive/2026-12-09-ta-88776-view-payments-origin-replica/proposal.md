## Why

Tarea 88776 «Reembolso con IGTF - Fase 2»
(https://www.binauraldev.com/odoo/action-1963/5782/action-345/88776). Validación del consultor del 2026-12-09
(mail.message 1142671), punto 2, escenario 88207: en la pantalla de pago de un reembolso, al pulsar un pago en «Ver
Pagos del Origen» el diálogo se cierra y no se agrega la línea; «Validar» sigue deshabilitado. Pasa en la caja Bs. y
en la caja USD.

Causa: `showPaymentsOrigin` esperaba el `SelectionPopup` y descartaba el pago elegido; nunca llamaba a
`addNewPaymentLine`. El popup nació solo informativo en bd395059b (2023-08-02, «Mostrar Pagos de factura Origen») y
así pasó a 17.0 (6708d0ea2) y a 19.0 (c08bf20cd). No es una regresión de ed3b3bf2b, que solo cambió la etiqueta.
En `origin/19.0` pasa igual.

Reproducido en `posconsultoria_igtf`: caja Bs., venta 265-1-000001 (Efectivo $ 11,95 + Efectivo Bs. 331,33 de
IGTF); caja USD, venta 262-2-000001 (Efectivo $ (USD) 11,95 + Efectivo Bs. (USD) $ 0,36). El popup devolvía el
pago (id 58) y el reembolso quedaba con 0 líneas, sin excepción en la consola.

De paso, al reproducirlo: «Reembolso total» sobre una orden de un solo producto que ya venía seleccionada al abrir
la pantalla de órdenes (recién cobrada) no dejaba crear el reembolso. El botón fija la cantidad pero no selecciona
la línea, y el core (`TicketScreen._prepareAutoRefundOnOrder`) no reembolsa una orden de un solo producto sin línea
seleccionada: `onDoRefund` salía sin hacer nada. Al pulsar la orden en la lista sí funcionaba, porque
`onClickOrder` selecciona la primera línea. También pasa en `origin/19.0`.

## What Changes

- `l10n_ve_pos` (`payment_screen.js`, `showPaymentsOrigin`): el pago elegido se replica en el reembolso con
  `_addRefundLineFromOrigin`. Agrega la línea por el mismo camino que el cajero (`addNewPaymentLine` y
  `updateSelectedPaymentline`), así aplican el IGTF fijo del reembolso, la tasa de la venta y la moneda de cobro.
  El monto va en la moneda en que se teclea el método (`_paymentOriginInputAmounts`): `tender_amount` para un método
  con moneda de cobro (EUR; Bs. en la caja USD), `foreign_amount` para un método en divisas y `amount` para el
  resto. Nunca devuelve más de lo que falta: si el pago original es mayor por más de un céntimo, queda la precarga
  de lo adeudado. Con terminal de pago, pago cobrado en otra moneda o sin monto en esa moneda, queda la precarga.
  Avisa y no agrega nada si el método no está en la caja, si el pago es el vuelto (`is_change`) o si no queda nada
  por devolver. Cerrar el popup sin elegir no cambia nada.
- `l10n_ve_pos` (`ticket_screen.js`, `onFullRefund`): si no hay línea seleccionada en una orden cobrada, selecciona
  la primera, como `onClickOrder`.
- `l10n_ve_pos` (`i18n/es_VE.po`): traducción de los cinco textos nuevos.
- Versión: sigue en 19.0.1.32.4 (ya subida en este PR; 19.0 está en 19.0.1.32.2).

Fuera de alcance (comportamiento del core de Odoo 19, igual al tecleo del cajero):

- En una caja sin ningún método de efectivo, el recorte de un método en la moneda de la caja pasa por
  `PaymentScreen.updateSelectedPaymentline` del core, que compara con signo (`amount > remainingDue + line.amount`):
  en un reembolso da «Maximum value reached» y la línea queda con todo lo adeudado.
- «Refund» pulsado directamente (sin «Reembolso total») sobre la orden de un solo producto que ya venía
  seleccionada sigue sin crear el reembolso: el core exige una línea seleccionada.

## Capabilities

### New Capabilities

(ninguna)

### Modified Capabilities

- `l10n_ve_pos`: «Consulta de pagos de la orden original en reembolsos» (elegir un pago lo replica) y «Botón de
  reembolso total en la pantalla de órdenes» (orden de un solo producto sin línea seleccionada).

## Impact

- **Código:** `l10n_ve_pos/static/src/overrides/screens/payment_screen/payment_screen.js`,
  `l10n_ve_pos/static/src/overrides/screens/ticket_screen/ticket_screen.js` y `l10n_ve_pos/i18n/es_VE.po`.
- **Pruebas:** Hoot en `l10n_ve_pos/static/tests/unit/payment_screen.test.js` y
  `l10n_ve_pos/static/tests/unit/ticket_screen_full_refund.test.js`.
- **Despliegue:** `-u l10n_ve_pos` (por las traducciones). Sin campos nuevos ni migración.
- **Relación:** toca el mismo `payment_screen.js` que el arreglo propuesto del reembolso en EUR (etiqueta del popup
  con lo cobrado en la moneda de cobro); son funciones distintas.
