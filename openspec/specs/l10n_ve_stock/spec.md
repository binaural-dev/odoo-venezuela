# l10n_ve_stock

## Purpose

Adapta el inventario de Odoo a la operación venezolana: validaciones de precio e impuesto en productos, disponibilidad para la venta por almacén, ubicación física con prioridad de picking, controles de ajustes/desechos/movimientos con stock insuficiente, grupos de bloqueo operativo y reporte de inventario valorizado a fecha. Extiende `product.template`, `product.product`, `product.category`, `stock.location`, `stock.warehouse`, `stock.picking.type`, `stock.picking`, `stock.move`, `stock.move.line`, `stock.quant`, `stock.scrap`, `res.company`, `res.config.settings` y el wizard `stock.quantity.history`. Depende de `stock`, `product`, `l10n_ve_rate` y `stock_delivery`. Define además flags de compañía (`validate_without_product_quantity`, `limit_product_qty_out`, `group_product_available_quantity_on_sale`) cuyo comportamiento se implementa en `l10n_ve_sale`.

## Requirements

### Requirement: Precio de venta mayor a cero

El sistema DEBE (MUST) impedir, vía constraint `_check_list_price` sobre `list_price` de `product.template`, que un producto tenga precio de venta menor o igual a cero. La validación también se dispara al crear o escribir `list_price` desde `product.product`, y se omite cuando el contexto trae `install_mode`.

#### Scenario: Precio en cero

- **WHEN** se guarda un producto con `list_price` igual o menor a 0
- **THEN** se lanza un error de validación indicando que el precio no puede ser negativo ni cero

#### Scenario: Carga en modo instalación

- **WHEN** el producto se crea con el contexto `install_mode` activo
- **THEN** la validación de precio no se aplica

### Requirement: Un solo impuesto de venta por compañía en el producto

El sistema DEBE (MUST) validar, en `create` y en `write` de `taxes_id` de `product.template` (método `_validate_single_sale_tax`), que el producto no tenga más de un impuesto de venta por compañía.

#### Scenario: Segundo impuesto de la misma compañía

- **WHEN** se asignan dos impuestos de venta de la misma compañía a un producto
- **THEN** se lanza un error indicando que el producto debe tener un solo impuesto

### Requirement: Unicidad de código de barras por compañía

La constraint `_check_barcode_uniqueness` de `product.product` DEBE (MUST) evaluar los duplicados de `barcode` filtrando por `("company_id", "=", self.company_id.id)`, de modo que el mismo código de barras pueda existir en compañías distintas pero no repetirse dentro de la misma compañía. A diferencia de la constraint estándar de Odoo, esta versión NO compara contra los códigos de barras de los empaques (`packaging`), y al usar `self.company_id` como valor único solo es fiable cuando todos los registros validados comparten compañía: para productos sin compañía el filtro se resuelve como `company_id = False`.

#### Scenario: Duplicado en la misma compañía

- **WHEN** se asigna a un producto un `barcode` ya usado por otro producto de la misma compañía
- **THEN** se lanza un error de validación listando los códigos duplicados

#### Scenario: Mismo código en otra compañía

- **WHEN** el `barcode` ya existe pero en un producto de otra compañía
- **THEN** el registro se guarda sin error

#### Scenario: Producto sin compañía frente a uno de una compañía

- **WHEN** se guarda un producto sin `company_id` con un `barcode` que ya usa un producto asignado a una compañía
- **THEN** no se detecta duplicado, porque la búsqueda se limita a `company_id = False`

### Requirement: Cantidad disponible para la venta

El campo almacenado `quantity` de `product.template` (`_compute_available_quantity`) DEBE (MUST) calcularse según el flag `use_free_qty_odoo` de la compañía activa (`self.env.company`, no la del producto): si está desactivado, es la suma de `available_quantity` de los quants en mano (`on_hand`) del producto que no sean de tipo servicio y cuya ubicación es la ubicación de stock del almacén (`lot_stock_id`) o hija directa de ella, truncada a 0 si el total es negativo; si está activado, es el `free_qty` propio del módulo (suma del `free_qty` de las variantes).

#### Scenario: Cálculo propio por almacén

- **WHEN** `use_free_qty_odoo` está desactivado y el producto tiene existencia en ubicaciones de stock de almacenes
- **THEN** `quantity` suma la cantidad disponible (no reservada) de esas ubicaciones y nunca es negativa

#### Scenario: Quant en una sub-ubicación de segundo nivel

- **WHEN** el quant está en una ubicación nieta de `lot_stock_id` (la comparación solo cubre la ubicación misma y su padre inmediato)
- **THEN** esa cantidad no se suma a `quantity`

#### Scenario: Cálculo estándar de Odoo

- **WHEN** `use_free_qty_odoo` está activado
- **THEN** `quantity` es igual a `free_qty`

### Requirement: Categorías de producto multi-compañía

El módulo DEBE (MUST) dotar a `product.category` de un campo `company_id` (por defecto la compañía activa) y de una regla de registro global (`product_category_multi_company_rule`, cargada con `noupdate="1"` y actualizada en bases existentes por la migración `19.0.1.0.13`) cuyo dominio es `['|', ('company_id', '=', False), ('company_id', 'parent_of', company_ids)]`. Una compañía DEBE (MUST) ver las categorías propias, las de sus ancestros y las que no tienen compañía, y NO DEBE (MUST NOT) ver las de sus sucursales, las de una sucursal hermana ni las de otra compañía raíz.

#### Scenario: La sucursal ve las categorías de su compañía padre

- **WHEN** un usuario con solo la sucursal activa consulta categorías de la sucursal, de su compañía padre y sin compañía
- **THEN** ve las tres, y puede validar una recepción de productos de la compañía padre sin error de acceso

#### Scenario: Una sub-sucursal ve las de todos sus ancestros

- **WHEN** un usuario con solo una sub-sucursal activa consulta categorías de la sub-sucursal, de su sucursal y de la raíz
- **THEN** ve las tres y las sin compañía

#### Scenario: Una sucursal hermana no ve las categorías de la otra

- **WHEN** un usuario con solo la sucursal 2 activa consulta las categorías de la sucursal 1
- **THEN** no aparecen

#### Scenario: La compañía padre no ve las categorías de sus sucursales

- **WHEN** un usuario con solo la compañía padre activa consulta las categorías de una sucursal
- **THEN** no aparecen

#### Scenario: Una categoría de otra compañía raíz no aparece

- **WHEN** un usuario consulta categorías y existe una con `company_id` de otra compañía raíz (otra persona jurídica)
- **THEN** esa categoría no aparece en sus resultados, aunque el usuario tenga acceso a esa compañía sin tenerla activa

#### Scenario: Con varias compañías activas se suman sus ámbitos

- **WHEN** el usuario tiene activas dos sucursales hermanas
- **THEN** ve las categorías de ambas, las de la padre y las sin compañía

### Requirement: Prioridad no negativa en ubicaciones

La constraint `_check_priority` de `stock.location` DEBE (MUST) impedir guardar una ubicación con `priority` menor a 0 (el campo tiene default 10 y trazabilidad por chatter).

#### Scenario: Prioridad negativa

- **WHEN** se asigna una `priority` negativa a una ubicación
- **THEN** se lanza un error de validación

### Requirement: Ordenamiento de movimientos por prioridad de ubicación física

Cada uno de los modelos `stock.move` y `stock.move.line` DEBE (MUST) declarar `_order = "priority_location asc"` sobre el campo almacenado `priority_location`, relacionado con la `priority` de la `physical_location_id` del producto (`product.template.priority_location`). El `_order` reemplaza por completo el orden estándar de Odoo (no lo antepone), y `stock.move.line` DEBE (MUST) exponer además `priority_location` a la app de códigos de barras vía `_get_fields_stock_barcode`.

#### Scenario: Líneas de un traslado

- **WHEN** un traslado contiene productos con ubicaciones físicas de distinta prioridad
- **THEN** los movimientos y líneas se listan de menor a mayor `priority_location`

### Requirement: Reserva dirigida a la ubicación física del producto

Cuando el flag de compañía `use_physical_location` está activo, `_update_reserved_quantity` de `stock.quant` DEBE (MUST) reservar únicamente en los quants de la `physical_location_id` del producto siempre que esa ubicación exista entre los quants candidatos, asignando en ella la totalidad de la cantidad demandada incluso si excede lo disponible en esa ubicación. En esta rama la guarda estándar de Odoo que impide reservar (o liberar) más de lo existente está deshabilitada, por lo que la sobre-reserva NO produce error. Si el flag está inactivo, el producto no tiene ubicación física entre los quants, o el contexto trae `skip_physical_location`, se aplica el comportamiento estándar de Odoo.

#### Scenario: Producto con ubicación física

- **WHEN** `use_physical_location` está activo y se reserva un producto cuya `physical_location_id` tiene quants en la ubicación origen
- **THEN** la reserva se registra completa sobre el quant de la ubicación física

#### Scenario: Reserva mayor a la existencia en la ubicación física

- **WHEN** se pide reservar más cantidad de la que existe en la `physical_location_id`
- **THEN** no se lanza error y el `reserved_quantity` del quant queda por encima de su `quantity`

#### Scenario: Flag desactivado

- **WHEN** `use_physical_location` está inactivo
- **THEN** la reserva sigue la lógica estándar de Odoo

### Requirement: Reserva física no excluida en el resto de los pasos logísticos

`action_assign` de `stock.picking` DEBE (MUST) delegar en `super()` sobre `self` sin contexto adicional: el bucle que recorre los traslados con `type_delivery_step` distinto de `pick` solo reasigna una variable local con `with_context(skip_physical_location=True)` y la descarta, por lo que la bandera NO llega a `_update_reserved_quantity` y la reserva dirigida a la ubicación física se aplica en todos los pasos, no solo en el picking.

#### Scenario: Reserva de un traslado de salida

- **WHEN** se comprueba disponibilidad de un traslado con `type_delivery_step` distinto de `pick` y `use_physical_location` está activo
- **THEN** la reserva se dirige igualmente a la ubicación física del producto porque el contexto `skip_physical_location` nunca se propaga a `super().action_assign()`

### Requirement: Ajustes de inventario no negativos

Cuando el flag de compañía `not_allow_negative_inventory_adjustments` está activo, `_apply_inventory` de `stock.quant` DEBE (MUST) impedir aplicar un ajuste cuya `inventory_quantity` sea negativa.

#### Scenario: Cantidad física negativa

- **WHEN** se aplica un ajuste de inventario con cantidad contada negativa y el flag activo
- **THEN** se lanza un error de validación nombrando el producto y el ajuste no se aplica

### Requirement: Desecho limitado a la disponibilidad

Salvo que el flag de compañía `allow_scrap_more_than_available` esté activo, `action_validate` de `stock.scrap` DEBE (MUST) impedir validar un desecho cuando `check_available_qty` indica que la cantidad supera la existencia del producto en la ubicación.

#### Scenario: Desecho mayor al disponible

- **WHEN** se valida un desecho por más cantidad de la disponible en la ubicación y el flag está inactivo
- **THEN** se lanza un error indicando que no se puede desechar más que la cantidad disponible

### Requirement: Desecho limitado a lo fabricado

Cuando el flag de compañía `not_allow_scrap_more_than_what_was_manufactured` está activo, el desecho está vinculado a una orden de producción (`production_id`) y esa producción ya tiene desechos asociados (`scrap_ids` no vacío), `action_validate` de `stock.scrap` DEBE (MUST) impedir la validación si se cumple cualquiera de estas tres condiciones: los desechos hechos (`state = done`) ya alcanzan o superan `qty_produced`, la suma de esos desechos más el actual supera `qty_produced`, o el desecho actual por sí solo supera `qty_produced`.

#### Scenario: Desecho acumulado mayor a lo producido

- **WHEN** los desechos validados de la producción más el actual superan `qty_produced`
- **THEN** se lanza un error indicando que no se puede desechar más de lo fabricado

#### Scenario: Desechos previos iguales a lo producido

- **WHEN** los desechos ya validados igualan exactamente `qty_produced`
- **THEN** se lanza el error incluso si el desecho actual es cero, porque la comparación es `>=`

### Requirement: Bloqueo de validación con stock insuficiente

Cuando el flag de compañía `not_allow_negative_stock_movement` está activo, `_pre_action_done_hook` de `stock.picking` DEBE (MUST) invocar `_check_stock_availability_for_pickings` antes de devolver el control a `super()._pre_action_done_hook()`, es decir antes de que el core de `stock.picking` aplique los movimientos (`_action_done`). Esto garantiza que la verificación se ejecuta contra el `qty_available` todavía intacto, sin descontar la cantidad del traslado que se está validando. La verificación DEBE (MUST) considerar únicamente el caso de un solo traslado cuyo `picking_type_id.code` sea `internal` u `outgoing` (al comparar un recordset de tipos de operación contra la lista, la validación se omite silenciosamente cuando se validan varios traslados a la vez), agrupar las líneas de movimiento por producto, lote y ubicación origen, contabilizar solo líneas de productos `consu` con cantidad hecha mayor a cero, y comparar el total agrupado contra el `qty_available` del producto en el contexto de esa ubicación y lote. La comparación es estrictamente `qty_available - total_qty_to_move < 0`, por lo que un traslado que deja la existencia en exactamente cero está permitido; solo se bloquea cuando el resultado sería negativo.

#### Scenario: Salida que deja stock negativo

- **WHEN** se valida un solo traslado de salida cuyas cantidades superan la existencia en la ubicación origen y el flag está activo
- **THEN** se lanza un error de validación listando los productos (y lotes) con stock insuficiente, sin que el picking llegue a aplicar el movimiento ni a quedar en estado `done`, y el `qty_available` de origen queda sin modificar

#### Scenario: Traslado interno que agota el origen exactamente

- **WHEN** se valida un traslado interno moviendo toda la cantidad disponible en la ubicación origen y el flag está activo
- **THEN** el picking se valida y queda en estado `done`, y el `qty_available` de la ubicación origen queda en cero

#### Scenario: Validación de varios traslados a la vez

- **WHEN** se validan simultáneamente dos o más traslados con el flag activo
- **THEN** `_check_stock_availability_for_pickings` no compara nada porque el recordset de tipos de operación no coincide con `['internal', 'outgoing']`

### Requirement: Bloqueo de creación de expediciones para el grupo restringido

`validate_block_transfers_expedition` DEBE (MUST) impedir a los usuarios del grupo `l10n_ve_stock.group_block_type_inventory_transfers_expeditions` crear traslados cuyo tipo de operación tenga `code = outgoing`. La rama de `write` DEBE (MUST) buscar los cambios en las claves `move_line_nosuggest_ids` y `move_ids_without_package`, campos que ya no existen en `stock.picking` en Odoo 19, por lo que `matched_key` nunca se resuelve y la modificación de líneas de una salida (agregar productos o registrar cantidad mayor a la demanda `product_uom_qty`) no queda bloqueada en la práctica. La comparación alternativa contra `reserved_uom_qty` es código inalcanzable porque el `elif` repite la misma condición del `if`.

#### Scenario: Creación de una salida

- **WHEN** un usuario del grupo crea un traslado con tipo de operación de salida
- **THEN** se lanza un error indicando que no tiene permiso para hacer traslados de expedición

#### Scenario: Cantidad mayor a la demanda

- **WHEN** un usuario del grupo escribe en una línea de una salida una cantidad mayor a la demandada
- **THEN** la escritura se acepta: ninguna de las claves vigiladas está presente en `vals` y el bloqueo no se dispara

### Requirement: Bloqueo de creación de productos para el grupo restringido

El `create` de `product.product` DEBE (MUST) lanzar un error cuando el usuario pertenece al grupo `l10n_ve_stock.group_block_type_inventory_transfers_expeditions`.

#### Scenario: Usuario del grupo crea un producto

- **WHEN** un usuario del grupo intenta crear un producto
- **THEN** se lanza un error indicando que no puede crear productos

### Requirement: Eliminación de transferencias bloqueada por ACL

El módulo DEBE (MUST) sobreescribir las ACL estándar `stock.access_stock_picking_manager` y `stock.access_stock_picking_user` dejando `perm_unlink` en 0, de modo que ni usuarios ni gerentes de inventario puedan eliminar registros de `stock.picking`.

#### Scenario: Gerente de inventario intenta eliminar

- **WHEN** un usuario del grupo `stock.group_stock_manager` intenta eliminar un traslado
- **THEN** el sistema niega la operación por falta de permiso de eliminación

### Requirement: ACL global de ubicaciones sin grupo

El módulo DEBE (MUST) declarar la ACL `access_stock_location_manager` sobre `stock.location` con `group_id` vacío y los cuatro permisos en 1, de modo que cualquier usuario con acceso al modelo (no solo los gerentes de inventario) pueda leer, escribir, crear y eliminar ubicaciones.

#### Scenario: Usuario sin grupos de inventario

- **WHEN** un usuario interno que no pertenece a ningún grupo de inventario crea o elimina una `stock.location`
- **THEN** la ACL sin grupo se lo permite porque aplica a todos los usuarios

### Requirement: Clasificación de tipos de operación por paso logístico

El campo almacenado `type_steps` de `stock.picking.type` DEBE (MUST) computarse comparando el tipo de operación contra los tipos del almacén (`in_type_id`, `out_type_id`, `int_type_id`, `pick_type_id`, `pack_type_id`) con valores `in`/`out`/`int`/`pick`/`pack`, y el campo almacenado `type_delivery_step` de `stock.picking` DEBE (MUST) derivarse del tipo de operación del traslado. Estos campos los consume `l10n_ve_stock_account` para el flujo de guías de despacho.

#### Scenario: Tipo de operación de salida

- **WHEN** un tipo de operación es el `out_type_id` de su almacén
- **THEN** su `type_steps` es `out` y los traslados de ese tipo tienen `type_delivery_step` igual a `out`

### Requirement: Reporte de inventario valorizado a una fecha

El wizard extendido `stock.quantity.history` DEBE (MUST) generar (método `generate_report`) el reporte `l10n_ve_stock.inventory_valuation_report` seleccionando los productos almacenables (`is_storable = True`), acotado además a la compañía activa y sin compañía solo cuando existe más de una compañía en la base. Las cantidades (`qty_available`, `virtual_available`) DEBEN (MUST) venir únicamente del `.read()` del recordset de productos con el contexto `to_date`/`location` (el mismo que usa la pantalla), sin recalcularse ni sobrescribirse con ningún otro método: `generate_report` NO DEBE (MUST NOT) invocar `_compute_quantities_dict_for_report` ni ningún otro cálculo que sume de nuevo los movimientos sobre lo que el quant ya refleja, porque eso duplica la cantidad mostrada. Como consecuencia, la pantalla (`open_at_date`) y el PDF (`generate_report`) DEBEN (MUST) mostrar siempre el mismo conjunto de productos y la misma cantidad por producto, en todos los casos (con o sin `warehouse_search_id`, con o sin `except_products_at_zero` marcado), sin ninguna excepción declarada. Cuando hay un `warehouse_search_id` elegido, tanto la pantalla como el PDF DEBEN (MUST) acotar el dominio de productos a `qty_available != 0` en esa ubicación —incluyendo los negativos, para no ocultar descuadres— con independencia de `except_products_at_zero`; esa ubicación incluye sus ubicaciones hijas internas (`_get_domain_locations_new` del núcleo), de modo que elegir el almacén también trae lo almacenado en sus sub-ubicaciones (ej. PL/Stock trae también PL/Stock/MP, PL/Stock/PT, PL/Stock/ME). Sin almacén elegido, `except_products_at_zero` activo DEBE (MUST) excluir únicamente los productos con `qty_available` exactamente en cero (comparación con `float_is_zero` y la precisión de la unidad de medida de cada producto), dejando visibles los negativos, y ese mismo filtro DEBE (MUST) aplicarse por igual en la pantalla y en el PDF; con almacén elegido, esa casilla no tiene efecto adicional porque el dominio ya excluye los ceros por su cuenta. Cuando el módulo `binaural_last_cost` está instalado el reporte DEBE (MUST) agregar las columnas de último costo a la lista de campos; `get_fields_products` DEBE (MUST) devolver una copia nueva de `FIELDSPRODUCTS` en cada llamada (nunca mutar la constante del módulo), para que esas columnas condicionales no se acumulen entre ejecuciones sucesivas del wizard dentro del mismo proceso.

El botón «Confirmar» (`open_at_date`) del wizard NO DEBE (MUST NOT) requerir el grupo `base.group_no_one` (modo desarrollador) para ser visible.

El PDF DEBE (MUST) valorar cada fila con el costo vigente a la fecha de corte (`to_date`), no con el costo actual (`standard_price`): el costo/valor de cada producto sale de `total_value` (y, si `binaural_foreign_cost` está instalado —detectado por la existencia del campo `foreign_total_value` en `product.product`, nunca por `ir.module.module`, porque ese módulo vive en `integra-addons` y `l10n_ve_stock` no puede depender de él—, de `foreign_total_value`), leídos con el mismo contexto `to_date`/`allowed_company_ids` que las cantidades, nunca de `avg_cost`/`foreign_avg_cost`. La razón: `avg_cost` y `total_value` son campos `Monetary`, que el ORM redondea a la precisión de la moneda en cuanto se les asigna un valor; `stock_account._compute_value` calcula primero `total_value` (ya redondeado una vez) y recién después `avg_cost = total_value / qty` (redondeado otra vez), así que multiplicar ese `avg_cost` dos-veces-redondeado por una cantidad grande amplifica el segundo redondeo. El costo unitario que se MUESTRA en la columna (Bs y USD) se deriva de `total_value`/`qty_available` (o `foreign_total_value`/`qty_available`) sin redondeo intermedio, y se redondea solo al final, para mostrarlo — nunca se usa redondeado en ningún cálculo. El total de cada fila es ese `total_value`/`foreign_total_value` directo (redondeado una sola vez a la precisión de cada moneda), no el producto de un costo unitario ya redondeado por la cantidad. Cuando `qty_available` de una fila es exactamente cero, el costo y el valor de esa fila DEBEN (MUST) ser cero (nunca el costo de reserva que el núcleo devuelve para cantidad cero, que sería el costo de HOY); con cantidad negativa, el costo se mantiene positivo y el valor negativo, visibles, para no ocultar el descuadre.

Para que `avg_cost`/`total_value` (y sus equivalentes `foreign_*`) queden correctamente prorrateados cuando hay un almacén elegido, el contexto de lectura DEBE (MUST) incluir también `warehouse_id` (el id del `stock.warehouse` al que pertenece `warehouse_search_id`, resuelto vía el campo nativo `stock.location.warehouse_id`, que soporta ubicaciones hijas) además de `location`: `stock_account._compute_value` (núcleo) pisa internamente la clave `location` del contexto con todas las ubicaciones valoradas de la compañía y solo prorratea por almacén cuando detecta `warehouse_id` en el contexto, así que agregar únicamente `location` (como sí hace falta para `qty_available`) nunca alcanza para que el costo/valor queden acotados al almacén elegido. El contexto de lectura DEBE (MUST) fijar además `allowed_company_ids=[company.id]` explícitamente: `with_company()` solo no alcanza, porque deja las demás compañías del entorno en `self.env.companies`, que el núcleo suma dentro de `_compute_value`.

El encabezado del PDF DEBE (MUST) mostrar el nombre de la compañía, su RIF (`partner_id.prefix_vat + vat` cuando el campo `prefix_vat` existe —lo define `l10n_ve_contact`, que no es dependencia de este módulo—, o solo `vat` si no existe) y la fecha de corte convertida a la zona horaria del usuario (`fields.Date.context_today`, una sola conversión reusada tanto para el encabezado como para la tasa, de modo que un corte nocturno en Caracas no salga con la fecha del día siguiente en UTC). El encabezado DEBE (MUST) mostrar además una tasa de cambio puramente informativa a esa fecha de corte, obtenida con `res.currency.rate.compute_rate(company.foreign_currency_id.id, cutoff_date, raise_if_not_found=False, use_last_rate=True)` de `l10n_ve_rate`; `use_last_rate=True` resuelve fines de semana o feriados sin tasa propia tomando la última tasa anterior en vez de fallar, y si no hay ninguna tasa (o no hay moneda alterna configurada) el encabezado DEBE (MUST) mostrar que no hay tasa registrada en vez de fallar o mostrar cero. Esta tasa NO DEBE (MUST NOT) usarse en ningún cálculo de las columnas Bs/USD del reporte.

#### Scenario: Filtro por almacén incluye ubicaciones hijas

- **WHEN** se elige un almacén cuya ubicación de existencias (`lot_stock_id`) tiene ubicaciones internas hijas (ej. MP, PT, ME)
- **THEN** la pantalla y el PDF incluyen los productos almacenados en esas ubicaciones hijas, sumando su cantidad a la del padre cuando el mismo producto está en ambas

#### Scenario: Exclusión de productos en cero con almacén elegido

- **WHEN** se elige un almacén, con o sin marcar `except_products_at_zero`
- **THEN** el reporte solo incluye productos con `qty_available != 0` en esa ubicación (los negativos se mantienen); la casilla no cambia este resultado

#### Scenario: Exclusión de productos en cero sin almacén elegido

- **WHEN** no se elige almacén y se marca `except_products_at_zero`
- **THEN** la pantalla y el reporte excluyen solo los productos cuya existencia total es exactamente cero, y mantienen los negativos, con el mismo conjunto de productos en ambos

#### Scenario: Las cantidades del PDF no duplican las de la pantalla

- **WHEN** existen movimientos reales (p. ej. una recepción validada) además de ajustes directos de quant sobre un producto, y se elige un almacén
- **THEN** la cantidad que muestra el PDF para ese producto es exactamente la misma que la que trae un `.read()` directo del producto con el mismo contexto `to_date`/`location`, no el doble ni ninguna otra discrepancia

#### Scenario: Columnas condicionales sin crecer entre corridas

- **WHEN** se genera el reporte varias veces en el mismo proceso con `binaural_last_cost` instalado
- **THEN** la lista de campos leída en cada corrida tiene siempre el mismo largo, porque `get_fields_products` devuelve una copia nueva de `FIELDSPRODUCTS` en cada llamada

#### Scenario: El costo unitario a la fecha no se recalcula con el costo de hoy

- **WHEN** un producto tuvo una entrada posterior a la fecha de corte elegida, a un precio distinto del vigente hasta esa fecha
- **THEN** el costo y el valor de la fila en el reporte son los que había hasta la fecha de corte, sin incluir esa entrada posterior

#### Scenario: El costo unitario con almacén elegido no se infla

- **WHEN** un producto tiene cantidad en otro almacén además del elegido, al mismo costo unitario
- **THEN** el costo unitario de la fila es ese mismo costo unitario (vía `avg_cost`/`total_value` con `warehouse_id` en el contexto), no el total de la compañía dividido por la cantidad del almacén elegido

#### Scenario: El total de la fila no amplifica el redondeo del costo unitario

- **WHEN** el costo unitario de un producto tiene más decimales que la precisión de la moneda y la cantidad es grande
- **THEN** el total de la fila sale de `total_value`/`foreign_total_value` directo, no de multiplicar el costo unitario ya redondeado por la cantidad — los dos métodos pueden diferir

#### Scenario: Tasa de cambio informativa que no afecta las columnas Bs/USD

- **WHEN** la tasa de cambio de la fecha de corte cambia entre dos generaciones sucesivas del mismo reporte
- **THEN** las columnas Bs/USD del reporte no cambian, solo el texto de la tasa en el encabezado

#### Scenario: Corte en fin de semana sin tasa propia

- **WHEN** la fecha de corte cae en un día sin tasa de cambio registrada (fin de semana o feriado)
- **THEN** el encabezado muestra la última tasa anterior a esa fecha, sin fallar

### Requirement: Formato de las cifras del PDF de inventario valorizado

El PDF `l10n_ve_stock.report_inventory_valuation_template` DEBE (MUST) mostrar las cantidades, los costos y los totales con el separador de miles y el separador decimal del idioma del usuario, mediante los widgets `float` y `monetary` de QWeb. Las cantidades llevan los decimales de la precisión «Product Unit»; el costo, el último costo y el costo total, los decimales y el símbolo de la moneda de la compañía en su posición; y el costo total en moneda alterna, los decimales de esa moneda, sin símbolo. La cantidad total DEBE (MUST) calcularla `generate_report` (`total_qty`) y redondearse con la precisión «Product Unit», que es general porque la suma mezcla productos con unidades de medida distintas.

Las columnas de cifras (Inventario, Costo, Último costo, Costo total y Costo total USD) DEBEN (MUST) ir alineadas a la derecha, encabezado incluido. La fila de totales DEBE (MUST) tener las mismas columnas que el encabezado, con o sin «Último costo» y «Costo total USD»: «Total:» bajo Descripción, y la cantidad, el total en la moneda de la compañía y el total en moneda alterna, cada uno bajo su columna.

#### Scenario: Cifras con separador de miles

- **WHEN** un usuario con idioma español de Venezuela genera el PDF con un producto cuyo costo total es 593961.43
- **THEN** la fila muestra 593.961,43 con el símbolo de la moneda de la compañía, alineado a la derecha

#### Scenario: Totales alineados con las columnas opcionales

- **WHEN** se genera el PDF con cualquier combinación de «Último costo» y «Costo total USD»
- **THEN** la fila de totales tiene tantas celdas como el encabezado y cada total queda bajo su columna

#### Scenario: Cantidad total con decimales

- **WHEN** la suma de las cantidades da 121859.85999999999
- **THEN** el PDF muestra 121.859,86

#### Scenario: Excluir productos en cero no cambia los totales

- **WHEN** se genera el PDF sin almacén, con y sin `except_products_at_zero`
- **THEN** la cantidad total y los costos totales son los mismos

### Requirement: Dirección física del almacén en los traslados

Los almacenes (`stock.warehouse`) DEBEN (MUST) poder registrar una dirección detallada en `physical_address`, y cada traslado DEBE (MUST) exponer las direcciones computadas `source_physical_address` y `destination_physical_address` tomadas del almacén de la ubicación origen y destino respectivamente.

#### Scenario: Traslado entre almacenes con dirección

- **WHEN** un traslado tiene ubicaciones origen y destino pertenecientes a almacenes con `physical_address` definida
- **THEN** el traslado muestra ambas direcciones en los campos computados
