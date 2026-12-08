## 1. l10n_ve_accountant — «Total USD» en asientos que no son factura

- [x] 1.1 `models/account_move.py`: `_compute_foreign_total_billed` suma `foreign_debit` de las líneas cuando el asiento no es factura; `@api.depends` incluye `move_type` y `line_ids.foreign_debit`
- [x] 1.2 `migrations/19.0.1.0.54/post-10-entries_foreign_total.py`: UPDATE por SQL de los asientos `entry` con 0, idempotente
- [x] 1.3 `tests/test_entry_foreign_total.py`: total del asiento, recálculo al editar las líneas y asiento sin líneas
- [x] 1.4 Versión 19.0.1.0.54 en `__manifest__.py`

## 2. Verificación

- [x] 2.1 `TestEntryForeignTotal`, `TestInvoiceListColumns` y `TestForeignBalance` en base limpia: 67 pruebas, 0 fallos
- [x] 2.2 Migración con rollback: un asiento de 4.000 Bs a tasa 40 con 0 queda en 100,00; una segunda corrida no cambia nada
