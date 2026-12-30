## 1. Corrección

- [x] 1.1 Filtrar por almacén (`qty_available != 0`, incluyendo ubicaciones hijas vía el core) en `open_at_date` y `generate_report`, `l10n_ve_stock/wizard/stock_quantity_history.py`.
- [x] 1.2 Quitar el `groups="base.group_no_one"` del botón «Confirmar», `l10n_ve_stock/wizard/stock_quantity_history.xml`.
- [x] 1.3 Cambiar la comparación `qty_available == 0` por `float_is_zero` con la precisión de cada producto.

## 2. Pruebas

- [x] 2.1 Cobertura del filtro por almacén (cero, negativo, sin almacén), `l10n_ve_stock/tests/test_stock_quantity_history.py`.
- [x] 2.2 Test de ubicaciones hijas del almacén, en pantalla y PDF.

## 3. Spec

- [x] 3.1 Actualizar `openspec/specs/l10n_ve_stock/spec.md` con el nuevo comportamiento del filtro por almacén y del botón «Confirmar».
