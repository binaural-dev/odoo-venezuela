## 1. Código

- [x] 1.1 `showPaymentsOrigin` en `payment_screen.js`: guarda el pago elegido y llama a `_addRefundLineFromOrigin`
- [x] 1.2 `_addRefundLineFromOrigin` y `_paymentOriginInputAmounts`: método de la caja, vuelto, nada por devolver,
      `addNewPaymentLine`, monto en la moneda del método, tolerancia de un céntimo, terminal y otra moneda
- [x] 1.3 `onFullRefund` en `ticket_screen.js`: selecciona la primera línea si no hay una seleccionada
- [x] 1.4 `i18n/es_VE.po`: cinco textos nuevos

## 2. Pruebas

- [x] 2.1 Hoot `_addRefundLineFromOrigin` y `showPaymentsOrigin` en `static/tests/unit/payment_screen.test.js`
      (escritas, no ejecutadas)
- [x] 2.2 Hoot `onFullRefund` en `static/tests/unit/ticket_screen_full_refund.test.js` (escritas, no ejecutadas)
- [x] 2.3 Prueba funcional en `posconsultoria_igtf`: «Reembolso total» sobre la orden de un producto recién cobrada
      265-1-000003 crea el reembolso 265-1-000004 (NC CBF/2026/0027); caja Bs. con $ primero y Bs. después
      (-$ 11,95 / -331,33 Bs.), caja USD con Bs. primero (262-2-000002: -332,77 Bs. / -$ 11,95, NC CUF/2026/0010) y
      EUR (265-1-000006: -10,92 € / -331,33 Bs., NC CBF/2026/0029); todos validados con el saldo en 0

## 3. Spec

- [x] 3.1 Requisitos «Consulta de pagos de la orden original en reembolsos» y «Botón de reembolso total en la
      pantalla de órdenes» con los escenarios nuevos
