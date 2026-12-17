## 1. Devolución limitada a lo entregado

- [x] 1.1 Validar la cantidad de la devolución al confirmar y al validar el movimiento (`l10n_ve_stock_account/models/stock_move.py`, `_check_returned_quantity`)
- [x] 1.2 Traducción del mensaje (`l10n_ve_stock_account/i18n/es_VE.po`) y versión 20.0.1.0.1 (`l10n_ve_stock_account/__manifest__.py`)
- [x] 1.3 Pruebas: exceso, cantidad hecha sobre la demanda, devoluciones parciales y pendientes, devolución a proveedor, unidades de medida, cambios y devoluciones sin origen (`l10n_ve_stock_account/tests/test_return_quantity.py`)
- [x] 1.4 Requisito en la spec de cambios (`openspec/changes/fix-ta-89992-return-more-than-delivered/specs/l10n_ve_stock_account/spec.md`)
