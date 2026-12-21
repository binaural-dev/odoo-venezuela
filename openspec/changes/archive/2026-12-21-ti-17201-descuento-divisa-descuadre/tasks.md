## 1. l10n_ve_accountant — reparto sin condición de pago

- [x] 1.1 `models/account_move.py`: `_distribute_final_real_portion` no reparte ni marca una factura sin línea de condición de pago
- [x] 1.2 `tests/test_real_portion.py`: venta USD con 10 %, 3,33 % y 25 %; compra con la cuenta de asignación de ingresos; pedido de venta facturado desde el asistente; nota de crédito directa y reverso. Valores al centavo por línea en Bs y USD, y moneda alterna (`foreign_balance`) igual al importe en USD, antes y después de publicar
- [x] 1.3 Versión 19.0.1.0.70 en `__manifest__.py`

## 2. Verificación

- [x] 2.1 Las pruebas nuevas fallan sin el cambio (6 errores: constraint de signo y asiento no balanceado) y pasan con él (`TestRealPortion` 50/50)
- [x] 2.2 Suite de `l10n_ve_accountant` en base limpia sin demo, con maintenance-19.0 al día: 608 pruebas, 0 fallos (604 en la base sin el cambio)
