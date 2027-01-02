# l10n_ve_stock_account

## Purpose

Conecta el inventario con la facturación venezolana: guías de despacho con numeración propia y razones de traslado, generación de facturas/notas desde traslados (manual, masiva y por cron), flujo de consignación con almacén y ubicaciones por cliente, donaciones y alerta de guías no facturadas. Extiende `stock.picking`, `stock.move`, `stock.move.line`, `stock.warehouse`, `stock.location`, `sale.order`, `sale.order.line`, `account.move`, `account.move.line`, `res.partner`, `res.company` y `res.config.settings`, y define el modelo `transfer.reason` y los wizards `picking.invoice.wizard` y `stock.picking.self.consumption.wizard`. Depende de `l10n_ve_stock` (usa `type_delivery_step`), `l10n_ve_invoice`, `l10n_ve_accountant` (usa `taxpayer_type`), `l10n_ve_sale`, `l10n_ve_donation` y `sale_stock`.

## Requirements

### Requirement: Catálogo de razones de traslado de solo lectura

El sistema DEBE (MUST) proveer el modelo `transfer.reason` con las razones cargadas por data (`donation`, `sale`, `transfer`, `export`, `self_consumption`, `consignment`, `repair_improvement`, `external_storage`, `other_causes`), con campos `name`, `code` y `active` de solo lectura y ACL de usuarios internos limitada a lectura (sin crear, escribir ni eliminar).

#### Scenario: Usuario interno intenta modificar una razón

- **WHEN** un usuario del grupo `base.group_user` intenta crear o editar un registro de `transfer.reason`
- **THEN** el sistema niega la operación por falta de permisos

### Requirement: Razones de traslado permitidas según la operación

El campo `allowed_reason_ids` de `stock.picking` (`_compute_allowed_reason_ids`) DEBE (MUST) limitar las razones seleccionables según la operación: salida con venta ofrece `sale` (asignada por defecto solo si el traslado aún no tiene razón) y `export`, o solo `self_consumption` si es donación; una salida del punto de venta (con `pos_order_id` o `pos_session_id`, campos que solo se leen si `point_of_sale` está instalado, vía `_is_point_of_sale_picking`) se trata como salida con venta aunque no tenga `sale_id`, y como el punto de venta asigna esos campos después de crear el traslado, el cómputo depende de ellos cuando existen; salida sin venta ofrece `self_consumption`, `other_causes`, `repair_improvement` y `external_storage`; interno ofrece `consignment`, `transfer` y `other_causes`, forzando `consignment` y `is_consignment_readonly` cuando el almacén del destino es de consignación; si el destino no es de consignación y el traslado no tiene una razón permitida, se asigna la razón interna por defecto de la compañía (`internal_transfer_reason_id`) o, si no hay, `transfer`, nunca `consignment` por posición. Un traslado con `is_return` DEBE (MUST) tener siempre `other_causes` entre las razones permitidas cuando la lista no está vacía (no se fuerza: el usuario puede cambiar el motivo y la razón elegida se conserva); el cómputo depende también de `is_return`. Si la razón asignada no está entre las permitidas, se reemplaza por la primera permitida. Cuando no se calculó ninguna razón permitida —caso de las entradas (`incoming`) y de cualquier otro código de operación— el campo DEBE (MUST) quedar con TODAS las razones del catálogo, no vacío.

#### Scenario: Despacho de una venta

- **WHEN** un traslado de salida proviene de una orden de venta y no es donación
- **THEN** las razones disponibles son venta y exportación, con venta asignada por defecto

#### Scenario: Venta del punto de venta

- **WHEN** un traslado de salida proviene de una orden o sesión del punto de venta, sin orden de venta
- **THEN** las razones disponibles son venta y exportación, y una razón de autoconsumo se reemplaza por venta

#### Scenario: Traslado interno hacia almacén de consignación

- **WHEN** el destino de un traslado interno pertenece al almacén de consignación
- **THEN** la razón se fija en consignación y queda de solo lectura

#### Scenario: Traslado interno sin razón ni razón por defecto en la compañía

- **WHEN** un traslado interno, creado a mano o como paso 2 o 3 de una recepción, no tiene razón, la compañía no tiene razón interna por defecto y el destino no es de consignación
- **THEN** la razón queda en traslado entre almacenes (`transfer`) y el traslado no se marca como consignación

#### Scenario: Devolución a proveedor

- **WHEN** el traslado de salida es una devolución (`is_return`)
- **THEN** `allowed_reason_ids` incluye `other_causes` además de las razones de una salida sin venta, y el motivo elegido por el usuario (p. ej. autoconsumo) se conserva

#### Scenario: Recepción de mercancía

- **WHEN** el traslado es de entrada (`incoming`)
- **THEN** `allowed_reason_ids` contiene las nueve razones del catálogo, sin restricción alguna

### Requirement: Razón de traslado obligatoria en internos

La constraint `_check_transfer_reason_required` DEBE (MUST) impedir guardar un traslado con `operation_code` interno sin `transfer_reason_id`.

#### Scenario: Interno sin razón

- **WHEN** se guarda un traslado interno sin razón de traslado
- **THEN** se lanza un error de validación

### Requirement: Determinación de guía de despacho

El campo `is_dispatch_guide` de `stock.picking` (`_compute_is_dispatch_guide`) DEBE (MUST) quedar en `False` cuando el documento de la venta es `invoice`, en `True` cuando es `dispatch_guide`, y en `True` cuando la razón de traslado es consignación u otras causas, salvo en las devoluciones (`is_return`), a proveedor o de cliente, que NO DEBEN (MUST NOT) ser guía de despacho ni consumir número `GUIDE` —se validan sin guía—, aunque lleven «Otras causas»; fuera de las devoluciones, «Otras causas» sí es guía. Además, al seleccionar la razón `self_consumption` el flag DEBE (MUST) apagarse (`_compute_show_other_causes_transfer_reason`).

#### Scenario: Venta con documento guía de despacho

- **WHEN** el traslado proviene de una venta con `document = dispatch_guide`
- **THEN** `is_dispatch_guide` queda en `True`

#### Scenario: Razón de autoconsumo

- **WHEN** se asigna la razón con código `self_consumption`
- **THEN** `is_dispatch_guide` queda en `False`

#### Scenario: Devolución de cliente con Otras causas

- **WHEN** una devolución de cliente (entrada) toma el motivo `other_causes`
- **THEN** `is_dispatch_guide` queda en `False` y no se consume `guide_number`

#### Scenario: Devolución a proveedor con Otras causas

- **WHEN** una devolución a proveedor (salida) toma el motivo `other_causes`
- **THEN** `is_dispatch_guide` queda en `False` y no se consume `guide_number`

### Requirement: Motivo Otras causas en la guía impresa

La guía de despacho impresa (`report/dispatch_guide_template.xml`) DEBE (MUST), cuando `transfer_reason_id.code` es `other_causes` y `other_causes_transfer_reason` tiene texto, imprimir el nombre del motivo seguido de `: <texto>` (p. ej. «Otras causas: Devolución»); con cualquier otro motivo, o sin texto, imprime solo el nombre.

#### Scenario: Guía de una devolución

- **WHEN** se imprime la guía de una devolución a proveedor con motivo «Otras causas» y texto «Devolución»
- **THEN** el Motivo de traslado dice «Otras causas: Devolución»

#### Scenario: Guía con otro motivo

- **WHEN** se imprime la guía con un motivo distinto de `other_causes`
- **THEN** el Motivo de traslado muestra solo el nombre del motivo

### Requirement: Aviso del número de guía

El aviso «se generará el número de secuencia de la guía de despacho» DEBE (MUST) verse solo cuando el traslado es guía de despacho (`is_dispatch_guide`) y no está hecho ni cancelado; NO DEBE (MUST NOT) verse en recepciones ni en devoluciones. Se muestra como banner del formulario (el `confirm` fijo de los botones de validar de `l10n_ve_stock` se quita porque no puede ser condicional).

### Requirement: Etiqueta de la guía de una devolución a proveedor

La guía impresa de una devolución a proveedor (`is_return` y `operation_code = outgoing`) DEBE (MUST) rotular al tercero como «Proveedor:»; en cualquier otra guía, «Cliente:».

### Requirement: Numeración de la guía de despacho por secuencia

Al completar un traslado (`_action_done`), los pickings con `dispatch_guide_controls` activo DEBEN (MUST) recibir un `guide_number` tomado de la secuencia con código `guide.number` de su compañía (`get_sequence_guide_num`); si la compañía no tiene esa secuencia, se crea automáticamente con prefijo `GUIDE` y padding 5 (el módulo precarga una para `base.main_company` en `data/ir_sequence.xml`). La asignación DEBE (MUST) hacerse sin comprobar si el traslado ya tenía número, por lo que cada nueva ejecución de `_action_done` sobre el mismo traslado consume y sobrescribe con un número nuevo. `dispatch_guide_controls` solo se activa en traslados hechos cuyo documento no es `invoice` y que tienen documento `dispatch_guide` o `is_dispatch_guide` activo.

#### Scenario: Validación de una guía de despacho

- **WHEN** se valida un traslado marcado como guía de despacho
- **THEN** el traslado recibe el siguiente número de la secuencia `guide.number` de su compañía

#### Scenario: Revalidación del mismo traslado

- **WHEN** un traslado que ya tiene `guide_number` vuelve a pasar por `_action_done`
- **THEN** su número se reemplaza por el siguiente de la secuencia

#### Scenario: Compañía sin secuencia

- **WHEN** la compañía del traslado no tiene secuencia `guide.number`
- **THEN** el sistema la crea con prefijo `GUIDE` y padding 5 antes de asignar el número

### Requirement: Documento por defecto de la venta según el cliente

Cada cliente (`res.partner`) DEBE (MUST) tener un `default_document` (`dispatch_guide` o `invoice`, por defecto `invoice`) y las órdenes de venta DEBEN (MUST) tomar su campo `document` de ese valor, tanto por defecto (`_default_document`) como al cambiar el cliente (onchange de `partner_id`).

#### Scenario: Cliente configurado con guía de despacho

- **WHEN** se crea una orden de venta para un cliente con `default_document = dispatch_guide`
- **THEN** el campo `document` de la orden queda en `dispatch_guide`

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

### Requirement: Conteo de facturas sin acceso a contabilidad

`invoice_count` y los campos `show_create_*` que dependen de él se leen siempre en el formulario del traslado, por lo que `invoice_count` DEBE (MUST) calcularse con privilegios del sistema (`compute_sudo`) y NO DEBE (MUST NOT) exigir acceso a `account.move` a quien abre el traslado. Esto NO DEBE (MUST NOT) dar acceso a las facturas mismas.

#### Scenario: Usuario solo de Inventario abre un traslado

- **WHEN** un usuario con Inventario / Usuario y sin acceso a `account.move` abre el formulario de un traslado
- **THEN** el formulario carga sin error de acceso e `invoice_count` cuenta las facturas no canceladas del traslado

### Requirement: Pasar a borrador una factura cancelada de la guía

Al pasar a borrador (`button_draft`) una factura cancelada creada desde la guía, el sistema DEBE (MUST) volver a marcar la guía como `invoiced` y sumar de nuevo su entrega al `qty_invoiced` de la orden. Si la guía ya tiene otra factura de cliente activa creada desde ella, o si se pasan a borrador a la vez varias facturas canceladas de la misma guía, el sistema DEBE (MUST) bloquear la operación con un error, para que no queden dos facturas activas sobre la misma guía.

#### Scenario: Cancelar, pasar a borrador y publicar

- **WHEN** se cancela la factura de la guía, se pasa a borrador y se publica
- **THEN** la guía queda en `invoiced` y el `qty_invoiced` de la orden no se duplica

#### Scenario: La guía ya se refacturó

- **GIVEN** la factura A de una guía cancelada y la guía refacturada con la factura B
- **WHEN** se intenta pasar A a borrador
- **THEN** se muestra un error, A sigue cancelada y el `qty_invoiced` no cambia

### Requirement: Factura de proveedor desde la recepción

El método `create_bill` DEBE (MUST) exigir, para traslados de entrada, el diario de proveedores configurado (`vendor_journal_id`, con error si falta) y armar una línea por movimiento con el precio público del producto (`lst_price`), la cuenta de ingreso del producto o su categoría (no una cuenta de gasto) y el impuesto de compra de la compañía (`account_purchase_tax_id`). La creación del `account.move` DEBE (MUST) ocurrir dentro del bucle de movimientos con la lista de líneas acumulada, es decir tantas facturas como movimientos tenga el traslado, y DEBE (MUST) pasar la clave `picking_id`, que no es un campo de `account.move` en Odoo 19, por lo que la llamada falla con error de campo inválido antes de crear cualquier factura.

#### Scenario: Recepción sin diario configurado

- **WHEN** se intenta crear la factura de proveedor y la compañía no tiene `vendor_journal_id`
- **THEN** se lanza un error pidiendo configurar el diario

#### Scenario: Recepción con diario configurado

- **WHEN** se ejecuta `create_bill` sobre una recepción hecha con el diario configurado
- **THEN** la creación de la factura falla porque `picking_id` no existe en `account.move`, el traslado no queda marcado como `invoiced` y no se genera comprobante

### Requirement: Notas de crédito desde traslados devueltos

Cada uno de los métodos `create_customer_credit` y `create_vendor_credit` DEBE (MUST) preparar notas de crédito desde traslados devueltos: `out_refund` en el diario de clientes con el impuesto de venta de la compañía para traslados de entrada, e `in_refund` en el diario de proveedores con el impuesto de compra para traslados de salida, con una línea por movimiento a precio público (`lst_price`) y cuenta de ingreso del producto o su categoría. Igual que `create_bill`, cada método DEBE (MUST) crear el `account.move` dentro del bucle de movimientos y pasar la clave inexistente `picking_id`, por lo que en Odoo 19 la creación falla con error de campo inválido y no se emite la nota de crédito.

#### Scenario: Nota de crédito de cliente

- **WHEN** se ejecuta `create_customer_credit` sobre un traslado de entrada devuelto
- **THEN** la creación falla por el campo inexistente `picking_id` y el traslado permanece en `to_invoice`

### Requirement: Marcado de devoluciones

La devolución de un traslado (`stock.picking._create_return`; Odoo 20 no tiene asistente) DEBE (MUST) nacer con `is_return = True` y, por defecto (`_prepare_return_picking_default_values`), con `transfer_reason_id` = `other_causes` y `other_causes_transfer_reason` = «Devolución» (texto fijo, sin traducir; solo si el motivo existe). Estos valores NO DEBEN (MUST NOT) aplicarse al cambio (exchange), que Odoo 20 crea con el mismo método y se distingue en `action_exchange`: el cambio de una recepción conserva lo que copia de la devolución, sin el texto, y el de cualquier otro traslado queda con `is_return = False` y el motivo calculado como en una entrega nueva (en un traslado interno, el del original). El campo `transfer_reason_id` y el texto son visibles y editables también en las devoluciones de entrada, y el texto es obligatorio con «Otras causas» en salidas y devoluciones. Además, el campo `type_of_return` del traslado original DEBE (MUST) computarse desde las cantidades devueltas (`qty_return` de `stock.move`): `n/a` sin devoluciones, `total` cuando todas las líneas devolvieron su cantidad completa y `partial` en cualquier otro caso.

#### Scenario: Devolución completa

- **WHEN** se devuelve la cantidad total de todas las líneas de un traslado
- **THEN** el traslado original queda con `type_of_return = total` y el nuevo con `is_return = True`

#### Scenario: Devolución parcial

- **WHEN** se devuelve solo parte de las cantidades
- **THEN** el traslado original queda con `type_of_return = partial`

#### Scenario: Valores por defecto de la devolución

- **WHEN** se crea una devolución con el botón «Devolver»
- **THEN** el nuevo traslado tiene motivo `other_causes` y texto «Devolución», tanto si es a proveedor como de cliente

#### Scenario: Cambio desde una recepción

- **WHEN** se crea un cambio (exchange) desde una recepción
- **THEN** el traslado del cambio no recibe esos valores por defecto

#### Scenario: Cambio desde una entrega

- **WHEN** se crea un cambio (exchange) desde la devolución de una entrega
- **THEN** el traslado del cambio no es una devolución, toma el motivo de una entrega nueva (venta si viene de un pedido) y puede ser guía de despacho

### Requirement: Tipo de comprobante ofrecido según operación y devolución

La visibilidad de los botones de facturación (`_compute_button_visibility`) DEBE (MUST) exigir traslado hecho, sin facturas vinculadas y `state_guide_dispatch = to_invoice`, y calcular: en entradas, `show_create_bill` si no es devolución y `show_create_vendor_credit` si lo es; en salidas, `show_create_invoice` solo si no es devolución, el documento de la venta no es `invoice` y la devolución no es total, y `show_create_customer_credit` si es devolución; en internos con razón consignación, `show_create_invoice_internal`. Los botones expuestos en la interfaz DEBEN (MUST) limitarse a: en el formulario del traslado, únicamente "Create Invoice" (`action_create_invoice`), restringido además al grupo `l10n_ve_stock_account.group_stock_account`; y en la lista "Report Guide Dispatch", los cuatro botones de factura, factura de proveedor y ambas notas de crédito. `show_create_invoice_internal` no tiene botón ni método asociado —no existe ninguna acción de "factura interna" de consignación—, se declara solo como campo invisible en las vistas.

#### Scenario: Salida ya facturada por la venta

- **WHEN** un traslado de salida proviene de una venta con `document = invoice`
- **THEN** el botón de crear factura no se muestra

#### Scenario: Entrada sin devolución

- **WHEN** un traslado de entrada hecho no es devolución y no tiene facturas
- **THEN** `show_create_bill` queda activo y el botón correspondiente solo aparece en la lista de guías de despacho, no en el formulario del traslado

#### Scenario: Interno de consignación

- **WHEN** un traslado interno con razón consignación cumple las condiciones y `show_create_invoice_internal` queda activo
- **THEN** no se ofrece ningún botón ni acción, porque no existe método de factura interna

### Requirement: Bloqueo de refacturación con factura publicada

Antes de crear cualquier comprobante desde un traslado, `_validate_one_invoice_posted` DEBE (MUST) impedir la operación si existe un `account.move` en estado `posted` vinculado al traslado por el campo `picking_ids`. Al buscar solo por `picking_ids` —que únicamente pueblan `create_invoice` y `create_multi_invoice`— el bloqueo no alcanza a los comprobantes vinculados solo por `transfer_ids`.

#### Scenario: Guía con factura publicada

- **WHEN** se intenta crear otra factura desde un traslado con una factura publicada en `picking_ids`
- **THEN** se lanza un error indicando que la guía ya tiene una factura publicada

#### Scenario: Comprobante vinculado solo por transfer_ids

- **WHEN** el traslado tiene un comprobante publicado que solo lo referencia en `transfer_ids`
- **THEN** la validación no lo detecta y permite generar otro comprobante

### Requirement: Factura combinada de múltiples guías

La opción `unique` del wizard `picking.invoice.wizard` DEBE (MUST) operar sobre los traslados de `active_ids` del contexto (no sobre el campo `pickings_ids` del wizard) validando que todos estén en estado `done` —no que estén en `state_guide_dispatch = to_invoice`, pese al texto del error—, que pertenezcan al mismo cliente y que todos deriven en el mismo tipo de comprobante según sus flags `show_create_*`. La creación DEBE (MUST) ejecutarse únicamente cuando ese tipo común es `invoice`, delegando en `create_multi_invoice` del primer traslado; para los tipos `bill`, `vendor_credit` y `customer_credit` la opción termina sin crear nada ni avisar. `create_multi_invoice` DEBE (MUST) actuar solo si el `picking_type_id.code` del traslado que la invoca es `outgoing`, exigir una única lista de precios y el diario de clientes configurado, agrupar las líneas por producto sumando cantidades con `group_products` (tomando `move.quantity`, no `qty_delivered`) y marcar todos los traslados como `invoiced`.

#### Scenario: Guías del mismo cliente

- **WHEN** se seleccionan varias guías hechas del mismo cliente con la misma lista de precios y tipo `invoice`, y se elige factura única
- **THEN** se crea una sola factura con las cantidades agrupadas por producto y todas las guías quedan facturadas

#### Scenario: Guías de tipo nota de crédito

- **WHEN** todos los traslados seleccionados corresponden a notas de crédito o facturas de proveedor y se elige factura única
- **THEN** no se crea ningún comprobante y el wizard cierra sin error ni mensaje

#### Scenario: Clientes distintos

- **WHEN** los traslados seleccionados pertenecen a más de un cliente
- **THEN** se lanza un error indicando que deben tener el mismo cliente

#### Scenario: Listas de precios distintas

- **WHEN** los traslados tienen más de una lista de precios
- **THEN** se lanza un error indicando que la factura combinada exige la misma lista de precios

### Requirement: Facturación individual masiva

La opción `multiple` del wizard `picking.invoice.wizard` DEBE (MUST) validar que todos los traslados seleccionados estén en `state_guide_dispatch = to_invoice` y pertenezcan al mismo cliente, y crear para cada uno el comprobante que le corresponde según sus flags de visibilidad (factura, factura de proveedor o nota de crédito), con error si algún traslado no admite comprobante.

#### Scenario: Lote de guías por facturar

- **WHEN** se seleccionan varias guías por facturar del mismo cliente y se elige factura por traslado
- **THEN** se crea un comprobante independiente por cada traslado

### Requirement: Facturación automática por cron

El cron "Generate Invoices from Pickings" (inactivo por defecto) DEBE (MUST) ejecutar `_cron_generate_invoices_from_pickings`, que solo factura cuando el día actual coincide con el configurado en `invoice_cron_type` (`last_day`: último día del mes; cualquier otro valor, incluido vacío: último día hábil, retrocediendo sábados y domingos) y la hora actual está a lo sumo a media hora de `invoice_cron_time`. Procesa los traslados de la compañía activa que estén hechos, con `state_guide_dispatch = to_invoice` y sin facturas, evaluando cuatro condiciones independientes por traslado: factura de cliente si el código de operación no es `incoming` y no es devolución, factura de proveedor si no es `outgoing` y no es devolución, nota de crédito de cliente si no es `outgoing` y es devolución, y nota de crédito de proveedor si no es `incoming` y es devolución. Como las condiciones se evalúan con `if` sucesivos y no distinguen `internal`, un traslado interno DEBE (MUST) entrar en dos de esas ramas a la vez. Los errores se registran en el log y en el chatter del traslado sin detener el proceso.

#### Scenario: Ejecución en el día y hora configurados

- **WHEN** el cron corre el último día hábil del mes a la hora configurada con `invoice_cron_type = last_business_day`
- **THEN** se recorren los traslados pendientes y se intenta generar el comprobante correspondiente a cada rama que se cumpla

#### Scenario: Traslado interno pendiente

- **WHEN** el cron procesa un traslado interno sin devolución
- **THEN** intenta a la vez factura de cliente y factura de proveedor; la primera no crea nada por no ser salida y la segunda falla, dejando el error en el chatter del traslado

#### Scenario: Error en un traslado

- **WHEN** la facturación de un traslado falla
- **THEN** el error se publica en el chatter de ese traslado y el cron continúa con los demás

### Requirement: Precio en bolívares para la guía de despacho

El método `price_unit_ves_for_dispatch_guide` de `stock.move` DEBE (MUST) devolver el precio unitario de la línea de venta convertido a la moneda de la compañía cuando la venta está en otra moneda, usando como fecha de conversión la fecha de realización del traslado (`date_done`) si el flag de compañía `indexed_dispatch_guide` está activo, o la fecha de la orden (`date_order`) en caso contrario; `_get_line_values` DEBE (MUST) calcular con ese precio el subtotal, el descuento y el impuesto de la línea para el reporte de guía.

#### Scenario: Guía indexada

- **WHEN** `indexed_dispatch_guide` está activo y la venta está en una moneda distinta a la de la compañía
- **THEN** el precio se convierte con la tasa de la fecha de validación del traslado

#### Scenario: Guía no indexada

- **WHEN** `indexed_dispatch_guide` está inactivo
- **THEN** el precio se convierte con la tasa de la fecha de la orden de venta

### Requirement: Opción por compañía del cintillo de guías no facturadas

La compañía DEBE (MUST) tener la opción `show_unbilled_dispatch_guide_banner` («Mostrar cintillo de guías de despacho sin facturar»), editable en Ajustes. La opción DEBE (MUST) estar desactivada por defecto, tanto en instalaciones nuevas como en compañías existentes al actualizar el módulo. La opción de una compañía NO DEBE (MUST NOT) afectar a las demás.

#### Scenario: Compañía nueva o existente tras actualizar

- **WHEN** se crea una compañía, o se actualiza el módulo en una compañía existente
- **THEN** la opción está desactivada y no se muestra el cintillo

#### Scenario: Activar y desactivar desde Ajustes

- **WHEN** el usuario activa la opción en Ajustes y luego la desactiva
- **THEN** el cintillo vuelve a mostrarse al activarla y se oculta al desactivarla

### Requirement: Alerta de guías de despacho no facturadas

El método `alert_views` de `stock.picking` DEBE (MUST) devolver vacío, sin consultar guías, cuando ninguna de las compañías indicadas tiene activa la opción `show_unbilled_dispatch_guide_banner`; la plantilla DEBE (MUST) no renderizar el cintillo en ese caso. Cuando alguna la tiene activa, DEBE (MUST) contar las guías pendientes (`_get_domain_for_return_picking`: hechas, paso distinto de interno, razón distinta de autoconsumo, `state_guide_dispatch = to_invoice`, documento de venta distinto de factura, sin devolución total) solo de las compañías indicadas que tienen la opción activa, y anunciar la fecha límite según el `taxpayer_type` de la compañía activa o, si esta no tiene la opción activa, de la primera compañía habilitada: contribuyente `special` vence el día 15 si aún no pasó, o el último día del mes; `ordinary` y `formal` vencen el último día del mes. Las compañías DEBEN (MUST) indicarse con la cookie `cids`, que se acepta con `,` y con `-` como separador.

#### Scenario: Opción desactivada

- **WHEN** se consulta la alerta y la compañía tiene la opción desactivada (valor por defecto)
- **THEN** `alert_views` devuelve vacío y el cintillo no se muestra

#### Scenario: Opción activada

- **WHEN** la compañía activa tiene la opción activada
- **THEN** el mensaje indica la cantidad de guías no facturadas y la fecha límite, como antes

#### Scenario: Contribuyente especial antes del 15

- **WHEN** se consulta la alerta antes del día 15 en una compañía con la opción activada y `taxpayer_type = special`
- **THEN** el mensaje indica la cantidad de guías no facturadas con fecha límite el 15 del mes

#### Scenario: Contribuyente ordinario

- **WHEN** la compañía tiene la opción activada y es contribuyente ordinario
- **THEN** la fecha límite anunciada es el último día del mes

#### Scenario: Multicompañía con una sola habilitada

- **WHEN** la cookie `cids` lista dos compañías y solo una tiene la opción activada
- **THEN** el mensaje cuenta únicamente las guías de la compañía habilitada
- **AND** consultar solo la compañía sin la opción devuelve vacío

#### Scenario: Separador de la cookie

- **WHEN** `cids` llega como `1-2` (Odoo 19) o como `1,2`
- **THEN** se interpretan las mismas compañías y el mensaje es el mismo

#### Scenario: Compañía activa sin la opción

- **WHEN** la compañía activa tiene la opción desactivada y otra compañía de `cids` la tiene activada
- **THEN** la fecha límite usa el `taxpayer_type` de la compañía habilitada

### Requirement: Guías incluidas en el reporte de guías de despacho

El campo almacenado `match_guide_dispatch_domain` de `stock.picking` (`_compute_match_guide_dispatch_domain`) DEBE (MUST) quedar activo solo cuando se cumplen todas estas condiciones: estado `done`; `type_delivery_step` en (`out`, `int`); razón de traslado distinta de `self_consumption` (o sin razón); documento de la venta distinto de `invoice` (o sin venta); `type_delivery_step` igual a `out`, o igual a `int` con `is_dispatch_guide` activo; `is_return` falso; y `type_of_return` distinto de `total`. La acción "Report Guide Dispatch" DEBE (MUST) filtrar la lista de guías por ese campo, con el filtro por defecto `state_guide_dispatch = to_invoice`.

#### Scenario: Traslado interno sin marca de guía

- **WHEN** un traslado interno hecho no tiene `is_dispatch_guide` activo
- **THEN** `match_guide_dispatch_domain` queda inactivo y el traslado no aparece en el reporte de guías de despacho

#### Scenario: Devolución total

- **WHEN** un traslado de salida hecho tiene `type_of_return = total`
- **THEN** queda fuera del reporte de guías de despacho

### Requirement: Almacén de consignación único

La constraint `_check_unique_consignation_warehouse` de `stock.warehouse` DEBE (MUST) impedir marcar `is_consignation_warehouse` en más de un almacén.

#### Scenario: Segundo almacén de consignación

- **WHEN** se marca como consignación un almacén existiendo ya otro marcado
- **THEN** se lanza un error indicando que solo puede haber un almacén de consignación

### Requirement: Ubicaciones de consignación internas y con cliente

La constraint `_check_internal_location_only` de `stock.location` DEBE (MUST) exigir que las ubicaciones dentro del almacén de consignación sean de uso interno y tengan un cliente asignado en `partner_id`.

#### Scenario: Ubicación sin cliente

- **WHEN** se crea una ubicación en el almacén de consignación sin `partner_id`
- **THEN** se lanza un error de validación

### Requirement: Ubicaciones del traslado sin recalcular sus movimientos

`_compute_location_id` de `stock.picking` DEBE (MUST) llenar la ubicación de origen y la de destino solo mientras estén vacías y el traslado esté en borrador o en espera, cada una por separado: llenar el destino NO DEBE (MUST NOT) cambiar el origen ya elegido. El origen sale de la consignación del cliente (ver «Ubicación origen desde la consignación del cliente») o, si no aplica, del tipo de operación, del contacto o de proveedores. Sus dependencias DEBEN (MUST) limitarse a `picking_type_id` y `partner_id`, como en el nativo. NO DEBE (MUST NOT) depender de `sale_id`: este depende de `move_ids`, y editar un movimiento desde el formulario del traslado recalcularía la ubicación de origen de los movimientos, que en Odoo 19 se calcula desde la del traslado. Por ejemplo, la línea de una recepción de subcontratación tomaría la ubicación del proveedor en lugar de la de subcontratación, y Odoo borraría su vínculo con la orden de subcontratación.

#### Scenario: Editar la cantidad de un movimiento

- **WHEN** desde el formulario se edita la cantidad de un movimiento cuya ubicación de origen difiere de la del traslado
- **THEN** el movimiento conserva su ubicación de origen

#### Scenario: Origen elegido antes del tipo de operación

- **WHEN** en un traslado nuevo se elige la ubicación de origen y después el tipo de operación
- **THEN** se conserva el origen elegido y el destino toma el del tipo de operación

### Requirement: Validación de stock en ventas de consignación

En órdenes de venta cuyo almacén es de consignación, el sistema DEBE (MUST) exigir —vía la constraint `_check_consignation_warehouse` de `sale.order` y las constraints `_check_product_in_consignation` y `_check_quantity_in_consignation` de `sale.order.line`— que para cada producto no servicio exista al menos un quant con cantidad positiva en alguna ubicación interna cuyo `partner_id` sea el cliente de la orden, y que la cantidad de la línea no supere `free_qty_today`. La búsqueda de quants NO se restringe al almacén de consignación: basta cualquier ubicación interna asignada a ese cliente; y `free_qty_today` es la disponibilidad estándar de `sale_stock`, no la existencia consignada de esa ubicación.

#### Scenario: Producto sin stock en la ubicación del cliente

- **WHEN** se agrega a la orden un producto sin quants positivos en ninguna ubicación interna asignada al cliente
- **THEN** se lanza un error indicando que el producto no está disponible en la ubicación de consignación

#### Scenario: Cantidad mayor a la consignada

- **WHEN** la cantidad de la línea supera la existencia disponible
- **THEN** se lanza un error indicando que no puede vender más que el stock consignado

### Requirement: Venta de consignación forzada a factura

El campo `is_consignation` de `sale.order` DEBE (MUST) activarse cuando el almacén de la orden es de consignación, y en ese caso el campo `document` DEBE (MUST) forzarse a `invoice`.

#### Scenario: Orden sobre el almacén de consignación

- **WHEN** se asigna a la orden el almacén de consignación
- **THEN** `is_consignation` queda activo y `document` queda en `invoice`

### Requirement: Cliente tomado de la ubicación destino en consignación

Cuando un traslado tiene razón consignación, es guía de despacho y `is_consignment` activo (`partner_required`), el sistema DEBE (MUST) asignar como `partner_id` el cliente de la ubicación destino (`_assign_partner_from_location`), tanto al crear como al modificar la ubicación destino o la razón.

#### Scenario: Traslado a la ubicación de un cliente

- **WHEN** se selecciona como destino una ubicación de consignación con cliente asignado
- **THEN** el `partner_id` del traslado se fija automáticamente a ese cliente

### Requirement: Ubicación origen desde la consignación del cliente

Para traslados en borrador o en espera sin ubicación origen cuya venta es de consignación, `_compute_location_id` DEBE (MUST) asignar como origen la ubicación interna asignada al cliente de la orden dentro del almacén de consignación. La búsqueda DEBE (MUST) filtrar por `warehouse_id.is_consignation_warehouse`, porque `is_consignation_warehouse` de `stock.location` no se guarda y no se puede buscar. Si el cliente no tiene ninguna ubicación ahí, el origen DEBE (MUST) ser el del tipo de operación. Como el origen solo se llena si está vacío, la venta solo cuenta si se elige antes que el tipo de operación; la entrega que se crea al confirmar la venta ya trae su origen desde la regla del almacén de consignación y no se modifica.

#### Scenario: Venta de consignación antes del tipo de operación

- **WHEN** en un traslado nuevo se elige una venta de consignación y después el tipo de operación
- **THEN** la ubicación origen es la del cliente en el almacén de consignación

#### Scenario: Cliente sin ubicación en el almacén de consignación

- **WHEN** el cliente de la venta de consignación solo tiene ubicaciones fuera del almacén de consignación
- **THEN** la ubicación origen es la del tipo de operación

#### Scenario: Venta asignada después del tipo de operación

- **WHEN** en un traslado nuevo se elige el tipo de operación y después una venta de consignación
- **THEN** la ubicación origen sigue siendo la del tipo de operación

#### Scenario: Entrega de una venta de consignación

- **WHEN** se confirma una venta en el almacén de consignación y se edita la cantidad de su entrega
- **THEN** la entrega y sus movimientos salen del stock del almacén de consignación

### Requirement: Donación con cliente de la compañía y razón autoconsumo

Al marcar `is_donation` en un traslado, el onchange DEBE (MUST) fijar como `partner_id` el contacto de la propia compañía, apagar `is_dispatch_guide` y asignar la razón `self_consumption`; además el onchange de `partner_id` DEBE (MUST) impedir seleccionar un contacto distinto al de la compañía mientras es donación, y el flag se hereda de la venta (`sale_id.is_donation`, definido en `l10n_ve_donation`).

#### Scenario: Cambio de contacto en una donación

- **WHEN** en un traslado de donación se selecciona un contacto distinto al de la compañía
- **THEN** se lanza un error indicando que el contacto debe ser la propia compañía

### Requirement: Número de guía en la factura

El campo `guide_number` de `account.move` DEBE (MUST) computarse concatenando con `/` los números de guía de los traslados vinculados en `picking_ids`.

#### Scenario: Factura de varias guías

- **WHEN** una factura se crea desde varios traslados con número de guía
- **THEN** su `guide_number` contiene todos los números separados por `/`

#### Scenario: Factura con un traslado sin número de guía

- **WHEN** una factura está vinculada a un traslado que no tiene número de guía
- **THEN** ese traslado se omite: `guide_number` solo lleva los números que existen, o queda vacío si no hay ninguno

### Requirement: Cantidad facturada por línea de movimiento

El campo almacenado `qty_invoiced` de `stock.move.line` DEBE (MUST) computarse como la suma de las cantidades de las líneas de facturas publicadas (`state = posted`) vinculadas al traslado por `transfer_ids` para el mismo producto. Sus dependencias declaradas son solo `product_id` y `picking_id`, por lo que el valor se calcula al crear o modificar la línea y NO se recalcula cuando después se crea o se publica una factura.

#### Scenario: Guía facturada parcialmente

- **WHEN** existe una factura publicada que cubre parte del producto de la línea al momento de calcularse el campo
- **THEN** `qty_invoiced` refleja la cantidad facturada en esas facturas

#### Scenario: Factura publicada después del traslado

- **WHEN** se publica la factura de una guía ya validada
- **THEN** `qty_invoiced` de las líneas conserva el valor anterior (típicamente 0) hasta que cambie `product_id` o `picking_id` de la línea

### Requirement: Copia de la factura para usuarios sin Inventario

El campo `transfer_ids` de `account.move` está restringido al grupo `stock.group_stock_user` y no se copia de forma nativa (`copy=False`), porque el `copy_data` y el `create` nativos validan el acceso del usuario al campo. `copy` DEBE (MUST) enlazar a la copia los mismos traslados del original, mediante un `sudo()` acotado a ese enlace y antes de cualquier publicación posterior de la copia, salvo que `default` traiga `transfer_ids`. Así un usuario de Facturación sin Inventario puede emitir una nota de crédito (revertir, y revertir y crear factura), una nota de débito o duplicar una factura sin error de acceso, la copia queda ligada a los mismos traslados que si la hiciera un usuario de Inventario (la nota de crédito sigue restando del monto facturado del traslado) y ese usuario sigue sin poder leer el campo.

#### Scenario: Nota de crédito de un usuario sin Inventario

- **WHEN** un usuario con Facturación y sin Inventario emite una nota de crédito sobre una factura publicada con traslados
- **THEN** la nota de crédito se crea sin error de acceso con los mismos `transfer_ids` del original y el usuario no puede leer el campo

#### Scenario: Nota de crédito de un usuario con Inventario

- **WHEN** un usuario con Inventario emite una nota de crédito sobre una factura publicada con traslados
- **THEN** la nota de crédito conserva los traslados de la factura de origen

### Requirement: Carga del módulo sin recalcular sus 13 campos pesados de una sola vez

Al cargar este módulo (`-u`/`-i`), el sistema NO DEBE (MUST NOT) encolar para recalcular de una sola
vez, sobre toda la tabla, ninguno de los 13 campos `store=True` pesados que este módulo declara
(`stock.move.qty_return`, `sale.order.is_consignation`, los 7 campos propios de `stock.picking` que
dependen de ellos, `account.move.guide_number` y los 3 de `stock.move.line`). En su lugar, DEBE
(MUST): crear por SQL, vacías, las columnas de esos 13 campos que aún no existan (antes de que
`_auto_init` pueda verlas faltantes y encolar el recálculo); hacer, una sola vez por base, un
catch-up de esos 13 campos al final de la inicialización de modelos (`post_init`, cuando todos los
modelos ya tienen sus columnas) y mientras ninguna protección está activa todavía, para que el
mecanismo genérico de recálculo en bloques (`l10n_ve_base`) lo procese en bloques acotados sin
ningún `cr.commit()`; y, recién después, proteger esos 13 campos (`env.transaction.protected`) para el
resto de la carga de este módulo, liberando esa protección al terminar — en una migración, al
finalizar el upgrade; en una instalación nueva, donde los migration scripts de Odoo nunca corren,
vía `post_init_hook`.

#### Scenario: Primera carga sobre una base con muchos `stock.picking`

- **WHEN** este módulo se instala o actualiza por primera vez sobre una base con cientos de miles de
  `stock.picking`/`stock.move`
- **THEN** los 13 campos se recalculan una sola vez, en bloques, sin que el proceso muera por
  memoria

#### Scenario: Instalación nueva (sin migration scripts)

- **WHEN** el módulo instala desde cero (estado `to install`, no `to upgrade`)
- **THEN** la protección se libera igual, vía `post_init_hook`, aunque ningún migration script haya
  corrido

#### Scenario: Carga posterior en el mismo proceso

- **WHEN** otro módulo que también toca `stock.picking` dispara una segunda carga en el mismo
  proceso, con la bandera de catch-up ya puesta
- **THEN** no se repite el recálculo masivo; la protección se empuja igual para esa carga

### Requirement: Columnas creadas por SQL conservan el valor por defecto de su campo

Al precrear por SQL una columna de uno de los 13 campos pesados (`MISSING_COLUMNS`), el sistema NO
DEBE (MUST NOT) aplicarle ningún valor por defecto: se recalcula al final de la misma
inicialización de modelos, así que un `NULL` transitorio no sobrevive. Al precrear por SQL una columna de un campo de OTRO modelo que alguno de
esos 13 cómputos lee directo (`DEPENDENCY_COLUMNS`: `stock.warehouse.is_consignation_warehouse`,
`sale.order.document`) — necesaria solo por el orden de carga entre modelos, no porque sea pesada —
el sistema DEBE (MUST) aplicarle el `DEFAULT` propio de su campo y rellenar con él cualquier fila
existente que quede en `NULL`, porque nada vuelve a recalcular esa columna después. Una columna que
ya existía (de cualquiera de las dos listas) NO DEBE (MUST NOT) tocarse.

#### Scenario: Columna de un campo pesado, genuinamente nueva

- **WHEN** se crea por SQL una columna de uno de los 13 campos pesados que no existía
- **THEN** queda vacía (`NULL`) hasta que el catch-up la recalcula al final de la misma inicialización
  de modelos

#### Scenario: Columna de dependencia, genuinamente nueva

- **WHEN** se crea por SQL `stock_warehouse.is_consignation_warehouse` o `sale_order.document` y no
  existía
- **THEN** la columna queda con el `DEFAULT` de su campo (`false` / `'invoice'`) y toda fila
  existente que no lo tuviera se rellena con ese valor

#### Scenario: Columna que ya existe

- **WHEN** cualquiera de las columnas de las dos listas ya existe en la base
- **THEN** no se toca: ni se recrea, ni se le cambia el default, ni se rellena ninguna fila
