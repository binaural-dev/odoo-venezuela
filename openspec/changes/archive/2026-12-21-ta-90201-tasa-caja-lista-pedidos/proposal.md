## Why

En Punto de venta › Pedidos no se veía con qué tasa cobró la caja cada pedido. `foreign_currency_rate` se guarda como divisa por Bs (p. ej. 0,001087), que no se parece a la tasa del día que el usuario lee en Contabilidad (919,82 Bs/$), así que no servía para revisar ni agrupar los pedidos por tasa (tarea 90201, hito «Mejoras visuales (POS V19)»).

## What Changes

- Campo `foreign_currency_inverse_rate` («Tasa») en `pos.order`: calculado y guardado, 4 decimales, con `res.currency.rate.compute_inverse_rate` de la compañía del pedido; 0 si el pedido no tiene tasa.
- Depende solo de `foreign_currency_rate`: cambiar la moneda alterna de la compañía no reescribe el histórico.
- Columna opcional en la lista de pedidos y «Agrupar por › Tasa» en la búsqueda.
- Migración `19.0.1.36.0/pre-10` que crea y llena la columna por SQL en bases existentes.
- Nombre nuevo a propósito: bases migradas de v17 pueden tener `pos_order.foreign_inverse_rate` con otro significado.

## Impact

- Módulo: `l10n_ve_pos` (`models/pos_order.py`, `views/pos_order.xml`, `migrations/19.0.1.36.0/`, `i18n/es_VE.po`, `tests/test_pos_order_inverse_rate.py`).
- Usuarios: quien revisa los pedidos del PdV.
