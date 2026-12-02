## 1. Hook
- [x] 1.1 `_skip_retention_payments()` en `account.retention`, `False` por defecto.
- [x] 1.2 `action_post` no compara con el saldo de la factura las retenciones que lo usan.
- [x] 1.3 `_create_payments_from_retention_lines` y `_reconcile_all_payments` las omiten.

## 2. Pruebas y spec
- [x] 2.1 Pruebas: valor por defecto, sin el hook, sin pagos, validación del número y lote mixto.
- [x] 2.2 Requisito en la spec de `l10n_ve_payment_extension` y versión 19.0.2.2.12.
