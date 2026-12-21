## 1. l10n_ve_invoice_digital — formasPago

- [x] 1.1 `_check_payments_without_entry`: pagos sin asiento bloquean con pago, diario y método de pago
- [x] 1.2 `_prepare_payments` deja de tragarse los errores (error de datos con el motivo)
- [x] 1.3 `_check_payment_forms_total`: suma en bolívares = pagado + IGTF, con margen por redondeo y diferencia de cambio; sin cruces con otras facturas
- [x] 1.4 Traducción es_VE; versión 20.0.1.0.1
- [x] 1.5 Pruebas con conciliaciones reales: pago sin asiento, suma que cuadra (total y parcial), falta un pago, IGTF y divisa, cruce con nota de crédito, `_prepare_totals` sin formas, error al armar

## 2. Ajustes de la revisión (2026-12-21)

- [x] 2.1 Un pago sin asiento que una conciliación de la factura cubre por su monto exacto no bloquea; uno «Validado» sin conciliar sí (`_get_payments_without_entry`)
- [x] 2.2 Cada pago se informa por lo aplicado a la factura más su parte del IGTF (`_get_payment_amount_for_invoice`); el mensaje de la suma ya no habla de pagos aplicados en parte
- [x] 2.3 Pruebas con pagos reales del asistente en una compañía en bolívares (`tests/test_tfhka_payment_forms.py`): reproducción, criterio de aceptación, un pago para dos facturas, cobro de más, USD con IGTF a otra tasa, USD con IGTF para dos facturas, pago sin asiento cubierto por el banco y pago «Validado» sin conciliar

## 3. Verificación

- [x] 3.1 Pruebas de `l10n_ve_invoice_digital`: pasan las 15 de la tarea; fallan solo las 8 de multimoneda que ya fallaban en 20.0. Sin los ajustes de 2.1 y 2.2 fallan las 4 que los cubren
- [ ] 3.2 Staging (paso 3 de la reproducción): con el método de Efectivo Bs. sin cuenta, la factura queda en error de datos con el mensaje del pago
- [ ] 3.3 Staging: con la cuenta configurada (tarea 90461), la factura sale con las tres formas y la suma coincide con el total
- [ ] 3.4 Staging: una factura con un pago en divisa con IGTF sigue saliendo, y una transferencia para varias facturas no detiene la cola
