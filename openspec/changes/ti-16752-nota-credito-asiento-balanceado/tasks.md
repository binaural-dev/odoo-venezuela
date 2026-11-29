## 1. l10n_ve_accountant — reversión sin doble reparto

- [x] 1.1 `models/account_move.py`: `_reverse_moves` crea con `skip_real_portion_distribution` y `_distribute_final_real_portion` lo respeta; se quita el umbral por monto
- [x] 1.2 `tests/test_reversal_payment_term_balance.py`: venta/compra × USD/EUR/moneda de la compañía × 1, 2, 3 cuotas y fijo + porcentajes; fecha distinta; asistente; redondeo en USD absorbido fuera de la reversión
- [x] 1.3 Versión 19.0.1.0.50 en `__manifest__.py`

## 2. Verificación

- [x] 2.1 Suite de `l10n_ve_accountant` en base limpia: 521 pruebas, 0 fallos (sin el fix, las pruebas de reversión fallan)
