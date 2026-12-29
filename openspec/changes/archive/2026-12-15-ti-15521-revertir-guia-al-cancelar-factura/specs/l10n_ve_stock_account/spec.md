## MODIFIED Requirements

### Requirement: Estado de facturación de la guía

El campo `state_guide_dispatch` de `stock.picking` DEBE (MUST) iniciar en `to_invoice`, pasar a `invoiced` cuando se genera una factura o nota desde el traslado (`create_invoice`, `create_bill`, `create_customer_credit`, `create_vendor_credit`, `create_multi_invoice`), y pasar a `emited` al validar un traslado interno con razón `transfer` (traslado entre almacenes) en `button_validate`, escribiéndolo antes de delegar en `super()`, es decir sin exigir que la validación llegue a completarse. La opción `invoiced_partial` ("Partially Invoiced") DEBE (MUST) asignarse solo al revertir una factura de la guía (cancelarla o eliminarla) cuando la guía conserva otra factura de cliente activa creada desde ella; ningún flujo de creación la asigna.

#### Scenario: Facturación de la guía

- **WHEN** se crea la factura desde un traslado de salida
- **THEN** su `state_guide_dispatch` cambia a `invoiced`

#### Scenario: Traslado entre almacenes

- **WHEN** se valida un traslado interno con razón traslado entre almacenes
- **THEN** su `state_guide_dispatch` cambia a `emited` antes de ejecutarse la validación estándar

#### Scenario: Facturación parcial

- **WHEN** solo se factura parte de las cantidades de una guía
- **THEN** el estado no pasa a `invoiced_partial`: queda en `invoiced` porque ningún método de creación asigna ese valor

#### Scenario: Se cancela una de dos facturas activas de la guía

- **WHEN** la guía tiene dos facturas de cliente activas creadas desde ella y se cancela una
- **THEN** su `state_guide_dispatch` pasa a `invoiced_partial`

### Requirement: Factura de cliente desde el traslado de salida

El método `create_invoice` DEBE (MUST) crear, para traslados de salida, una factura `out_invoice` en el diario de clientes configurado en la compañía (`customer_journal_id`, con error si falta), con líneas construidas desde los movimientos (`_get_invoice_lines_for_invoice`): precio e impuestos de la línea de venta si existe (cantidad = `qty_delivered`), o precio de lista e impuesto de venta de la compañía en su defecto, exigiendo cuenta de ingreso en el producto o su categoría; la factura queda vinculada por `transfer_ids`/`picking_ids` con `from_picking = True`, hereda la lista de precios de la venta, y la orden de venta se marca facturada. El método DEBE (MUST) retornar dentro del propio bucle de traslados, por lo que sobre un recordset de varios traslados solo factura el primero, aunque el `transfer_ids` de la factura creada apunte a todos los traslados de `self`; si el primer traslado no es de salida devuelve un `account.move` vacío. `_update_order_sale_invoiced` DEBE (MUST) además incrementar el `qty_invoiced` de cada línea de la orden solo con lo que entregó ese traslado (movimientos `done` del traslado vinculados a la línea, convertidos a la unidad de la línea), no con el `qty_delivered` de toda la orden. La cantidad de cada línea de la factura sigue tomándose de `qty_delivered` de la línea de venta, es decir lo entregado en toda la orden.

#### Scenario: Guía con orden de venta

- **WHEN** se crea la factura desde una guía de despacho originada en una venta
- **THEN** las líneas usan el precio e impuestos de la línea de venta y la orden queda con `invoice_status = invoiced`

#### Scenario: Varios traslados en el recordset

- **WHEN** se invoca `create_invoice` sobre dos o más traslados de salida
- **THEN** se crea una sola factura, la del primer traslado, y los demás quedan sin facturar aunque figuren en `transfer_ids`

#### Scenario: Diario no configurado

- **WHEN** la compañía no tiene `customer_journal_id`
- **THEN** se lanza un error pidiendo configurar el diario en ajustes

#### Scenario: Producto sin cuenta de ingreso

- **WHEN** un producto del traslado no tiene cuenta de ingreso ni en el producto ni en su categoría
- **THEN** se lanza un error nombrando el producto

#### Scenario: Orden entregada en dos guías

- **GIVEN** una orden de 22 unidades entregada en una guía de 10 y otra de 12
- **WHEN** se factura cada guía con `create_invoice`
- **THEN** el `qty_invoiced` de la línea pasa a 10 y luego a 22

## ADDED Requirements

### Requirement: Reversión al cancelar o eliminar la factura de la guía

Al cancelar (`button_cancel`) o eliminar (`unlink`) una factura de cliente creada desde la guía (`from_picking = True` y `move_type = out_invoice`) que no estaba cancelada, el sistema DEBE (MUST), por cada traslado de `transfer_ids`, devolver `state_guide_dispatch` a `to_invoice`, o a `invoiced_partial` si el traslado conserva otra factura de ese tipo activa, y restar del `qty_invoiced` de las líneas de la orden la cantidad que facturó esa factura, acotada a lo que entregó el traslado y no cubre otra factura activa. Las demás guías de la orden NO DEBEN (MUST NOT) verse afectadas. Las facturas sin `from_picking` (como las de `action_create_multi_invoice_for_multi_transfer`), las de proveedor y las notas de crédito NO DEBEN (MUST NOT) revertir nada. `invoice_count` del traslado NO DEBE (MUST NOT) contar facturas canceladas.

#### Scenario: Cancelar la factura de la guía

- **WHEN** se cancela la única factura creada desde la guía, publicada o en borrador
- **THEN** la guía vuelve a `to_invoice`, el `qty_invoiced` de la orden baja a 0 y se puede volver a facturar la guía

#### Scenario: Eliminar una factura ya cancelada

- **WHEN** se elimina una factura de la guía que ya estaba cancelada
- **THEN** no se resta de nuevo `qty_invoiced`

#### Scenario: Orden entregada en dos guías

- **GIVEN** una orden de 22 unidades entregada en dos guías (10 y 12), cada una con su factura publicada
- **WHEN** se cancela la factura de la guía de 10
- **THEN** el `qty_invoiced` queda en 12, esa guía vuelve a `to_invoice` y la otra sigue en `invoiced`

#### Scenario: Factura o nota de crédito que no se creó desde la guía

- **WHEN** se cancela una factura vinculada a la guía sin `from_picking`, o una nota de crédito que heredó el vínculo
- **THEN** la guía y el `qty_invoiced` de la orden no cambian

### Requirement: Pasar a borrador una factura cancelada de la guía

Al pasar a borrador (`button_draft`) una factura cancelada creada desde la guía, el sistema DEBE (MUST) volver a marcar la guía como `invoiced` y sumar de nuevo su entrega al `qty_invoiced` de la orden. Si la guía ya tiene otra factura de cliente activa creada desde ella, o si se pasan a borrador a la vez varias facturas canceladas de la misma guía, el sistema DEBE (MUST) bloquear la operación con un error, para que no queden dos facturas activas sobre la misma guía.

#### Scenario: Cancelar, pasar a borrador y publicar

- **WHEN** se cancela la factura de la guía, se pasa a borrador y se publica
- **THEN** la guía queda en `invoiced` y el `qty_invoiced` de la orden no se duplica

#### Scenario: La guía ya se refacturó

- **GIVEN** la factura A de una guía cancelada y la guía refacturada con la factura B
- **WHEN** se intenta pasar A a borrador
- **THEN** se muestra un error, A sigue cancelada y el `qty_invoiced` no cambia
