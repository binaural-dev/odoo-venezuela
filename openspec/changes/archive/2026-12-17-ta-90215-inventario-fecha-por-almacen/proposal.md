## Why

En «Inventario a la fecha» (`stock.quantity.history` extendido en `l10n_ve_stock`), elegir un almacén no filtraba nada: el botón «Confirmar» estaba escondido tras `base.group_no_one`, `open_at_date()` le pasaba al núcleo el recordset de `warehouse_search_id` en vez de su id (el núcleo nunca resolvía la ubicación), y ni la pantalla ni el PDF acotaban los productos a ese almacén — siempre traían todo el catálogo almacenable de la compañía, con todas las cantidades en cero.

## What Changes

- Con almacén elegido, la pantalla y el PDF acotan a `qty_available != 0` en esa ubicación (que incluye sus ubicaciones hijas, vía el core), dejando visibles los negativos para detectar descuadres.
- Sin almacén, el comportamiento no cambia; `except_products_at_zero` sigue excluyendo solo los productos en cero exacto (ahora con `float_is_zero` y la precisión de cada producto, en vez de `== 0`).
- El botón «Confirmar» ya no requiere modo desarrollador.
- Test que fija que el almacén incluye sus ubicaciones hijas (ej. PL/Stock trae también PL/Stock/MP, PT, ME).

## Impact

- Módulo: `l10n_ve_stock` (`wizard/stock_quantity_history.py`, su vista y sus tests).
- Usuarios: quien genera el reporte de inventario valorizado filtrando por almacén.
