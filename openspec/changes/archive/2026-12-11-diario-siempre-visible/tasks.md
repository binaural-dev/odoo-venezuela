## 1. l10n_ve_accountant — el diario de la factura se muestra siempre

- [x] 1.1 `models/account_move.py`: `_compute_show_journal` deja `show_journal` siempre verdadero
- [x] 1.2 `tests/test_show_journal_always.py`: factura nueva y factura guardada con un solo diario, sobre `TransactionCase` con compañía propia
- [x] 1.3 Versión 19.0.1.0.61 en `__manifest__.py`

## 2. Verificación

- [x] 2.1 `TestShowJournalAlways`: 2 pruebas, 0 fallos; la de factura guardada falla sin el cambio
