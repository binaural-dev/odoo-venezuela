## Why

El PDF «Valor del inventario a una fecha» es difícil de leer con montos grandes (ticket 16968, Contiflex): las cifras salen sin separador de miles (593961.43) y centradas, la cantidad total sale sin redondear (121859.85999999999) y la fila de totales tiene una celda de más, así que cada total queda bajo la columna siguiente y el total en USD, fuera de la tabla.

## What Changes

- Cantidades, costos y totales con el formato del idioma del usuario (593.961,43), con los widgets `float` y `monetary` de QWeb.
- Columnas de cifras alineadas a la derecha, encabezado incluido.
- Fila de totales con las mismas columnas que el encabezado, con o sin «Último costo» y «Costo total USD».
- La cantidad total la calcula `generate_report` (`total_qty`), redondeada con la precisión «Product Unit».

## Impact

- Módulo: `l10n_ve_stock` (`report/inventory_valuation_report.xml`, `wizard/stock_quantity_history.py` y sus tests).
- Usuarios: quien genera el PDF. Los costos y las cantidades por producto no cambian.
- Fuera de alcance: el costo en USD en 0 de productos sin costo alterno y los decimales de la tasa del encabezado.
