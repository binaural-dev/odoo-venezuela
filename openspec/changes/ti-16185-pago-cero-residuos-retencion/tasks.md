## 1. l10n_ve_accountant — pago cero que salda una diferencia (ticket 16185)

- [x] 1.1 `wizard/account_payment_register.py`: `action_create_payments` admite importe cero con diferencia completa («reconcile», diferencia ≠ 0, sin borradores)
- [x] 1.2 `models/account_payment.py`: `_l10n_ve_has_writeoff_lines()` y excepción en `action_post`
- [x] 1.3 `tests/test_payment_zero_amount.py`: `TestPaymentRegisterZeroAmountWriteoff` (salda con diferencia; «Mantener abierto» sigue bloqueado)
- [x] 1.4 Versión 19.0.1.1.5 en `__manifest__.py`

## 2. Verificación

- [x] 2.1 BD local maxcam (transacción revertida): B00062152, residual 0,01 USD, diario «M- DIFERENCIAS EN PAGO COBRANZA», cuenta 7211007: pago confirmado y factura pagada
- [x] 2.2 Tests `l10n_ve_accountant_payment_zero` y `l10n_ve_accountant_payment_future_date` en base limpia
- [x] 2.3 Suites completas de `l10n_ve_accountant` (511) y `maxcam_payment_split_rate_amount` (119): 17 fallos y 9 errores que ya existían (los mismos sin el cambio)
- [x] 2.4 Cobertura en BD de MAXCAM: de 165 residuos, la acción de servidor cierra 63 y el pago manual 98 de las 102 restantes (4 requieren el diario operativo)
- [ ] 2.5 Revisión y OK de Producto
