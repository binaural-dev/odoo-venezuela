# l10n_ve_donation

## Purpose

Gestiona el flujo completo de donaciones: pedidos de venta marcados como donación, facturas de donación que se anulan automáticamente con una nota de crédito valorada contra la cuenta de gasto de donación, salidas de mercancía por donación (picking del menú Donaciones, con su asiento de valoración, certificado de entrega y bloqueo de devoluciones), y los certificados de donación en PDF. La donación por scrap no existe. Extiende `account.move`, `account.move.line`, `account.asset`, `product.template`, `res.company`, `res.config.settings`, `sale.order`, `stock.location`, `stock.move`, `stock.picking`, `stock.picking.type`, `stock.return.picking` y `stock.warehouse`. Depende de `l10n_ve_accountant`, `l10n_ve_stock`, `l10n_ve_invoice`, `l10n_ve_sale`, `l10n_ve_stock_account`, `stock_account` y `account_asset`. Define el grupo de seguridad `l10n_ve_donation.group_donation_manager` (Donation Manager).

## Requirements

### Requirement: Cuenta de donación por compañía

Cada compañía (`res.company`) DEBE (MUST) poder definir una cuenta de donación en el campo `donation_account_id` (Many2one a `account.account`, con dominio restringido a cuentas de tipo `expense`), editable desde los ajustes generales (campo related `donation_account_id` en `res.config.settings` con `readonly=False`).

#### Scenario: Configuración desde ajustes

- **WHEN** un administrador selecciona una cuenta de gasto como "Donation Account" en ajustes y guarda
- **THEN** el campo `donation_account_id` de la compañía activa queda establecido a esa cuenta

### Requirement: Producto de donación único

El sistema DEBE (MUST) impedir, vía constraint sobre `is_donation_product` de `product.template`, que exista más de un producto marcado como producto de donación.

#### Scenario: Segundo producto de donación

- **WHEN** se marca `is_donation_product` en un producto y ya existe otro producto con `is_donation_product` activo
- **THEN** se lanza un error de validación indicando que ya existe un producto de donación

### Requirement: NC de donación exenta de la validación de origen por `is_donation`

Una nota de crédito con `is_donation` activo DEBE (MUST) quedar exenta de la validación de productos y montos contra la factura origen de `l10n_ve_invoice` (que corre al publicar), sin depender de ninguna clave de contexto: `account.move` sobrescribe `_l10n_ve_skip_refund_origin_validation()` para devolver `is_donation`. El producto de donación nunca está en la factura original y la nota de crédito se publica en una llamada distinta a la que la creó.

#### Scenario: Nota de crédito de donación confirmada a mano

- **WHEN** la nota de crédito automática de una factura de donación, que quedó en borrador, se publica en una llamada posterior sin la clave `l10n_ve_skip_refund_origin_validation`
- **THEN** se publica sin error, aunque su producto de donación no esté en la factura original

#### Scenario: La misma nota de crédito sin la marca de donación

- **WHEN** se publica una nota de crédito equivalente (producto de donación, monto mayor al facturado) con `is_donation` desactivado
- **THEN** se lanza un error de validación de `l10n_ve_invoice`

### Requirement: Reversión de facturas de donación con el producto de donación agrupado por impuestos

La reversión (`_reverse_moves`) de un movimiento con `is_donation` activo y `move_type` distinto de `entry` DEBE (MUST) crear una nota de crédito (`out_refund`, también marcada `is_donation`) cuyas líneas usan el producto marcado `is_donation_product` y la cuenta `donation_account_id` de la compañía: una línea por cada combinación de impuestos de las líneas originales, con `price_unit` igual a la suma de las bases (`price_subtotal`) de ese grupo y los mismos impuestos. Si no existe producto de donación configurado o la compañía no tiene `donation_account_id`, DEBE (MUST) lanzar un error.

#### Scenario: Factura con dos grupos de impuestos

- **WHEN** se revierte una factura de donación cuyas líneas tienen dos combinaciones distintas de impuestos
- **THEN** la nota de crédito creada tiene dos líneas con el producto de donación, cada una con la suma de bases y los impuestos de su grupo, imputadas a la cuenta de donación

#### Scenario: Sin producto de donación configurado

- **WHEN** se revierte una factura de donación y no existe ningún producto con `is_donation_product` activo
- **THEN** se lanza un error pidiendo configurar el producto de donación

#### Scenario: Sin cuenta de donación configurada

- **WHEN** se revierte una factura de donación y la compañía no tiene `donation_account_id` establecida
- **THEN** se lanza un error pidiendo configurar la cuenta de donación

### Requirement: Excepción de cuenta por cobrar para la cuenta de donación

La validación de cuentas por cobrar/pagar de `account.move.line` (`_check_payable_receivable`) DEBE (MUST) aceptar, en documentos de venta marcados `is_donation`, que la línea de `display_type = payment_term` use la cuenta de donación de la compañía (`donation_account_id`) en lugar de una cuenta de tipo `asset_receivable`; el resto de las validaciones estándar (cuenta payable en ventas, cuenta receivable en compras, correspondencia entre `payment_term` y el tipo de cuenta) se mantienen.

#### Scenario: Línea de vencimiento con la cuenta de donación

- **WHEN** un documento de venta de donación tiene una línea `payment_term` con la cuenta `donation_account_id` de la compañía
- **THEN** la validación pasa sin error

#### Scenario: Cuenta de gasto arbitraria en línea de vencimiento

- **WHEN** un documento de venta (donación o no) tiene una línea `payment_term` con una cuenta que no es receivable ni la cuenta de donación
- **THEN** se lanza un error indicando que los apuntes en cuentas por cobrar deben tener fecha de vencimiento y viceversa

### Requirement: Inmutabilidad de la marca de donación en pedidos confirmados

El sistema DEBE (MUST) impedir, vía constraint sobre `is_donation` y `state` de `sale.order`, modificar el valor de `is_donation` en pedidos en estado `sale` o `done`.

#### Scenario: Cambio en pedido confirmado

- **WHEN** se intenta cambiar `is_donation` en un pedido ya confirmado
- **THEN** se lanza un error de validación indicando que el campo no puede modificarse en un pedido confirmado o completado

### Requirement: Propagación de la marca de donación a la factura

Las facturas generadas desde un pedido de venta (`_prepare_invoice`) DEBEN (MUST) heredar el valor de `is_donation` del pedido.

#### Scenario: Facturación de un pedido de donación

- **WHEN** se genera la factura de un pedido con `is_donation` activo
- **THEN** la factura se crea con `is_donation` activo

### Requirement: Reversión de asientos de donación restringida al grupo Donation Manager

El campo computado `can_reverse_donation_move` de `account.move` DEBE (MUST) ser verdadero solo cuando el usuario pertenece al grupo `l10n_ve_donation.group_donation_manager`; la vista de formulario oculta el botón de reversión de los asientos de donación a los usuarios sin ese grupo.

#### Scenario: Usuario sin el grupo

- **WHEN** un usuario que no pertenece a `l10n_ve_donation.group_donation_manager` abre un asiento de donación publicado
- **THEN** `can_reverse_donation_move` es falso y el botón de reversión no está disponible

### Requirement: Restablecer a borrador oculto en asientos de donación

La vista de formulario de `account.move` DEBE (MUST) ocultar el botón "Restablecer a borrador" (`button_draft`) cuando el movimiento está marcado `is_donation`, cuando es una factura o nota de crédito de cliente (`move_type` en `out_invoice` / `out_refund`) o cuando ya está en borrador; el campo `is_donation` solo es editable en asientos manuales (`move_type = entry`) en estado borrador.

#### Scenario: Asiento de donación publicado

- **WHEN** un usuario abre un asiento de donación publicado
- **THEN** el botón "Restablecer a borrador" no está disponible y el campo `is_donation` es de solo lectura

### Requirement: Recibo de donación en PDF

El sistema DEBE (MUST) permitir generar el reporte qweb-pdf "Donation Receipt" (`l10n_ve_donation.action_donation_receipt_account_move`) desde el botón `print_donation_receipt` de `account.move`, disponible únicamente en asientos manuales (`move_type = entry`) publicados y marcados `is_donation`, que no sean el asiento de valoración de una entrega por picking ni una donación recibida (REQ-DON-016, REQ-DON-018). Las donaciones recibidas tienen Certificado de donación (REQ-DON-023).

#### Scenario: Impresión del recibo

- **WHEN** un usuario pulsa "Generate Donation Receipt" en un asiento de donación otorgada publicado
- **THEN** se genera el PDF del recibo de donación de ese asiento

### Requirement: La nota de crédito de reverso de una donación usa la fecha del usuario

La nota de crédito de reverso de una donación DEBE (MUST) crearse con la fecha `fields.Date.context_today(self)` (zona horaria del usuario) y no con la fecha UTC del servidor (`fields.Date.today()`), tanto en el wizard de reversión de `action_post` como en el valor por defecto de `_reverse_moves`, para no quedar con fecha posterior a "hoy" y ser rechazada por el guard de fecha futura de `l10n_ve_invoice` al confirmarse.

#### Scenario: Donación confirmada en la noche (hora de Caracas)

- **WHEN** se confirma una factura de donación entre las 20:00 y las 24:00 hora de Caracas, cuando la fecha UTC ya es la del día siguiente
- **THEN** la nota de crédito de reverso se crea con la fecha local de hoy y se confirma sin error

### Requirement: REQ-DON-001 · Donación de mercancía desde el menú Donaciones
Un `stock.picking` creado desde Inventario > Operaciones > Transferencias > Donaciones DEBE (MUST) quedar marcado `is_donation` mediante el contexto `donation_menu` (en `default_get`), no mediante `default_is_donation`. Para un picking con pedido de venta, `is_donation` sigue al pedido (`sale_id.is_donation`). La bandera `is_donation_picking_type` del tipo de operación solo filtra los tipos que ofrece el formulario del menú.

#### Scenario: Picking creado desde el menú
- **Dado** que el usuario abre el menú Donaciones
- **Cuando** crea un picking nuevo
- **Entonces** el picking tiene `is_donation` activo y el selector de tipo de operación solo ofrece los tipos marcados como de donación

#### Scenario: Picking de un pedido de donación
- **Dado** un pedido de venta con `is_donation` activo
- **Cuando** se genera su picking de entrega
- **Entonces** el picking tiene `is_donation` activo

### Requirement: REQ-DON-002 · Motivo de traslado 'Donación' en las salidas de donación
La salida de una donación (con o sin pedido) DEBE (MUST) tener el motivo de traslado `l10n_ve_stock_account.transfer_reason_donation`, agregado a los motivos permitidos sin reemplazar los de la base, asignado automáticamente y en solo lectura en la vista. Las entradas de donación no lo reciben.

#### Scenario: Salida de donación
- **Dado** un picking de salida con `is_donation` activo
- **Cuando** se crea
- **Entonces** `transfer_reason_id` es 'Donación' y los motivos permitidos conservan los de la base

#### Scenario: Entrega que no es donación
- **Dado** una entrega con `is_donation` desactivado
- **Cuando** se crea
- **Entonces** el motivo 'Donación' no es el suyo ni está permitido

### Requirement: REQ-DON-003 · Contacto o motivo para validar una donación sin pedido
Al validar una salida de donación sin pedido (`is_donation and not sale_id and outgoing`), DEBE (MUST) existir el contacto (`partner_id`, el beneficiario) o el motivo de donación (`donation_reason`).

#### Scenario: Sin contacto ni motivo
- **Dado** una salida de donación sin pedido, sin contacto y sin motivo
- **Cuando** el usuario la valida
- **Entonces** se lanza un error pidiendo el contacto o el motivo

### Requirement: REQ-DON-004 · Configuración coherente de la entrega de donación
La validación de una salida de donación sin pedido DEBE (MUST) rechazar el picking cuando la ubicación de destino no es de tipo `inventory`, o cuando hay un producto almacenable con valoración `real_time` y la ubicación de destino no tiene `valuation_account_id`. Un producto no almacenable o con valoración periódica no exige la cuenta. `_get_donation_delivery_config_errors()` es el punto de extensión.

#### Scenario: Destino que no es inventario
- **Dado** una salida de donación con destino Clientes
- **Cuando** el usuario la valida
- **Entonces** se lanza un error que pide cambiar el destino a una ubicación de pérdida de inventario

#### Scenario: Destino sin cuenta de valoración
- **Dado** una salida de donación de un producto `real_time` hacia una ubicación `inventory` sin `valuation_account_id`
- **Cuando** el usuario la valida
- **Entonces** se lanza un error que pide configurar la cuenta de valoración de la ubicación

#### Scenario: Valoración periódica
- **Dado** el mismo picking con el producto en valoración periódica
- **Cuando** el usuario la valida
- **Entonces** no hay errores de configuración

### Requirement: REQ-DON-005 · Asiento de valoración de la salida de donación
El asiento de valoración de una salida de donación sin pedido DEBE (MUST) quedar marcado `is_donation`, con el contacto de cabecera del picking (el beneficiario), el partner de la compañía en cada apunte, el motivo en la referencia del asiento y en el nombre de los apuntes, debitando la cuenta de valoración de la ubicación de destino y acreditando la de valoración del producto. Los movimientos que no son de donación DEBEN (MUST) valorarse en asientos aparte y quedar con `is_donation` desactivado.

#### Scenario: Entrega con beneficiario
- **Dado** una salida de donación con un beneficiario y un motivo
- **Cuando** se valida
- **Entonces** el asiento publicado tiene `is_donation`, cabecera = beneficiario, apuntes con el partner de la compañía y el motivo en la referencia

#### Scenario: Lote mixto
- **Dado** un movimiento de donación y otro que no lo es validados juntos
- **Cuando** el core genera los asientos
- **Entonces** el de donación está marcado y el otro no, y son asientos distintos

#### Scenario: Entrega de un pedido de donación
- **Dado** una entrega que viene de un pedido de donación
- **Cuando** se valida
- **Entonces** su asiento no se marca como donación (su contabilidad no cambia)

#### Scenario: `default_is_donation` filtrado en el contexto
- **Dado** un `default_is_donation` en el contexto del llamador (por ejemplo de una acción de otro módulo)
- **Cuando** se valida una entrega que no es de donación y genera asiento de valoración
- **Entonces** su asiento no se marca como donación; el de una entrega de donación sí

### Requirement: REQ-DON-006 · Recibo de entrega de donación
Una salida de donación sin pedido validada DEBE (MUST) permitir imprimir el recibo de entrega (`l10n_ve_donation.action_donation_receipt_stock_picking`, REQ-DON-019), con el costo por línea tomado del valor guardado del movimiento (`stock.move.value`) y por tanto estable entre reimpresiones; antes de validar el costo es cero.

#### Scenario: Reimpresión tras un cambio de costo
- **Dado** una salida de donación validada con costo unitario 15
- **Cuando** el costo estándar del producto cambia a 99 y se reimprime
- **Entonces** el recibo sigue mostrando 15

### Requirement: REQ-DON-007 · Las donaciones sin pedido no se devuelven
El asistente de devolución (`stock.return.picking._create_return`) DEBE (MUST) rechazar la devolución de un picking con `is_donation` y sin pedido de venta; los pickings de un pedido de donación siguen el flujo de devoluciones de ventas. El botón de devolución se oculta en esos pickings. La devolución de la entrega de un pedido de donación NO DEBE (MUST NOT) conservar el motivo de traslado 'Donación': el libro de inventario cuenta como retiro todo movimiento con ese motivo sin mirar su dirección, y la devolución (un movimiento de entrada) contaría como entrada y como retiro.

#### Scenario: Devolución de una donación
- **Dado** una salida de donación sin pedido validada
- **Cuando** el usuario intenta devolverla
- **Entonces** se lanza un error indicando que las donaciones no se devuelven

#### Scenario: Devolución de la entrega de un pedido de donación
- **Dado** la entrega validada de un pedido de donación con el motivo 'Donación'
- **Cuando** se devuelve
- **Entonces** la devolución se crea sin el motivo 'Donación' (el de la entrega no cambia); la devolución de una entrega que no es de donación conserva su motivo

### Requirement: REQ-DON-008 · Tipo de operación de donación
Un tipo de operación marcado `is_donation_picking_type` DEBE (MUST) ser de entrada o de salida. Si es de salida DEBE (MUST) pertenecer a un almacén de donación y, cuando tiene destino por defecto, este DEBE (MUST) ser de tipo `inventory`.

#### Scenario: Tipo de salida en un almacén normal
- **Dado** un tipo de operación de salida marcado como de donación
- **Cuando** su almacén no es de donación
- **Entonces** se lanza un error de validación

### Requirement: REQ-DON-009 · Cuenta de valoración propuesta en ubicaciones de donación
Una ubicación nueva de tipo `inventory` bajo el almacén de donación DEBE (MUST) proponer como `valuation_account_id` la cuenta de donación de la compañía, sin sobrescribir una cuenta ya indicada (ni una vacía explícita). Una ubicación que es destino por defecto de un tipo de operación de donación de salida DEBE (MUST) seguir siendo de tipo `inventory`.

#### Scenario: Ubicación nueva
- **Dado** el almacén de donación y una cuenta de donación en la compañía
- **Cuando** se crea una ubicación `inventory` debajo
- **Entonces** su `valuation_account_id` es la cuenta de donación

### Requirement: REQ-DON-010 · Almacén de donación único por compañía y sucursal
El sistema DEBE (MUST) impedir que exista más de un almacén marcado `is_donation_warehouse` por compañía (y por sucursal, cuando existe `subsidiary_id`).

#### Scenario: Segundo almacén en la misma compañía
- **Dado** un almacén de donación en una compañía
- **Cuando** se marca otro almacén de la misma compañía
- **Entonces** se lanza un error de validación

#### Scenario: Otra compañía
- **Dado** un almacén de donación en la compañía A
- **Cuando** se marca uno en la compañía B
- **Entonces** se permite

### Requirement: REQ-DON-011 · El contacto de cabecera de una donación es el real
El contacto de cabecera (`partner_id`) de un pedido, picking o asiento de donación NO se fuerza al partner de la compañía: registra al donante o beneficiario real. El constraint `_check_partner_donation` valida únicamente los **apuntes** de los asientos manuales o de valoración (`move_type = entry`), que DEBEN (MUST) llevar el partner de la compañía, asignado mientras el asiento es borrador (REQ-DON-014); las facturas y notas de crédito siguen el contacto de cabecera. Marcar `is_donation` en un pedido establece `document = invoice` y el almacén de donación de la compañía, sin tocar el cliente.

#### Scenario: Cambio de cliente en un pedido de donación
- **Dado** un pedido con `is_donation` activo
- **Cuando** el usuario cambia el cliente
- **Entonces** se permite y el pedido conserva el cliente elegido

#### Scenario: Apunte con otro contacto
- **Dado** un asiento manual con `is_donation`
- **Cuando** un apunte tiene un contacto distinto al de la compañía
- **Entonces** se lanza un error de validación

### Requirement: REQ-DON-012 · Publicar una factura de donación respeta el asistente de alerta
Al publicar (`action_post`) una factura de cliente de donación, si `l10n_ve_accountant` devuelve su asistente de alerta (un `dict`), el flujo de donación NO continúa y no se publica nada. Cuando el asistente confirma (`move_action_post_alert=True`), la factura se publica, se crea su reversión con el asistente `account.move.reversal` (fecha en la zona horaria del usuario) y la nota de crédito se publica si está en borrador. El flujo DEBE (MUST) recorrer todas las facturas del lote y reversar solo las que esa llamada publica.

#### Scenario: Primera llamada
- **Dado** una factura de donación en borrador
- **Cuando** el usuario pulsa Confirmar
- **Entonces** se abre el asistente de alerta y la factura sigue en borrador

#### Scenario: Confirmación del asistente
- **Dado** el asistente de alerta abierto
- **Cuando** el usuario confirma
- **Entonces** la factura y su nota de crédito de donación quedan publicadas

#### Scenario: Varias facturas en una sola llamada
- **Dado** tres facturas de donación en borrador
- **Cuando** se publican juntas (`move_action_post_alert=True`)
- **Entonces** cada una queda publicada con su propia nota de crédito, y un asiento de donación del mismo lote también se procesa

#### Scenario: Volver a publicar una factura ya publicada
- **Dado** una factura de donación publicada, con su nota de crédito
- **Cuando** se llama otra vez a `action_post`
- **Entonces** no se crea una segunda nota de crédito

### Requirement: REQ-DON-013 · Reversión de una donación con API de 19
`_reverse_moves` DEBE (MUST) aceptar `default_values_list` ausente, copiar `invoice_date` de la factura y usar `fields.Date.context_today`. La nota de crédito DEBE (MUST) crearse **sin** `skip_invoice_sync`: con esa llave el core de 19 no genera las líneas de impuesto ni de cobro y la nota queda en cero (en 17.0 ya se había quitado, `ea52357301`, tarea 69610). La nota DEBE (MUST) copiar la base, el impuesto y el total de la factura. La exención de la validación de origen se decide únicamente por `is_donation` (`_l10n_ve_skip_refund_origin_validation`), sin clave de contexto. En un lote que mezcla facturas de donación con otros asientos, `_reverse_moves` DEBE (MUST) revertir también los que no son de donación por el flujo estándar, con sus valores por defecto alineados, en lugar de omitirlos en silencio.

#### Scenario: Reversión sin valores por defecto
- **Dado** una factura de donación publicada
- **Cuando** se llama `_reverse_moves()` sin argumentos
- **Entonces** se crea una nota de crédito `out_refund` con `is_donation` activo

#### Scenario: La nota copia los montos de la factura
- **Dado** una factura de donación con impuesto, publicada
- **Cuando** se publica su nota de crédito automática
- **Entonces** la nota tiene la misma base, el mismo impuesto y el mismo total, con una línea de impuesto y una de cobro que cuadran en cero

#### Scenario: Lote mixto
- **Dado** una factura de donación y una factura normal publicadas
- **Cuando** se revierten juntas con `_reverse_moves`
- **Entonces** la de donación recibe su nota con el producto de donación y la normal se revierte por el flujo estándar, cada una con sus valores por defecto

### Requirement: REQ-DON-014 · Asiento manual de donación
Las donaciones recibidas en dinero se registran con un asiento manual (`move_type = entry`) que el usuario marca como donación. El campo `is_donation` DEBE (MUST) verse siempre y ser editable solo en asientos manuales en borrador (de solo lectura en facturas, que lo toman del pedido). El partner de la compañía DEBE (MUST) asignarse a los apuntes **mientras el asiento es borrador** —al crear la línea (el cliente web envía `partner_id: False`), al marcar `is_donation` en un asiento existente y justo antes de publicar— y los apuntes que ya tienen partner se respetan. Publicar el asiento NO DEBE (MUST NOT) escribir nada en sus apuntes: un diario con "Bloquear asientos con hash" no permite editar el partner ni la etiqueta de un asiento publicado, y la referencia del asiento no se agrega a la etiqueta.

#### Scenario: Marcar un asiento nuevo como donación
- **Dado** un asiento manual nuevo
- **Cuando** el usuario abre el formulario
- **Entonces** puede marcar "Es Donación", y en una factura el campo no es editable

#### Scenario: Apuntes creados por el cliente web
- **Dado** un asiento de donación cuyos apuntes llegan con `partner_id: False`
- **Cuando** se guarda
- **Entonces** los apuntes quedan con el partner de la compañía, también los agregados después

#### Scenario: Marcar un asiento existente
- **Dado** un asiento manual con apuntes sin partner
- **Cuando** se marca `is_donation`
- **Entonces** los apuntes sin partner reciben el de la compañía; un asiento que no es donación no se toca

#### Scenario: Publicar en un diario con hash
- **Dado** un diario con "Bloquear asientos con hash" y un asiento de donación en borrador
- **Cuando** se publica
- **Entonces** se publica sin error y sus apuntes no se modifican (partner y etiqueta quedan como estaban)

### Requirement: REQ-DON-015 · Una donación sin pedido no se factura
En una salida de donación sin pedido (`is_donation and not sale_id`) el botón "Crear factura" (`show_create_invoice`) DEBE (MUST) estar oculto: facturarla emitiría una factura fiscal normal al beneficiario, sin marca de donación ni nota de crédito.

#### Scenario: Entrega de donación validada
- **Dado** una salida de donación sin pedido ya validada
- **Cuando** el usuario abre el picking
- **Entonces** no se ofrece "Crear factura"; la misma entrega sin la marca de donación sí lo ofrece

### Requirement: REQ-DON-016 · Recibo de donación de dinero
El recibo del asiento (`l10n_ve_donation.action_donation_receipt_account_move`) es el de una donación de dinero otorgada: DEBE (MUST) mostrar el monto en números, sin monto en letras (el bolívar primero y su equivalente con la tasa, REQ-DON-026), el concepto (las líneas de débito que no son de caja, banco ni por cobrar/pagar) y la referencia del asiento como observación; NO DEBE (MUST NOT) hablar de bienes. El asiento de valoración de una entrega por picking NO DEBE (MUST NOT) ofrecer el botón "Generate Donation Receipt", y `print_donation_receipt` DEBE (MUST) rechazarlo con un error que remite al recibo del picking (REQ-DON-006).

#### Scenario: Asiento manual con monto alterno
- **Dado** un asiento manual de donación otorgada publicado por 38.000,00 en bolívares, con tasa BCV 450
- **Cuando** se imprime el recibo
- **Entonces** muestra el monto, el equivalente en USD con la tasa BCV, el concepto y la referencia como observación, sin monto en letras y sin mencionar bienes

#### Scenario: Asiento sin monto alterno
- **Dado** un asiento de donación cuya moneda alterna es la de la compañía
- **Cuando** se imprime el recibo
- **Entonces** muestra solo el monto, sin equivalente ni tasa

#### Scenario: Asiento de valoración de una entrega por picking
- **Dado** el asiento de valoración de una entrega de donación validada
- **Cuando** el usuario abre el asiento
- **Entonces** no ve el botón "Generate Donation Receipt"; si se invoca la acción, falla con un error que indica imprimir el recibo del picking

### Requirement: REQ-DON-017 · Las donaciones no se listan en las guías de despacho
Una entrega con `is_donation` NO DEBE (MUST NOT) cumplir `match_guide_dispatch_domain`: el recibo de entrega de donación (REQ-DON-006) sustituye a la guía de despacho, así que la entrega no aparece en el listado de guías aunque su tipo de operación sea el de entregas estándar del almacén.

#### Scenario: Entrega de donación con el tipo de entrega estándar
- **Dado** una entrega de donación validada con el tipo de operación de entregas estándar de un almacén
- **Cuando** se calcula si entra en el listado de guías de despacho
- **Entonces** no entra; la misma entrega sin la marca de donación sí entra

### Requirement: REQ-DON-018 · Certificado de la recepción y Recibo de la entrega
El **Certificado de donación** es el documento de una donación RECIBIDA (lo recibe el donante) y el **Recibo de donación** el de una donación OTORGADA (lo recibe el beneficiario), en dinero (`account.move`) y en mercancía (`stock.picking`). `print_donation_certificate` imprime el certificado y `print_donation_receipt` el recibo; cada método DEBE (MUST) rechazar el documento de la otra dirección con un error que indica el que corresponde, y los botones se muestran según la dirección.

#### Scenario: Cada documento en su dirección
- **Dado** un asiento de donación recibida y uno de donación otorgada, publicados
- **Cuando** se imprime el certificado y el recibo de cada uno
- **Entonces** el certificado solo se imprime en la recibida y el recibo solo en la otorgada; el otro falla indicando el documento que corresponde

### Requirement: REQ-DON-019 · Recibo de donación estandarizado
El recibo DEBE (MUST) tener una estructura única para el dinero y la mercancía: encabezado de la compañía, número y fecha, datos del beneficiario (nombre, RIF o cédula, dirección y teléfono) (el RIF es el del contacto comercial: un contacto hijo usa el RIF y el prefijo de su empresa), monto con equivalente y tasa, concepto (en dinero, las líneas de gasto; en mercancía, la tabla de productos compartida con lote, vencimiento y costo), observaciones (referencia del asiento o motivo de donación), constancia de donación y firmas, en media hoja carta. Los elementos `donation_receipt_beneficiary_extra` y `donation_receipt_legal` DEBEN (MUST) existir para que otros módulos agreguen datos (paciente, texto legal) por herencia.

#### Scenario: Recibo de una entrega
- **Dado** una entrega de donación validada con un beneficiario y un motivo
- **Cuando** se imprime el recibo
- **Entonces** muestra al beneficiario, la tabla de productos con su total al costo y el motivo como observación

### Requirement: REQ-DON-020 · Cuentas y dirección de las donaciones recibidas
La compañía DEBE (MUST) poder configurar varias cuentas de ingresos de donaciones recibidas (`donation_income_account_ids`, también en los ajustes). Un asiento es una donación recibida (`_is_incoming_donation`, `is_incoming_donation`) si es un asiento manual (`entry`) marcado `is_donation` con alguna línea en una de esas cuentas; la dirección se decide por la cuenta y no por el diario. Una factura de donación no lo es, aunque use la misma cuenta. Sin cuentas configuradas ningún asiento es recibido y el comportamiento no cambia (la recepción de mercancía tampoco exige donante ni configuración contable, REQ-DON-024). Los ajustes solo admiten cuentas de ingresos de la compañía activa (`check_company` y dominio por compañía). Como la dirección se deduce de las cuentas, NO DEBE (MUST NOT) poder agregarse ni quitarse una cuenta que use algún asiento de donación publicado de la compañía: el documento de ese asiento cambiaría entre Certificado y Recibo.

#### Scenario: Con y sin cuentas
- **Dado** un asiento manual de donación con una línea en la cuenta de ingresos
- **Cuando** la compañía no tiene cuentas configuradas, y luego se configura esa cuenta
- **Entonces** el asiento no es una donación recibida, y después sí lo es

#### Scenario: Cambio de cuentas con asientos publicados
- **Dado** una donación recibida publicada con la cuenta de ingresos configurada
- **Cuando** se intenta quitar esa cuenta (o agregar la de una donación otorgada publicada)
- **Entonces** falla con un error que indica cuántos asientos la usan; los borradores y las cuentas sin uso no bloquean el cambio

### Requirement: REQ-DON-021 · Las líneas de una donación recibida llevan al donante
Las líneas de un asiento de donación recibida DEBEN (MUST) llevar al donante como contacto. `_check_partner_donation` (compañía en las líneas) y `_fill_donation_entry_line_partner` (relleno con la compañía al crear la línea, al marcar la donación y antes de publicar) NO DEBEN (MUST NOT) aplicarse a ellas; las donaciones otorgadas conservan el contacto de la compañía en las líneas. Cuando la cabecera y las líneas traen contactos distintos, el donante del certificado es el de la cabecera (comportamiento heredado de 17: solo se validan las líneas y `_get_donation_counterparty` toma primero la cabecera).

#### Scenario: Donante en las líneas
- **Dado** un asiento de donación recibida con el donante en sus líneas
- **Cuando** se guarda
- **Entonces** se acepta y las líneas conservan al donante; la misma entrega de líneas en una donación otorgada se rechaza

#### Scenario: Cabecera distinta del donante de las líneas
- **Dado** una donación recibida cuya cabecera es otro contacto que el de sus líneas
- **Cuando** se imprime el certificado
- **Entonces** nombra al contacto de la cabecera

### Requirement: REQ-DON-022 · Validación al publicar una donación recibida
Antes de publicar, `_check_incoming_donation_before_post` (punto de extensión) se ejecuta en `_post`, así que lo cubren `action_post`, la publicación automática y cualquier publicación directa, y DEBE (MUST) verificar que todas las líneas tengan contacto, distinto de la compañía, y que sea el mismo donante en todas. La validación corre con el asiento en borrador y NO DEBE (MUST NOT) escribir nada en él: funciona en diarios con "Bloquear asientos con hash".

#### Scenario: Líneas sin donante o con donantes distintos
- **Dado** un asiento de donación recibida con una línea sin contacto, o con la compañía, o con dos donantes
- **Cuando** se publica
- **Entonces** falla con un mensaje que indica el donante y el asiento sigue en borrador

### Requirement: REQ-DON-023 · Certificado de donación recibida en dinero
El certificado del asiento (`l10n_ve_donation.action_donation_certificate_account_move`) DEBE (MUST) declarar la recepción de "la suma de" el monto (REQ-DON-026) del donante (nombre, RIF o cédula del contacto comercial, domicilio y teléfono, `_get_donation_counterparty`: la cabecera o el contacto de las líneas), con descripción del uso y tipo de donativo en blanco, destino de la donación, fecha y firmas. Los elementos `donation_certificate_legal` (datos del representante legal de la compañía) y `donation_certificate_extra` DEBEN (MUST) existir como puntos de extensión.

#### Scenario: Certificado al donante
- **Dado** una donación recibida en dinero, publicada
- **Cuando** se imprime el certificado
- **Entonces** muestra al donante con su RIF y domicilio, la suma recibida y no menciona bienes

### Requirement: REQ-DON-024 · Recepción de donaciones de mercancía
Cuando la compañía tiene cuentas de donaciones recibidas (REQ-DON-020), una recepción de donación sin pedido (`is_donation`, entrante) DEBE (MUST) tener al donante ("Recibir de") para validarse; sin cuentas la recepción valida como antes, sin donante ni configuración contable. Con productos de valoración automatizada, `_get_donation_receipt_config_errors` (punto de extensión) DEBE (MUST) exigir, solo cuando la compañía tiene cuentas de donaciones recibidas, que el origen sea una ubicación de tipo Pérdida de inventario y que su cuenta de valoración sea una de ellas: el asiento de valoración (core 19: crédito = cuenta de la ubicación de origen cuando la tiene) queda Debe inventario / Haber ingreso por donación. Una entrega de donación NO DEBE (MUST NOT) tener como destino una ubicación cuya cuenta sea de donaciones recibidas. Un picking nuevo abierto desde la tarjeta de un tipo de donación queda marcado como donación.

#### Scenario: Recepción correcta
- **Dado** una recepción de un producto `real_time` desde "Donaciones recibidas" con la cuenta de ingresos como cuenta de valoración
- **Cuando** se valida
- **Entonces** el asiento de valoración acredita la cuenta de ingresos y debita el inventario

#### Scenario: Compañía sin cuentas de donaciones recibidas
- **Dado** una compañía sin cuentas de donaciones recibidas y una recepción de donación sin donante, desde cualquier origen
- **Cuando** se valida
- **Entonces** valida como una recepción normal, sin exigir donante ni configuración contable

#### Scenario: Configuración incoherente
- **Dado** una recepción cuyo origen no es de pérdida de inventario, no tiene cuenta, o tiene una que no es de donaciones recibidas
- **Cuando** se valida
- **Entonces** falla con un mensaje que indica qué corregir

### Requirement: REQ-DON-025 · Certificado de la recepción de mercancía
El certificado de una recepción (`l10n_ve_donation.action_donation_certificate_stock_picking`) DEBE (MUST) listar los productos con la tabla compartida (lote, vencimiento y costo desde `stock.move.value`) y el total al costo de todas sus líneas con su equivalente (`_get_donation_picking_amounts`): el total por la tasa guardada en el primer asiento de valoración publicado, o por la tasa de la fecha del documento cuando no hay asientos (sin tasa se omite el equivalente), de modo que una reimpresión da los mismos datos aunque el picking mezcle productos con y sin valoración automatizada. Bajo la tabla, que muestra el total en la moneda de la compañía, el "Equivalent value" DEBE (MUST) ser el valor en la otra moneda: el monto en bolívares cuando la compañía está en USD (como Higea) y el equivalente en USD cuando está en bolívares; el monto en bolívares nunca falta (REQ-DON-026). Las líneas se calculan una vez por documento (`_get_donation_goods_data`). El botón y `print_donation_certificate` se ofrecen solo en recepciones de donación `done` de una compañía con cuentas de donaciones recibidas (`has_donation_income_accounts`); sin cuentas la recepción es inerte y no tiene certificado.

#### Scenario: Certificado de una recepción
- **Dado** una recepción de donación validada
- **Cuando** se imprime el certificado
- **Entonces** muestra al donante, los productos con su total al costo y "los siguientes bienes"

#### Scenario: Compañía en USD con alterna en bolívares
- **Dado** una recepción de donación de una compañía en USD con alterna en bolívares
- **Cuando** se imprime el certificado
- **Entonces** bajo la tabla (en USD) se muestra el monto en bolívares como "Equivalent value" con la tasa BCV

#### Scenario: Compañía sin cuentas de donaciones recibidas
- **Dado** una recepción de donación `done` de una compañía sin cuentas de donaciones recibidas
- **Cuando** el usuario abre el picking o invoca `print_donation_certificate`
- **Entonces** no ve el botón y el método falla indicando que se deben configurar las cuentas

#### Scenario: Picking con productos de las dos valoraciones
- **Dado** una recepción con un producto de valoración automatizada (costo 10) y otro de valoración periódica (costo 5)
- **Cuando** se imprime el certificado
- **Entonces** el monto es 15 y el equivalente es 15 por la tasa del asiento de valoración

### Requirement: REQ-DON-026 · Monto y tasa de los documentos de donación
Los documentos DEBEN (MUST) mostrar el monto en bolívares primero (`_compute_donation_amounts`): la moneda de la compañía si está en bolívares, la alterna si la compañía está en otra moneda (como USD), con su equivalente en la otra moneda y la tasa BCV guardada en el asiento (bolívares por unidad de esa moneda), de modo que una reimpresión dé los mismos datos. La tasa DEBE (MUST) elegirse según cuál moneda es el bolívar: `foreign_rate` si la compañía está en bolívares y `foreign_inverse_rate` si la alterna lo es. Sin monto alterno o sin tasa se omite el equivalente.

#### Scenario: Compañía en USD con alterna en bolívares
- **Dado** una compañía en USD con alterna VEF y un monto de 84,44 USD (38.000,00 VEF)
- **Cuando** se imprime un documento
- **Entonces** el monto en bolívares va primero y la tasa es 450,0000 bolívares por USD, no su inversa

### Requirement: REQ-DON-027 · Beneficiario de una donación otorgada en dinero
En un asiento manual de donación otorgada (`is_donation`, `entry`, no recibida) el formulario DEBE (MUST) mostrar el contacto de la cabecera como "Beneficiary" (editable en borrador; no se muestra en las recibidas, donde el donante va en las líneas). Las líneas siguen con la compañía: las que copian el contacto de la cabecera al crearse (o al marcar la donación) se reemplazan por la compañía, y un contacto distinto en una línea sigue rechazándose (`_check_partner_donation`). El Recibo de donación DEBE (MUST) mostrar al beneficiario (nombre, RIF o cédula y dirección).

#### Scenario: Donación otorgada con beneficiario
- **Dado** un asiento manual de donación otorgada con un contacto en la cabecera y sin contacto en las líneas
- **Cuando** se guarda y se publica
- **Entonces** se acepta, la cabecera conserva al beneficiario, las líneas quedan con la compañía y el Recibo muestra al beneficiario

#### Scenario: Marcar la donación después
- **Dado** un asiento manual con un contacto en la cabecera y sin la marca de donación (sus líneas copiaron el contacto comercial de la cabecera)
- **Cuando** se marca "Es Donación"
- **Entonces** se acepta y las líneas quedan con la compañía; el reemplazo corre antes de escribir la marca porque la restricción corre dentro de la escritura

### Requirement: REQ-DON-028 · Guardas de impresión de los documentos
Los métodos `print_donation_receipt` y `print_donation_certificate` DEBEN (MUST) revisar el documento antes de imprimir, sin depender de la visibilidad de los botones: en `account.move`, que sea un asiento manual (`entry`) de donación publicado, el recibo de una otorgada y que no sea el asiento de valoración de una entrega, el certificado de una recibida; en `stock.picking`, que sea una donación sin pedido y `done`, el recibo de una entrega (saliente) y el certificado de una recepción (entrante). Cada negación DEBE (MUST) fallar con un error que indica el documento que corresponde. El asiento de reversión de otro (`reversed_entry_id` lleno) NO DEBE (MUST NOT) tener documento: copia la marca y las cuentas del original, pero los documentos pertenecen al original.

#### Scenario: Documentos que no son donación
- **Dado** una factura, un asiento normal, un asiento de donación en borrador y un picking de donación sin hacer
- **Cuando** se invoca el método de impresión
- **Entonces** falla con un error sin generar el documento

#### Scenario: Reversión de una donación
- **Dado** el asiento de reversión de una donación publicada (copia la marca y las cuentas del original)
- **Cuando** se invoca el método de impresión o se abre el formulario
- **Entonces** el método falla indicando que el documento es el del asiento original y los botones no se ofrecen; el original conserva su Recibo o Certificado

### Requirement: REQ-DON-036 · Acción nativa de Desechos sin el dominio de la versión 17
La versión 17 del módulo escribía el dominio `[('is_donation', '=', False)]` en la acción nativa `stock.action_stock_scrap` para separar los desechos de las donaciones por scrap. En 19 no hay donación por scrap ni campo `stock.scrap.is_donation`, y actualizar `stock` no limpia ese dominio porque su XML no lo declara. La migración `19.0.3.0.5` DEBE (MUST) vaciar el dominio de esa acción (como queda en una instalación nueva) solo si todavía es el que escribió el módulo; cualquier otro dominio NO DEBE (MUST NOT) tocarse.

#### Scenario: Base migrada desde la versión 17
- **Dado** que la acción de Desechos conserva `[('is_donation', '=', False)]` y abrir Inventario > Desechar o Fabricación > Desechar falla con `Invalid field stock.scrap.is_donation`
- **Cuando** se actualiza el módulo a `19.0.3.0.5`
- **Entonces** la acción queda sin dominio y los menús abren la lista de desechos

#### Scenario: Dominio puesto a propósito
- **Dado** que la acción de Desechos tiene otro dominio
- **Cuando** se actualiza el módulo
- **Entonces** el dominio se conserva

### Requirement: REQ-DON-037 · «Es Donación» solo donde corresponde
El campo `is_donation` del formulario de `account.move` DEBE (MUST) mostrarse solo en los asientos manuales (`move_type == 'entry'`) y en los documentos que ya están marcados como donación; en una factura, nota de crédito o nota de débito de cliente o de proveedor que no es donación NO DEBE (MUST NOT) aparecer. En un documento que no es asiento manual el campo es de solo lectura, y en el asiento manual solo se edita en borrador.

#### Scenario: Factura o nota normal
- **Dado** una factura de venta, una factura de proveedor o una nota de crédito o de débito que no es donación
- **Cuando** se abre
- **Entonces** «Es Donación» no aparece

#### Scenario: Factura y nota de crédito de una venta de donación
- **Dado** la factura de una venta de donación y su nota de crédito
- **Cuando** se abren
- **Entonces** «Es Donación» aparece marcado y de solo lectura

#### Scenario: Asiento manual
- **Dado** un asiento manual en borrador
- **Cuando** se abre
- **Entonces** «Es Donación» aparece y se puede editar, para registrar una donación en dinero

### Requirement: REQ-DON-038 · Tipos de donación fuera de los traslados normales
El selector «Tipo de operación» del formulario de traslados (`picking_type_domain`) NO DEBE (MUST NOT) ofrecer los tipos marcados `is_donation_picking_type` a un traslado que no es donación: un traslado hecho así no queda marcado como donación y se salta el destinatario, el motivo y los documentos. Un traslado que ya es donación (creado desde el menú Donaciones, desde la tarjeta de su tipo o desde un pedido de donación) DEBE (MUST) conservar la lista completa. Los tipos estándar, también los del almacén de donaciones, se siguen ofreciendo.

#### Scenario: Traslado normal
- **Dado** Inventario > Operaciones > Traslados > Nuevo
- **Cuando** se abre la lista «Tipo de operación», incluido «Buscar más…»
- **Entonces** no aparecen los tipos marcados como donación

#### Scenario: Menú Donaciones
- **Dado** el menú Donaciones
- **Cuando** se crea un traslado nuevo
- **Entonces** el selector ofrece solo los tipos marcados como donación y el traslado queda marcado como donación

#### Scenario: Traslado que ya es donación
- **Dado** un traslado marcado como donación
- **Cuando** se abre su formulario
- **Entonces** su tipo de donación sigue disponible

### Requirement: REQ-DON-039 · Formulario de donación por pasos y sin campos que no aplican
El formulario de un traslado que es donación (`is_donation`) NO DEBE (MUST NOT) mostrar «Es consignación», «Es devolución», «Es guía de despacho» ni «Fecha de Recepción», en ningún estado: una donación no es consignación, no se devuelve (REQ-DON-007), su certificado reemplaza a la guía de despacho y nadie la recibe después. Mientras la donación es un registro nuevo (sin guardar), el formulario DEBE (MUST) mostrar los campos por pasos, cada uno con lo que ya se puede llenar. Un traslado que no es donación NO DEBE (MUST NOT) cambiar. Ningún campo necesario para guardar o validar queda oculto en el paso en que se llena.

| Paso | Qué se ve |
|---|---|
| Al dar Nuevo | Tipo de operación, Fecha programada y Es Donación |
| Con el tipo | Entrega: Dirección de entrega, Ubicación de origen, Motivo de Donación y Motivo de traslado. Recepción: Recibir de y Ubicación de destino |
| Con la ubicación | Su dirección (Dirección de Origen o de Destino), solo si tiene una cargada |
| Con el destinatario o el donante (o, en una entrega, el motivo de donación) | Documento origen y las pestañas Operaciones, Información adicional y Nota |

#### Scenario: Donación nueva
- **Dado** Inventario > Operaciones > Traslados > Donaciones > Nuevo
- **Cuando** se abre
- **Entonces** solo se ven Tipo de operación, Fecha programada y Es Donación

#### Scenario: Entrega y recepción
- **Dado** una donación nueva
- **Cuando** se elige «Entrega de Donaciones»
- **Entonces** aparecen Dirección de entrega, Ubicación de origen, Motivo de Donación y Motivo de traslado «Donación»
- **Y** si se elige «Donaciones Recibidas» aparecen Recibir de y Ubicación de destino, sin los motivos

#### Scenario: Destinatario, donante o motivo
- **Dado** una donación nueva con el tipo elegido
- **Cuando** se elige el destinatario o el donante, o se escribe el motivo de una entrega
- **Entonces** aparecen Documento origen y las pestañas Operaciones, Información adicional y Nota, para poder cargar la mercancía

#### Scenario: Ubicación sin dirección
- **Dado** una ubicación sin dirección cargada
- **Cuando** se elige
- **Entonces** no aparece Dirección de Origen ni de Destino en blanco

#### Scenario: Donación ya guardada
- **Dado** una donación ya guardada, aunque sea un borrador sin destinatario ni motivo
- **Cuando** se abre
- **Entonces** se ve completa, como antes, sin «Es consignación», «Es devolución», «Es guía de despacho» ni «Fecha de Recepción»

#### Scenario: Traslado normal
- **Dado** Inventario > Operaciones > Traslados > Nuevo
- **Cuando** se abre
- **Entonces** se ve igual que antes, con «Es consignación» y «Es devolución»

### Requirement: REQ-DON-040 · Un asiento de valoración por cada traslado de donación
Al validar varios traslados de donación juntos (por ejemplo desde la lista de traslados), cada uno DEBE (MUST) generar su propio asiento de valoración, como si se validara solo: marcado `is_donation`, con solo los apuntes de su traslado y con el motivo del traslado como referencia (la recepción, que no tiene motivo, conserva el nombre del traslado). El core agrupa los movimientos validados juntos por compañía y contacto contable del traslado (`stock.move._create_account_move`), de modo que varios traslados con el mismo beneficiario, o todos sin beneficiario, quedaban en un solo asiento con los motivos mezclados, la sucursal de uno solo de ellos y sin poder revertir uno sin los demás. Las entregas que vienen de un pedido de donación siguen fuera de este flujo (REQ-DON-005). Los montos no cambian: el valor de cada movimiento se calcula antes de crear el asiento.

#### Scenario: Dos entregas al mismo beneficiario validadas juntas
- **Dado** dos entregas de donación para el mismo beneficiario, con motivos distintos
- **Cuando** se validan juntas desde la lista
- **Entonces** se generan dos asientos publicados y marcados `is_donation`, cada uno con los apuntes de su traslado y su motivo como referencia

#### Scenario: Dos entregas sin beneficiario
- **Dado** dos entregas de donación sin contacto, solo con motivo
- **Cuando** se validan juntas
- **Entonces** se generan dos asientos, cada uno con su motivo

#### Scenario: Una entrega y una recepción validadas juntas
- **Dado** una entrega y una recepción de donación con cuentas de recibidas
- **Cuando** se validan juntas
- **Entonces** son dos asientos: el de la recepción es una donación recibida y su referencia es el nombre del traslado

#### Scenario: Revertir uno del lote
- **Dado** dos donaciones validadas juntas y un Gestor de Donaciones
- **Cuando** revierte el asiento de una
- **Entonces** solo se crea esa reversión y el asiento de la otra queda intacto

#### Scenario: Entrega validada sola
- **Dado** una entrega de donación validada sola
- **Cuando** se revisa su asiento
- **Entonces** es uno solo, con su motivo en la referencia, igual que antes

### Requirement: REQ-DON-041 · Valor declarado de la mercancía recibida en donación
Cada línea de una recepción de donación de una compañía con cuentas de donaciones recibidas DEBE (MUST) llevar un valor unitario declarado (`stock.move.donation_price_unit`, en la unidad de medida de la línea y en la moneda de la compañía), y ese valor DEBE ser el valor del movimiento, de su asiento de valoración y del costo promedio. El valor se resuelve en `_get_value_from_quotation`, el lugar de la cadena de valoración del core donde va el precio de un documento (la orden de compra, en una compra): después del valor manual, las facturas de proveedor y la producción, y antes de las devoluciones y del costo del producto. Una recepción de donación con productos almacenables NO DEBE (MUST NOT) validarse con una línea sin valor declarado mayor que 0, salvo que la línea sea «Sin valor fiable» (REQ-DON-043). Al elegir el producto, el valor declarado se propone con el costo del producto, para cambiarlo por el del documento del donante. Dos líneas del mismo producto con distinto valor declarado NO DEBEN (MUST NOT) fusionarse. En una compañía sin cuentas de donaciones recibidas la recepción es una recepción normal: el valor declarado, el soporte y la marca «Sin valor fiable» NO DEBEN (MUST NOT) aceptarse en silencio, se rechazan al validar. Las devoluciones, las entregas de donación y las recepciones normales no cambian.

#### Scenario: Producto sin costo recibido con valor declarado
- **Dado** un producto nunca comprado (costo 0) y una recepción de donación de 10 unidades declaradas a 3.000, con su soporte
- **Cuando** se valida
- **Entonces** el movimiento vale 30.000, el asiento de donación es Debe Inventario y Haber la cuenta de donaciones recibidas por 30.000, y el costo promedio se recalcula con ese valor

#### Scenario: El valor declarado reemplaza el costo del producto
- **Dado** un producto con costo 5.000 y una recepción de 10 unidades declaradas a 4.000
- **Cuando** se valida
- **Entonces** el movimiento vale 40.000 y no 50.000

#### Scenario: Línea sin valor declarado
- **Dado** una línea con valor declarado vacío, 0 o negativo, que no es «Sin valor fiable»
- **Cuando** se intenta validar
- **Entonces** se rechaza con el aviso del valor unitario declarado de ese producto y el traslado no cambia de estado

#### Scenario: Unidad de medida distinta a la del producto
- **Dado** una línea de 1 docena declarada a 12.000
- **Cuando** se valida
- **Entonces** el movimiento vale 12.000, el valor declarado es por unidad de la línea

#### Scenario: Compañía sin cuentas de donaciones recibidas
- **Dado** una compañía sin cuentas de donaciones recibidas y una recepción con valor declarado
- **Cuando** se intenta validar
- **Entonces** se rechaza con el aviso de que esos campos solo son para una compañía que recibe donaciones

### Requirement: REQ-DON-042 · Soporte del valor declarado
Una recepción de donación con productos almacenables de una compañía con cuentas de donaciones recibidas DEBE (MUST) tener, para validarse, un tipo de soporte (`stock.picking.donation_support_type`: acta o carta de donación firmada, factura de compra del donante, cotización, lista de precios o avalúo) y al menos un documento adjunto (`donation_support_attachment_ids`). El avalúo es para activos fijos de valor significativo y es solo un tipo de soporte: no crea el activo fijo. Cualquier documento adjunto cumple, el módulo no valida su contenido. El soporte es por recepción, no por línea.

#### Scenario: Sin soporte
- **Dado** una recepción con valor declarado y sin tipo de soporte o sin documento adjunto
- **Cuando** se intenta validar
- **Entonces** se rechaza con el aviso de indicar el tipo de soporte y adjuntar el documento

#### Scenario: Más de un documento
- **Dado** una recepción con tipo de soporte y dos documentos adjuntos
- **Cuando** se valida
- **Entonces** se valida sin error

### Requirement: REQ-DON-043 · Línea sin valor fiable
Una línea de una recepción de donación PUEDE (MAY) marcarse «Sin valor fiable» (`donation_no_reliable_value`) con una justificación obligatoria (`donation_no_value_reason`): sus unidades entran al inventario con valor 0 y NO DEBEN (MUST NOT) generar asiento de valoración. La marca NO DEBE (MUST NOT) permitirse en un producto que se compra (`purchase_ok`), ni en uno que ya tiene costo y, o bien se costea con costo estándar, o bien tiene existencia (`standard_price` distinto de 0 y `cost_method = standard` o `qty_available` mayor que 0 en la compañía), porque las unidades sin valor diluirían el costo promedio o aparecerían valoradas al costo estándar sin asiento. En una recepción con líneas valoradas y líneas sin valor fiable, el asiento solo lleva las líneas valoradas.

#### Scenario: Unidades sin valor
- **Dado** una línea de 5 unidades «Sin valor fiable» con justificación, de un producto que no se compra
- **Cuando** se valida la recepción
- **Entonces** el stock sube 5, el movimiento vale 0 y la línea no tiene asiento

#### Scenario: Sin justificación
- **Dado** una línea «Sin valor fiable» con la justificación vacía o solo espacios
- **Cuando** se intenta validar
- **Entonces** se rechaza con el aviso de escribir la justificación

#### Scenario: Producto que se compra
- **Dado** una línea «Sin valor fiable» de un producto con «Puede comprarse»
- **Cuando** se intenta validar
- **Entonces** se rechaza con el aviso de que cambiaría su costo promedio

#### Scenario: Producto con existencia valorada
- **Dado** un producto que no se compra, con costo promedio 100 y 10 unidades en existencia, y una línea «Sin valor fiable» de 10 unidades
- **Cuando** se intenta validar
- **Entonces** se rechaza con el aviso de que ya tiene existencia valorada o costo estándar, y el costo sigue en 100

#### Scenario: Producto con costo estándar
- **Dado** un producto con costo estándar 100 y una línea «Sin valor fiable» de 5 unidades
- **Cuando** se intenta validar
- **Entonces** se rechaza con el mismo aviso, aunque no haya existencia

#### Scenario: Producto sin costo ni existencia
- **Dado** un producto que no se compra, sin costo y sin existencia
- **Cuando** se valida una línea «Sin valor fiable»
- **Entonces** las unidades entran con valor 0 y sin asiento

#### Scenario: Recepción mixta
- **Dado** una recepción con una línea valorada en 30.000 y otra «Sin valor fiable»
- **Cuando** se valida
- **Entonces** el asiento vale 30.000 y la segunda línea queda sin asiento

### Requirement: REQ-DON-044 · El certificado y el recibo muestran el valor declarado
El Certificado de Donación de una recepción valorada con el valor declarado DEBE (MUST) mostrar las columnas «Valor unitario declarado» y «Valor de la donación», con el total como «Valor de la donación»; una línea sin valor fiable se muestra como «Sin valor declarado». Una recepción validada antes de este cambio, sin valor declarado, y las entregas conservan «Costo unitario» y «Total al costo».

#### Scenario: Certificado de una recepción valorada
- **Dado** una recepción validada con 10 unidades declaradas a 3.000
- **Cuando** se imprime el Certificado
- **Entonces** muestra 3.000,00 como valor unitario declarado y 30.000,00 como valor de la donación, sin «Costo unitario»

#### Scenario: Recepción anterior al cambio
- **Dado** una recepción validada sin valor declarado
- **Cuando** se imprime el Certificado
- **Entonces** muestra «Costo unitario» con el valor con que se valoró

#### Scenario: Entrega
- **Dado** una entrega de donación
- **Cuando** se imprime su Recibo
- **Entonces** muestra «Costo unitario», igual que antes

### Requirement: REQ-DON-045 · Operaciones de donación al marcar el almacén
Al marcar un almacén como «Almacén de donación» (al crearlo o al editarlo) el sistema DEBE (MUST) crear dos ubicaciones de tipo `inventory` bajo la ubicación vista del almacén («Donaciones entregadas» y «Donaciones recibidas») y dos tipos de operación con `is_donation_picking_type`: «Entrega de Donaciones» (EDON, salida de la existencia hacia «Donaciones entregadas») y «Donaciones Recibidas» (RDON, entrada desde «Donaciones recibidas» hacia la existencia). El botón «Crear operaciones de donación» DEBE (MUST) completar lo que falte de un almacén ya marcado, reutilizando y reactivando lo existente, sin duplicar. Actualizar el módulo NO DEBE (MUST NOT) crear nada. Los tipos de operación y las ubicaciones creados NO llevan sucursal propia: la sucursal de los movimientos y de sus asientos sale del almacén de las ubicaciones del movimiento.

#### Scenario: Almacén nuevo marcado
- **Dado** un almacén nuevo con «Almacén de donación» marcado
- **Cuando** se guarda
- **Entonces** existen EDON y RDON con sus secuencias `<ALMACÉN>/EDON/` y `<ALMACÉN>/RDON/` y las dos ubicaciones de pérdida de inventario

#### Scenario: Botón sobre un almacén ya completo
- **Dado** un almacén marcado con sus tipos y ubicaciones
- **Cuando** se pulsa «Crear operaciones de donación»
- **Entonces** no se crea ni se duplica nada

### Requirement: REQ-DON-046 · Desmarcar el almacén de donación
El sistema DEBE (MUST) impedir desmarcar un almacén cuyos tipos de operación de donación tengan traslados que no estén hechos ni cancelados, sin importar las reglas de acceso del usuario. Al desmarcarlo sin pendientes DEBE (MUST) archivar los tipos de operación y SOLO las ubicaciones de donación que no tengan movimientos: una ubicación con movimientos queda activa, porque el cierre periódico de inventario del core busca las ubicaciones sin incluir las archivadas y las donaciones ya hechas quedarían fuera del cierre. Al volver a marcarlo DEBE (MUST) reactivar lo archivado sin duplicarlo.

#### Scenario: Traslado pendiente
- **Dado** un traslado de donación en borrador
- **Cuando** se desmarca el almacén
- **Entonces** se rechaza y todo sigue activo

#### Scenario: Ubicación con movimientos
- **Dado** una entrega de donación hecha
- **Cuando** se desmarca el almacén
- **Entonces** los tipos se archivan, «Donaciones entregadas» sigue activa y «Donaciones recibidas», sin movimientos, se archiva

### Requirement: REQ-DON-047 · Ubicaciones que sí son de donación
Un tipo de operación de donación existente SOLO DEBE (MUST) conservar como ubicación de donación una de tipo `inventory` que esté FUERA del almacén (las ubicaciones dentro de él se suman a «Cantidad a la mano»: lo recibido resta y lo entregado suma) y (a) sea una propia, creada bajo «Ajuste de inventario» con el nombre «<código del almacén> - Donaciones entregadas/recibidas», o (b) sea otra, compartida o no, pero con una cuenta que sea la configurada para donaciones (la de gasto para la entrega, la de ingreso para la recepción). Si apunta a otra (Partners/Vendors, Customers, «Inventory adjustment» genérica, o una sin cuenta o con una cuenta que no es de donaciones), el botón DEBE (MUST) darle la ubicación propia del almacén, NO DEBE (MUST NOT) reutilizar la otra ni asignarle una cuenta de donación, y el aviso DEBE (MUST) nombrar la ubicación rechazada. El botón DEBE (MUST) respetar sin cambios las ubicaciones aceptadas. Si el tipo de operación apunta a una ubicación de pérdida DENTRO del almacén, el botón DEBE (MUST) moverla bajo «Ajuste de inventario» (renombrada con el código del almacén) conservando sus cuentas y movimientos, sin crear otra. Al desmarcar, solo se archivan las ubicaciones propias sin movimientos; las compartidas nunca.

#### Scenario: Ubicación dentro del almacén
- **Dado** un almacén de donación cuya ubicación de entregadas está dentro del almacén
- **Cuando** se pulsa «Crear operaciones de donación»
- **Entonces** pasa a estar bajo «Ajuste de inventario» con su cuenta y sin duplicar, y recibir 10 y entregar 2 deja 8 en «Cantidad a la mano»

#### Scenario: Recepción con origen Vendors
- **Dado** un almacén marcado cuyo tipo RDON tiene como origen Partners/Vendors
- **Cuando** se pulsa «Crear operaciones de donación»
- **Entonces** el origen pasa a «Donaciones recibidas» del almacén y Vendors conserva su cuenta

### Requirement: REQ-DON-048 · Cuenta de las ubicaciones y aviso de configuración pendiente
Al crear una ubicación se copia la cuenta de la compañía del almacén: la cuenta de gasto de donaciones para la entrega y, para la recepción, la cuenta de donaciones recibidas solo cuando la compañía tiene exactamente una (con varias, la ubicación queda vacía y se avisa). El botón DEBE (MUST) completar una cuenta vacía y NO DEBE (MUST NOT) sobrescribir una que ya tenga valor; un cambio de cuenta en la compañía no se propaga a ubicaciones existentes, porque en valoración periódica cambiaría la cuenta de movimientos aún no cerrados. El almacén y las donaciones en borrador DEBEN (MUST) mostrar un aviso con botón a Ajustes cuando falte alguna cuenta de la compañía, cuando una ubicación no tenga cuenta, cuando la entrega apunte a una cuenta que no sea de gasto de donaciones o la recepción a una que no sea de donaciones recibidas, o cuando una ubicación no sea de donación. La regla de la cuenta de recibidas es nueva en este cambio y está pendiente de confirmación del responsable de la vertical contable.

#### Scenario: Cuenta vacía
- **Dado** una ubicación creada sin cuenta porque la compañía aún no la tenía
- **Cuando** se configura la compañía y se pulsa el botón
- **Entonces** la ubicación recibe la cuenta de la compañía

#### Scenario: Cuenta que ya no es la de la compañía
- **Dado** una ubicación de entrega con la cuenta A y una compañía que cambió su gasto a B
- **Cuando** se abre el almacén
- **Entonces** el aviso indica que la cuenta no es de gasto de donaciones y el botón no la cambia

### Requirement: REQ-DON-049 · Compañías hijas y valoración periódica
Las cuentas de donación usadas son las de la compañía del almacén, sin heredar las de la compañía matriz: un almacén de una compañía hija sin cuentas propias crea ubicaciones vacías y muestra el aviso. En valoración periódica la validación de una entrega de donación NO exige cuenta en la ubicación (REQ-DON-004); el aviso de configuración solo informa.

#### Scenario: Compañía hija sin cuentas
- **Dado** una compañía hija sin cuenta de gasto de donaciones
- **Cuando** se marca su almacén como de donación
- **Entonces** las ubicaciones se crean sin cuenta y el aviso pide la cuenta de gasto de la compañía

### Requirement: REQ-DON-050 · Cuenta de gasto por IVA de retiros por donación
La compañía DEBE (MUST) tener el ajuste «Cuenta de gasto por IVA de retiros por donación» (`res.company.donation_withdrawal_vat_account_id`), en «Ajustes de guía de despacho», que acepta una cuenta de cualquier tipo. El ajuste NO DEBE (MUST NOT) guardarse con una cuenta de IVA débito fiscal (las de las líneas de impuesto de los impuestos de venta de la compañía).

#### Scenario: Cuenta de gasto
- **WHEN** se elige una cuenta de gasto propia
- **THEN** se guarda

#### Scenario: Cuenta del IVA débito fiscal
- **WHEN** se elige la cuenta del IVA débito fiscal
- **THEN** no se guarda y el mensaje explica que el débito fiscal no se registraría

### Requirement: REQ-DON-051 · Valor de mercado de la entrega de donación
Cada línea de una entrega de donación sin venta DEBE (MUST) llevar el «Valor de mercado unitario» (`stock.move.donation_market_value`, en la unidad de la línea y la moneda de la compañía), propuesto con el precio de venta del producto al elegirlo y editable: guardar la entrega NO DEBE (MUST) devolverlo al precio de venta. La entrega NO DEBE (MUST NOT) validarse con una línea sin valor de mercado o con un valor menor que el costo unitario. El asiento de la donación y el recibo siguen al costo.

La validación DEBE (MUST) aplicarse a toda entrega de donación, se use o no «Crear factura», y el mensaje DEBE (MUST) indicar los montos en la moneda de la compañía, que la entrega no se valida hasta corregir el valor en la columna «Valor de mercado unitario» de la línea, y que el valor se propone con el precio de venta del producto.

#### Scenario: Valor de mercado menor que el costo
- **WHEN** se intenta validar una entrega con valor de mercado menor que el costo, aunque no se vaya a usar «Crear factura»
- **THEN** no se valida y el mensaje indica los dos montos, dónde corregirlo y que el valor se propone con el precio de venta

#### Scenario: Valor de mercado vacío
- **WHEN** se intenta validar una entrega con una línea sin valor de mercado
- **THEN** no se valida y el mensaje indica que es obligatorio en toda entrega de donación

#### Scenario: Valor propuesto
- **WHEN** se agrega un producto a la entrega
- **THEN** el valor de mercado es su precio de venta

### Requirement: REQ-DON-052 · Documento de retiro de inventario por donación
El botón «Crear factura» de una entrega de donación validada y sin venta DEBE (MUST) emitir una factura a nombre de la propia compañía (su razón social y RIF), con número de control, la leyenda «Retiro de inventario por donación», una línea por producto con cantidad, valor de mercado e impuesto del producto, y NO DEBE (MUST NOT) generar nota de crédito, ingreso por venta ni cuenta por cobrar abierta. DEBE (MUST) generar el asiento Debe cuenta configurada / Haber IVA débito fiscal por el IVA del retiro, aparte del asiento de la donación. El documento NO DEBE (MUST NOT) llevar costo de venta: la salida del inventario ya quedó en el asiento de la donación, así que el documento no DEBE (MUST NOT) volver a acreditar el inventario. Un producto exento DEBE (MUST) emitirse igual, sin asiento de IVA y sin tocar la cuenta configurada. Un producto gravado sin cuenta configurada NO DEBE (MUST NOT) crear el documento y el mensaje DEBE (MUST) pedir configurarla. Una entrega NO DEBE (MUST NOT) tener dos documentos de retiro vigentes. Validar la entrega por sí solo no emite el documento.

#### Scenario: Producto gravado al 16 %
- **WHEN** se valida una entrega de 2 u (costo 5.000, valor de mercado 20.000) y se usa «Crear factura»
- **THEN** el documento tiene base 40.000,00 e IVA 6.400,00, el asiento es Debe cuenta configurada 6.400,00 / Haber IVA débito fiscal 6.400,00 y el asiento de la donación sigue en 10.000,00

#### Scenario: Producto exento
- **WHEN** se crea el documento de un producto exento
- **THEN** sale con base exenta y el efecto neto en contabilidad es cero

#### Scenario: Sin costo de venta
- **WHEN** se crea el documento de retiro de un producto almacenable con valoración automática
- **THEN** no tiene líneas de costo de venta y el saldo del inventario no cambia respecto del asiento de la donación

#### Scenario: Botón en la entrega validada
- **WHEN** se valida una entrega de donación sin venta
- **THEN** el botón «Crear factura» aparece en la entrega hasta que se crea el documento de retiro

#### Scenario: Facturación automática
- **WHEN** corre la facturación automática de entregas pendientes (cron) y hay entregas de donación validadas
- **THEN** no se emite el documento de retiro: solo se emite con el botón «Crear factura»

#### Scenario: Entrega validada antes del valor de mercado
- **WHEN** una entrega de donación ya validada tiene una línea sin valor de mercado
- **THEN** el botón «Crear factura» no se muestra, porque solo produciría un error

#### Scenario: Varias entregas
- **WHEN** se usa «Crear factura» en varias entregas de donación a la vez
- **THEN** se devuelven los documentos de todas, no solo el último

#### Scenario: Sin usar el botón
- **WHEN** se valida una entrega y no se usa «Crear factura»
- **THEN** queda el asiento al costo y el recibo, y la salida no aparece en el Libro de Ventas

#### Scenario: Sin cuenta configurada
- **WHEN** se usa «Crear factura» con un producto gravado y sin cuenta configurada
- **THEN** no se crea y el mensaje pide configurarla

### Requirement: REQ-DON-053 · Libro de Ventas y recibo con el retiro
El documento de retiro DEBE (MUST) aparecer en el Libro de Ventas con su número de control, el RIF de la compañía, la base (valor de mercado) y el IVA, y el exento como venta interna no gravada. El saldo del mes de la cuenta configurada DEBE (MUST) ser igual al débito fiscal de los retiros. El recibo de donación DEBE (MUST) mantener sus montos al costo y, si hay documento de retiro, mostrar su referencia.

#### Scenario: Recibo con documento de retiro
- **WHEN** se imprime el recibo de una entrega con documento de retiro
- **THEN** los montos siguen al costo y se muestra la referencia del documento

#### Scenario: Retiro exento en el Libro de Ventas
- **WHEN** se genera el Libro de Ventas con la alícuota exenta configurada y un retiro exento de 900,00
- **THEN** el retiro aparece con su número de control, ventas totales 900,00 y ventas no gravadas 900,00, y suma 900,00 en «Ventas Internas no Gravadas»

### Requirement: REQ-DON-054 · Diario y referencia del documento de retiro
La compañía DEBE (MUST) poder elegir el «Diario del retiro por donación» (`res.company.donation_withdrawal_journal_id`, un diario de operaciones varias), en «Ajustes de guía de despacho», donde se registra el asiento de cierre del documento de retiro. Sin diario configurado DEBE (MUST) usarse el primer diario de operaciones varias de la compañía. El recibo DEBE (MUST) leer la referencia del documento mediante `donation_withdrawal_reference`, que un usuario de inventario sin acceso a contabilidad puede ver.

#### Scenario: Diario configurado
- **WHEN** se configura el diario y se crea el documento de retiro
- **THEN** el asiento de cierre queda en ese diario

#### Scenario: Usuario de inventario
- **WHEN** un usuario con solo permisos de inventario imprime el recibo de una entrega con documento de retiro
- **THEN** el recibo muestra la referencia del documento sin error de acceso
