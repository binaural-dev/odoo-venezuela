## 1. l10n_ve_accountant — validación de la tasa al importar facturas

- [x] 1.1 `models/account_move_import.py`: `_load_records` valida la tasa de cada factura importada desde el asistente y bloquea la importación
- [x] 1.2 Celda de tasa vacía = tasa registrada; moneda de la compañía = 1; otra moneda = tasa registrada en la fecha de la factura
- [x] 1.3 Exigir tasa registrada en la fecha para la moneda de la factura y para la moneda alterna
- [x] 1.4 Con varias facturas, el aviso indica la fila de cada una con problema (reintento uno por uno de `load()`)
- [x] 1.5 Textos traducidos en `i18n/es_VE.po`

## 2. l10n_ve_accountant — campos alternos fuera del asistente

- [x] 2.1 `models/base_import_import.py`: `get_fields_tree` oculta `foreign_*` (salvo ajustes), `manually_set_rate`, `last_foreign_rate`, `not_foreign_recalculate` y `l10n_ve_exchange_foreign_*` en facturas y líneas
- [x] 2.2 `base_import` en `depends`; versión 19.0.1.0.62

## 3. Verificación

- [x] 3.1 `tests/test_import_invoice_currency_rate.py`: 16 pruebas; 8 fallan sin el cambio
- [x] 3.2 Suite completa de `l10n_ve_accountant` en base limpia: 551/551
- [x] 3.3 Factura importada idéntica, apunte por apunte, a la misma factura creada con el formulario (VEF y USD, borrador y publicada)
