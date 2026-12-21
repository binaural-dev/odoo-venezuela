## 1. l10n_ve_accountant — reparto sin condición de pago

- [x] 1.1 `models/account_move.py`: `_distribute_final_real_portion` no reparte ni marca una factura sin línea de condición de pago
- [x] 1.2 `tests/test_real_portion.py`: venta USD con 10 %, 3,33 % y 25 %; compra con la cuenta de asignación de ingresos; pedido de venta facturado desde el asistente
- [x] 1.3 Versión 19.0.1.0.69 en `__manifest__.py`

## 2. Verificación

- [x] 2.1 Las pruebas nuevas fallan sin el cambio (5 errores) y pasan con él (`TestRealPortion` 49/49)
- [x] 2.2 Suite de `l10n_ve_accountant` en base limpia sin demo: 598 pruebas, 0 fallos (595 en la base sin el cambio)
