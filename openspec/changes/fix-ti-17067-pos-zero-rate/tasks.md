## 1. Correccion

- [x] 1.1 Exportar `foreign_currency_rate` siempre en Bs/USD y reubicar la inversa de borradores antiguos (`l10n_ve_pos/static/src/overrides/models/orderline_model.js`)
- [x] 1.2 `get_conversion_rate()` nunca devuelve 0 (`l10n_ve_pos/static/src/overrides/models/order_model.js`)
- [x] 1.3 Reconstruir la tasa en 0 en orden, pago y factura (`l10n_ve_pos/models/pos_order.py`)

## 2. Tests

- [x] 2.1 Reconstruccion en servidor: orden, pagos, factura, ordenes historicas y sin tasa (`l10n_ve_pos/tests/test_pos_line_export_inverse_rate.py`)
- [x] 2.2 La parte JS se valida con la reproduccion manual (recargar el POS con la orden abierta); `l10n_ve_pos` no tiene pruebas JS

## 3. Version y spec

- [x] 3.1 Subir la version del modulo a `17.0.0.2.3` (`l10n_ve_pos/__manifest__.py`)
- [x] 3.2 Escribir proposal, spec y tasks (`openspec/changes/fix-ti-17067-pos-zero-rate/`)

## 4. Pendientes

- [ ] 4.1 Archivar el change al mergear: mover a `openspec/specs/l10n_ve_pos/spec.md`
- [ ] 4.2 Correccion de datos de las ordenes y facturas ya guardadas con tasa 0 (fuera de este PR)
