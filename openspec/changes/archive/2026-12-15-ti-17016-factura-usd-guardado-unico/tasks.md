## 1. l10n_ve_accountant — reparto de la porción real con el asiento completo

- [x] 1.1 `models/account_move.py`: `_sync_dynamic_lines` marca las facturas en `_dynamic_lines_in_progress` antes del `yield`
- [x] 1.2 `models/account_move_line.py`: `_apply_product_real_portion` no actúa mientras corre el sync de su factura
- [x] 1.3 Versión 19.0.1.0.63

## 2. Verificación

- [x] 2.1 `tests/test_usd_bill_single_save.py` (con `Form`): 3 pruebas; 2 fallan sin el cambio con la restricción del ticket
- [x] 2.2 Suite completa de `l10n_ve_accountant`: 559/559
- [x] 2.3 `l10n_ve_invoice`, `l10n_ve_payment_extension`, `l10n_ve_donation` y `l10n_ve_deductible`: mismos resultados con y sin el cambio
