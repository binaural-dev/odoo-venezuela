## Why

Una factura en Bs se importó en masa con la Tasa de cambio (`invoice_currency_rate`) en 349,9272, cuando debía ser 1. Odoo divide la base de impuestos (`tax_totals`) entre esa tasa: la factura mostró una base de 1.278,01 en vez de 447.210, y la retención de IVA del cliente copió ese valor (ticket 16898).

El asistente de importación ofrece ese campo porque es editable en Python (calculado, `readonly=False`). También ofrece campos de moneda alterna que se calculan solos o que solo asigna el código. Importados, contradicen los montos nativos o congelan su recálculo: por ejemplo, una línea con `foreign_price` 999 dejaba la base alterna en $999 en vez de $1.278,01.

En la localización, la tasa de una factura siempre debe ser una tasa BCV registrada en la fecha, nunca un valor manual.

## What Changes

- `account.move._load_records` (`models/account_move_import.py`), solo cuando la carga viene del asistente (`import_file`):
  - una celda de tasa vacía se toma como «sin valor» y se calcula la tasa registrada;
  - si la factura está en la moneda de la compañía, la tasa debe ser 1;
  - si está en otra moneda, la tasa y su inversa deben coincidir con las registradas en la fecha de la factura (precisión «Tasa»), así la comparación es exacta tanto en una compañía en Bs como en una en USD;
  - debe haber tasa registrada en esa fecha para la moneda de la factura y para la moneda alterna de la compañía;
  - cualquier falla **bloquea la importación**, en «Probar» y en «Importar», e indica la fila de cada factura con problema.
- `base_import.import.get_fields_tree` (`models/base_import_import.py`): para `account.move` y `account.move.line` deja de ofrecer:
  - los `foreign_*`, salvo `foreign_debit_adjustment` y `foreign_credit_adjustment`;
  - `manually_set_rate`, `last_foreign_rate` y `not_foreign_recalculate`;
  - los `l10n_ve_exchange_foreign_*`.
- `base_import` se agrega a los `depends`. Versión 19.0.1.0.62. Tres textos nuevos traducidos en `es_VE.po`.

## Impact

- **Specs afectadas**: `l10n_ve_accountant` (importación de facturas).
- **Código**: `l10n_ve_accountant/models/account_move_import.py`, `l10n_ve_accountant/models/base_import_import.py`.
- **Qué ve el usuario**: un aviso en el asistente de importación cuando la tasa no corresponde o falta la tasa del día. Una columna de moneda alterna calculada queda sin campo asociado.
- **Lo que no cambia**: `load()` fuera del asistente (código, pruebas, migraciones) y la creación de facturas desde el formulario.
- **Pendiente**: el asistente todavía ofrece otros campos que el formulario no deja editar (ver el análisis adjunto al ticket). Se propone una tarea aparte.

## References

- Ticket: https://www.binauraldev.com/odoo/helpdesk/89/tickets/16898
