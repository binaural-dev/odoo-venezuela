## 1. Código

- [x] 1.1 `_paymentOriginLabel` en `payment_screen.js`: la etiqueta usa solo el `foreign_amount` del pago
- [x] 1.2 `get_payments_order_refund` en `pos_order.py`: alterno guardado o, si falta, `_amount_to_foreign` con la
      tasa de la orden; sin escribir nada
- [x] 1.3 Versión `l10n_ve_pos` 19.0.1.32.4 (la 19.0.1.32.3 la usa binaural-dev/odoo-venezuela#1692)

## 2. Pruebas

- [x] 2.1 Python `tests/test_pos_refund_payments_origin.py`: pago y vuelto de unos Bs. en 0,00, pago sin alterno,
      alterno guardado, tasa de cada orden, orden sin tasa, sin órdenes
- [x] 2.2 Hoot `_paymentOriginLabel` en `static/tests/unit/payment_screen.test.js`
- [x] 2.3 Prueba funcional en la caja Bs.: reembolso de la orden 262-1-000019, el popup muestra
      «Efectivo Bs. 3.51 Bs.F / $ 0.00»

## 3. Spec

- [x] 3.1 Requisito «Consulta de pagos de la orden original en reembolsos» con el alterno guardado o el de la tasa
      de la orden y dos escenarios nuevos
