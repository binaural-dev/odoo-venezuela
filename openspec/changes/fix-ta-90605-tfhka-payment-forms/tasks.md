## 1. l10n_ve_invoice_digital — formasPago

- [x] 1.1 `_check_payments_without_entry`: pagos sin asiento bloquean con pago, diario y método de pago
- [x] 1.2 `_prepare_payments` deja de tragarse los errores (error de datos con el motivo)
- [x] 1.3 `_check_payment_forms_total`: suma en bolívares = pagado + IGTF, con margen por redondeo y diferencia de cambio; sin cruces con otras facturas
- [x] 1.4 Traducción es_VE; versión 20.0.1.0.1
- [x] 1.5 Pruebas con conciliaciones reales: pago sin asiento, suma que cuadra (total y parcial), falta un pago, IGTF y divisa, cruce con nota de crédito, `_prepare_totals` sin formas, error al armar

## 2. Verificación

- [x] 2.1 Correr las pruebas de `l10n_ve_invoice_digital` (pasan las 7 nuevas; fallan solo las 8 de multimoneda que ya fallaban en 20.0)
- [ ] 2.2 Staging (paso 3 de la reproducción): con el método de Efectivo Bs. sin cuenta, la factura queda en error de datos con el mensaje del pago
- [ ] 2.3 Staging: con la cuenta configurada (tarea 90461), la factura sale con las tres formas y la suma coincide con el total
- [ ] 2.4 Staging: una factura con un pago en divisa con IGTF sigue saliendo
