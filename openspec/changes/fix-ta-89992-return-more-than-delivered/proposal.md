## Why

Tarea 89992: en 20.0 desapareció el asistente `stock.return.picking`; la devolución se crea como un traslado nuevo y su cantidad se edita ahí, sin ningún control. Se podía devolver más de lo entregado (en 19.0 el asistente tampoco lo controlaba): el inventario recibía más de lo que había salido, y lo devuelto del traslado original (`qty_return`, del que sale `type_of_return`) superaba lo entregado.

## What Changes

- `stock.move` valida, al confirmar y al validar un movimiento de devolución, que su cantidad no supere lo entregado por el movimiento de origen menos lo que ya tomaron sus otras devoluciones (hechas o pendientes), convirtiendo la unidad de medida. El error indica cuánto queda por devolver.
- No se validan los cambios ni las devoluciones sin movimiento de origen.

## Impact

- **Módulo tocado:** `l10n_ve_stock_account` (versión 20.0.1.0.1), con la traducción del mensaje en `es_VE.po`.
- **Usuarios:** inventario, al confirmar o validar devoluciones de clientes y a proveedores.
- **Datos:** sin migración ni cambio de esquema. Las devoluciones ya hechas no se revisan; una devolución pendiente que ya exceda lo entregado se bloqueará al validarla.
