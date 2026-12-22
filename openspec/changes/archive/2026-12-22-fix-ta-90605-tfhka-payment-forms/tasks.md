## 1. l10n_ve_invoice_digital — formasPago

- [x] 1.1 `_check_payments_without_entry`: pagos sin asiento bloquean con pago, diario y método de pago
- [x] 1.2 `_prepare_payments` deja de tragarse los errores (error de datos con el motivo)
- [x] 1.3 `_check_payment_forms_total`: suma en bolívares = pagado + IGTF, con margen por redondeo y diferencia de cambio; sin cruces con otras facturas
- [x] 1.4 Traducción es_VE; versión 20.0.1.0.3
- [x] 1.5 Pruebas con conciliaciones reales: pago sin asiento, suma que cuadra (total y parcial), falta un pago, IGTF y divisa, cruce con nota de crédito, `_prepare_totals` sin formas, error al armar

## 2. Ajustes de la revisión (2026-12-21)

- [x] 2.1 Un pago sin asiento que una conciliación de la factura cubre por su monto exacto no bloquea; uno «Validado» sin conciliar sí (`_get_payments_without_entry`)
- [x] 2.2 Cada pago se informa por lo aplicado a la factura más su parte del IGTF (`_get_payment_amount_for_invoice`); el mensaje de la suma ya no habla de pagos aplicados en parte
- [x] 2.3 Pruebas con pagos reales del asistente en una compañía en bolívares (`tests/test_tfhka_payment_forms.py`): reproducción, criterio de aceptación, un pago para dos facturas, cobro de más, USD con IGTF a otra tasa, USD con IGTF para dos facturas, pago sin asiento cubierto por el banco y pago «Validado» sin conciliar

## 3. Pagos en divisa con IGTF a tasas reales (2026-12-22)

- [x] 3.1 El IGTF sale del asiento y se reparte entre lo aplicado a facturas (`_get_igtf_lines`, `_get_igtf_share`); lo llevado a otra cuenta no se informa (`_get_payment_net_ratio`)
- [x] 3.2 El anticipo cruzado informa su IGTF (`_build_payment_info_from_move`)
- [x] 3.3 Margen: redondeo del IGTF en la moneda del pago, IGTF de la diferencia de cambio y diferencia que quedó dentro del asiento del pago (`_get_exchange_inside_payment`)
- [x] 3.4 Pruebas con el asistente y tasas reales (`tests/test_tfhka_payment_forms_igtf.py`): sin 3.1 a 3.3 fallan 7 de las 9; dos comprueban que un pago que falta y una tasa equivocada siguen bloqueando

## 4. Verificación

- [x] 4.1 Pruebas de `l10n_ve_invoice_digital`: pasan las 24 de la tarea; fallan solo las 8 de multimoneda que ya fallaban en 20.0. Sin los ajustes de 2.1 y 2.2 fallan las 4 que los cubren
- [x] 4.2 Staging (paso 3 de la reproducción): con el método de Efectivo Bs. sin cuenta, la factura queda en error de datos con el mensaje del pago. Validado por Anderson el 22/12 con la 00-00003173 y «Mostrar cuadro de pago» activo: se bloqueó antes de enviar, con el pago PAY00023 y su diario en el mensaje
- [x] 4.3 Staging: la factura sale con las tres formas y la suma coincide con el total. Validado por Anderson el 22/12 con la misma 00-00003173: anuló el pago en efectivo, lo registró por Banesco y TFHKA la aceptó con tres formas que suman 116. No se probó Efectivo Bs. con la cuenta configurada (tarea 90461); ese caso lo cubre la prueba automática de aceptación
- [ ] 4.4 Staging: una factura con un pago en divisa con IGTF sigue saliendo, y una transferencia para varias facturas no detiene la cola. No consta validación en staging: lo cubren las pruebas automáticas de `tests/test_tfhka_payment_forms.py` (USD con IGTF para una y dos facturas, y un pago para dos facturas) y de `tests/test_tfhka_payment_forms_igtf.py`
