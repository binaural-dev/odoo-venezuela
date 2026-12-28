## Why

`type_steps` de `stock.picking.type` es un `Selection` computado y almacenado pero sin `@api.depends`: solo se calcula al crear el tipo, antes de que el almacén enlace sus tipos (`in_type_id`, `out_type_id`, etc. se escriben después de crear los tipos). En un almacén creado después de instalar la localización los tipos de operación quedan con `type_steps` NULL; en un almacén anterior a la instalación el valor es correcto. El JS de barcode (`type_steps === "pick"`, `== "out"`) y el asistente de supervisor leen ese campo guardado (tarea 89915, hito Barcode Fase 2).

## What Changes

- `l10n_ve_stock`: `_compute_type_steps` pasa a `@api.depends("warehouse_id.in_type_id", "warehouse_id.out_type_id", "warehouse_id.int_type_id", "warehouse_id.pick_type_id", "warehouse_id.pack_type_id")`. No se agrega ningún campo `store=True` nuevo: el campo ya existía y era almacenado. Los tipos qc, store, xdock y pos quedan en `False` (la selección no los contempla).
- Migración `19.0.1.0.18/post-migrate.py`: recalcula solo `type_steps` de todos los tipos (incluidos archivados) y registra en el log cuántos cambiaron. No recalcula `type_delivery_step` de ninguna transferencia.

## Impact

- Specs afectadas: `l10n_ve_stock` (requisito "Clasificación de tipos de operación por paso logístico", MODIFIED).
- Código: `l10n_ve_stock/models/stock_picking_type.py`, `l10n_ve_stock/migrations/19.0.1.0.18/post-migrate.py`, `l10n_ve_stock/tests/test_stock_picking_type.py`.
- Sin impacto contable/fiscal: `type_delivery_step` de `stock.picking` es `store=True` (depends `picking_type_id`), pero su cómputo llama a `_get_type_steps()` directamente y no lee el `type_steps` guardado, por eso no cambia ni necesita migración.
- Efecto operativo: tras la migración los tipos que estaban vacíos pasan a `in`/`out`/`int`/`pick`/`pack`. En esos almacenes cambia el comportamiento del PDA: el escaneo en PICK empieza a completar de una vez lo que falta en la línea, y los botones de bultos de packaging empiezan a aparecer en el Out.
- La versión del manifest la sube el líder al cierre (19.0.1.0.18, tras rebasar sobre 19.0 que ya estaba en 19.0.1.0.17).
