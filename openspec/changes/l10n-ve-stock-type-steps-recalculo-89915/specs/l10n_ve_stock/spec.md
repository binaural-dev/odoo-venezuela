## MODIFIED Requirements

### Requirement: Clasificación de tipos de operación por paso logístico

El campo almacenado `type_steps` de `stock.picking.type` DEBE (MUST) computarse comparando el tipo de operación contra los tipos del almacén (`in_type_id`, `out_type_id`, `int_type_id`, `pick_type_id`, `pack_type_id`) con valores `in`/`out`/`int`/`pick`/`pack`, y el campo almacenado `type_delivery_step` de `stock.picking` DEBE (MUST) derivarse del tipo de operación del traslado. Estos campos los consume `l10n_ve_stock_account` para el flujo de guías de despacho. El cómputo de `type_steps` DEBE (MUST) declarar como dependencias `warehouse_id.in_type_id`, `warehouse_id.out_type_id`, `warehouse_id.int_type_id`, `warehouse_id.pick_type_id` y `warehouse_id.pack_type_id`, de modo que se recalcule cuando el almacén enlaza sus tipos tras crearlos. Los tipos que no son in/out/int/pick/pack (control de calidad, almacenamiento, cross dock, PoS) DEBEN (MUST) quedar con `type_steps` vacío. La migración 19.0.1.0.14 DEBE (MUST) recalcular solo `type_steps` de todos los tipos (incluidos archivados) y registrar cuántos cambiaron, sin recalcular `type_delivery_step` de ninguna transferencia.

#### Scenario: Tipo de operación de salida

- **WHEN** un tipo de operación es el `out_type_id` de su almacén
- **THEN** su `type_steps` es `out` y los traslados de ese tipo tienen `type_delivery_step` igual a `out`

#### Scenario: Almacén creado después de instalar la localización

- **WHEN** se crea un almacén nuevo con entrega en 3 pasos (`pick_pack_ship`)
- **THEN** `in_type_id`, `out_type_id`, `int_type_id`, `pick_type_id` y `pack_type_id` tienen `type_steps` `in`, `out`, `int`, `pick` y `pack` respectivamente, y los tipos qc, store, xdock y pos tienen `type_steps` vacío

#### Scenario: Migración sobre tipos con type_steps vacío

- **WHEN** se actualiza el módulo a 19.0.1.0.14 y existen tipos de almacenes creados antes del arreglo con `type_steps` NULL
- **THEN** esos tipos quedan con su valor correcto, el log indica cuántos tipos cambiaron y el `type_delivery_step` de las transferencias existentes no cambia

#### Scenario: Efecto operativo en el PDA

- **WHEN** un tipo que tenía `type_steps` vacío pasa a `pick` o `out` por la migración
- **THEN** en ese almacén el escaneo en PICK completa de una vez lo que falta en la línea y los botones de bultos de packaging aparecen en el Out
