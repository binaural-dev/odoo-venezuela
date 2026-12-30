## 1. Correccion

- [x] 1.1 Exportar `foreign_inverse_rate` por linea desde el servidor (`l10n_ve_pos/models/pos_order.py`)
- [x] 1.2 Guardar y restaurar `foreign_inverse_rate` en la linea del POS y usarla en `get_rate()` (`l10n_ve_pos/static/src/overrides/models/orderline_model.js`)
- [x] 1.3 Pasar la tasa inversa en reembolsos (`l10n_ve_pos/static/src/overrides/models/order_model.js`, `l10n_ve_pos/static/src/overrides/screens/ticket_screen/ticket_screen.js`)

## 2. Tests

- [x] 2.1 Regresion de la exportacion de la linea y caso de tasa inversa en 0 (`l10n_ve_pos/tests/test_pos_line_export_inverse_rate.py`)
- [x] 2.2 `l10n_ve_pos` no tiene pruebas JS: `get_rate()` y `set_unit_price` se validan con la reproduccion manual del ticket (borrador, recargar, editar precio)

## 3. Version y spec

- [x] 3.1 Subir la version del modulo a `17.0.0.2.2` (`l10n_ve_pos/__manifest__.py`)
- [x] 3.2 Escribir proposal, spec y tasks (`openspec/changes/fix-ti-17066-pos-inverse-rate/`)

## 4. Pendientes

- [ ] 4.1 Archivar el change al mergear: mover a `openspec/specs/l10n_ve_pos/spec.md`
- [ ] 4.2 Correccion de datos de las lineas ya infladas (fuera de este PR)
