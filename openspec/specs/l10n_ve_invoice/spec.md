# l10n_ve_invoice

## Purpose

Núcleo de facturación fiscal venezolana: asigna y controla el número de control (`correlative`) de las facturas, gestiona series de facturación y diarios de contingencia/débito, agrega las validaciones fiscales de confirmación (impuesto por línea, precio distinto de cero, máximo de productos, Notas de Crédito contra su factura origen), la forma libre de impresión y los libros fiscales de compras y ventas en Excel (`wizard.accounting.reports`). Extiende `account.move`, `account.journal`, `account.debit.note`, `ir.actions.report`, `res.company` y `res.config.settings`. Depende de `l10n_ve_accountant` (de donde consume `invoice_date_display`, `vat`, `tax_totals` extendido y la configuración de alícuotas por compañía), `l10n_ve_rate`, `l10n_ve_base`, `l10n_ve_contact`, `od_journal_sequence` y `account_debit_note`. El módulo `l10n_ve_igtf` extiende sus libros fiscales.

## Requirements

### Requirement: Asignación del número de control al publicar

Al publicar (`_post`) una factura de venta sin `correlative`, el sistema DEBE (MUST) asignarle el siguiente número de la secuencia `invoice.correlative` de la compañía (creándola con padding 5 si no existe), siempre que el diario sea de tipo `sale`, no sea de contingencia (o la facturación por series esté activa) y el tipo de impresión de la compañía no sea `fiscal` (`is_valid_to_sequence` y `get_sequence`).

#### Scenario: Publicación de factura de cliente

- **WHEN** se publica una factura de un diario de venta sin número de control
- **THEN** el campo `correlative` recibe el siguiente número de la secuencia `invoice.correlative`

#### Scenario: Impresora fiscal

- **WHEN** la compañía tiene tipo de impresión `fiscal`
- **THEN** la publicación no asigna número de control

### Requirement: Una sola secuencia de número de control activa por compañía

El sistema DEBE (MUST) impedir (`check_sequence_exists`, `ValidationError`) que una compañía tenga más de una secuencia `ir.sequence` activa con código `invoice.correlative`, tanto al crearla como al editarla o reactivarla; la validación cuenta con `sudo()` para ignorar la regla multicompañía, no aplica a otros códigos ni a secuencias inactivas ni a otra compañía. Como defensa para bases migradas que ya tengan duplicados, `get_sequence` DEBE (MUST) tomar la secuencia más antigua de la compañía en lugar de fallar con "Expected singleton".

#### Scenario: Segunda secuencia activa en la misma compañía

- **WHEN** se crea o reactiva una secuencia `invoice.correlative` y la compañía ya tiene otra activa
- **THEN** la operación es rechazada con un `ValidationError`

#### Scenario: Secuencia inactiva o de otra compañía

- **WHEN** se crea una secuencia `invoice.correlative` inactiva, o activa en otra compañía
- **THEN** la operación es aceptada

#### Scenario: Base migrada con secuencias duplicadas

- **WHEN** se publica una factura en una compañía que ya tiene dos secuencias `invoice.correlative` activas
- **THEN** `get_sequence` usa la secuencia más antigua y no lanza error

### Requirement: Series de facturación por diario

Cuando la compañía activa `group_sales_invoicing_series`, el número de control DEBE (MUST) obtenerse de la secuencia `series_correlative_sequence_id` configurada en el diario de la factura, lanzando un error si el diario no la tiene; activar o desactivar la opción en ajustes activa/desactiva la secuencia `series.invoice.correlative`.

#### Scenario: Diario sin secuencia de serie

- **WHEN** se publica una factura con series activas y el diario no tiene secuencia de serie
- **THEN** se lanza un error indicando que la secuencia de serie debe estar en el diario

#### Scenario: Diario con secuencia de serie

- **WHEN** el diario tiene su secuencia de serie configurada
- **THEN** el número de control se toma de esa secuencia

### Requirement: Aviso de configuración en el diario digital

El formulario de `account.journal` DEBE (MUST) mostrar un aviso con lo que le falta al diario para la facturación digital (`digital_invoice_warning`, calculado y sin guardar). El aviso NO DEBE (MUST NOT) impedir guardar el diario ni confirmar documentos, y NO DEBE (MUST NOT) aparecer en un diario que ninguna imprenta activa en su compañía procesa. Cada módulo de imprenta declara cuáles diarios son suyos y de cuáles diarios de banco o caja informa los cobros.

En un diario de venta digital avisa de:

- **Alícuotas del libro de ventas:** falta la general, la reducida o la extendida en la compañía. La reducida y la extendida no hacen falta si están ocultas, y la exenta nunca. En una sucursal del mismo RIF que su matriz se miran las de la matriz, que son las del libro consolidado.
- **Secuencia de notas de crédito:** el diario no tiene una propia, o tiene el mismo prefijo y el mismo sufijo que la de facturas, comparados como están escritos.

En un diario de banco o caja cuyos cobros se informan a la imprenta avisa de los métodos de pago entrantes sin cuenta de pago.

#### Scenario: Diario digital sin alícuotas

- **GIVEN** una compañía sin alícuota general, reducida ni extendida de ventas, y ninguna oculta
- **WHEN** se abre un diario de venta digital
- **THEN** el aviso nombra la compañía y las tres alícuotas que faltan
- **AND** el diario se puede guardar

#### Scenario: Alícuotas ocultas en el libro

- **WHEN** la compañía tiene la alícuota general y oculta la reducida y la extendida
- **THEN** el diario no muestra aviso por las alícuotas

#### Scenario: Notas de crédito con el nombre de las facturas

- **WHEN** la secuencia de notas de crédito tiene el mismo prefijo y sufijo que la de facturas
- **THEN** el aviso indica que una nota y una factura pueden llamarse igual, y desaparece al cambiar uno de los dos

#### Scenario: Diario nuevo sin guardar

- **WHEN** se crea un diario con secuencia propia de notas de crédito y todavía no se ha guardado
- **THEN** no se avisa por esa secuencia, porque se crea al guardar

#### Scenario: Método de pago sin cuenta

- **WHEN** un diario de caja cuyos cobros se informan a la imprenta tiene un método de pago entrante sin cuenta de pago
- **THEN** el aviso nombra el método y dice que sus pagos no generan asiento

#### Scenario: Diario que no es digital

- **WHEN** a un diario que no es digital le faltan alícuotas, secuencia o cuentas
- **THEN** no se muestra ningún aviso

### Requirement: Unicidad del número de control en ventas

El sistema DEBE (MUST) impedir que un documento de venta (`out_invoice`/`out_refund`) de un diario no de contingencia lleve un `correlative` que ya use otro documento de venta **publicado** de la misma compañía (constraint `_check_correlative`). La validación se aplica cualquiera sea el estado del documento que se guarda: solo el documento con el que se compara debe estar en `posted`.

La misma constraint también DEBE (MUST) impedir que se registre dos veces un documento de compra (`in_invoice`/`in_refund`) del mismo proveedor comercial (`commercial_partner_id`), en la misma compañía **o en cualquier sucursal de la misma compañía matriz** (`_get_repeated_vendor_bill`, clave en `_get_vendor_duplicate_key`):

- **Con número de control** (forma libre, imprenta digital o formatos de contingencia del proveedor): el `correlative` lo asigna una imprenta autorizada y es único por proveedor, así que es duplicado otro documento publicado del mismo proveedor con el mismo `correlative`, **sin importar el número de factura**.
- **Sin número de control**: las facturas de máquina o impresora fiscal no tienen número de control (Providencia SNAT/2011/00071) y el campo se deja vacío; no se escribe el serial de la máquina ni el número de factura. Es duplicado otro documento publicado del mismo proveedor, también sin número de control, con el mismo número de factura (`name`). Los borradores sin número (`/`) reciben el de la secuencia al publicarse y no se comparan.

El proveedor numera sus documentos sin importar qué sucursal los recibe y las sucursales comparten la identidad fiscal de la matriz. La búsqueda DEBE (MUST) hacerse con `sudo()` para que un usuario restringido a una sucursal detecte el duplicado cargado en otra. Una compañía independiente (otra matriz, otra identidad fiscal) no se compara. Solo cuentan los documentos publicados: borradores y cancelados no bloquean. La validación corre al guardar el número de control o, sin él, el número de factura (`_check_vendor_correlative_on_name`), y DEBE (MUST) correr también al confirmar (`_check_vendor_correlative_before_post`, en `_post` antes de publicar), también entre documentos confirmados en un mismo lote, para que el mensaje sea el de esta validación y no el del índice único de la base. No aplica a diarios de contingencia ni cambia la regla de ventas. Ventas y compras se validan por separado: un mismo `correlative` puede coincidir entre una factura de venta y una de compra sin conflicto.

#### Scenario: Número de control repetido

- **WHEN** se guarda una factura de venta cuyo `correlative` ya está en uso por otra factura publicada de la compañía
- **THEN** se lanza un error de validación indicando el número y la factura que lo usa

#### Scenario: Duplicado contra un borrador

- **WHEN** el `correlative` solo coincide con el de otro documento en borrador
- **THEN** el guardado se permite

#### Scenario: Número de control repetido en el mismo proveedor

- **WHEN** se guarda o confirma una factura de proveedor cuyo `correlative` ya está en uso por otra factura publicada del mismo proveedor comercial, aunque el número de factura sea distinto
- **THEN** se lanza un error de validación indicando el número de control y la factura que lo usa, y la factura queda en borrador

#### Scenario: Factura de máquina fiscal sin número de control

- **WHEN** se confirman dos facturas del mismo proveedor sin `correlative` y con distinto `name`
- **THEN** ambas se confirman sin error

#### Scenario: Factura de máquina fiscal cargada dos veces

- **WHEN** se confirma una factura de proveedor sin `correlative` cuyo `name` ya usa otra factura publicada del mismo proveedor, también sin `correlative`
- **THEN** se lanza un error de validación indicando la factura existente

#### Scenario: Borradores idénticos confirmados después

- **WHEN** dos borradores del mismo proveedor con el mismo `correlative` se confirman uno tras otro, o juntos
- **THEN** la confirmación del segundo (o la del lote) es rechazada

#### Scenario: Misma factura en otra sucursal

- **WHEN** se guarda o confirma una factura de proveedor con el mismo `correlative` que otra publicada del mismo proveedor en otra sucursal de la misma matriz, aunque el usuario no tenga acceso a esa sucursal
- **THEN** se lanza un error de validación indicando la factura existente

#### Scenario: Compañía independiente

- **WHEN** se confirma una factura de proveedor con el mismo `correlative`, o sin él con el mismo `name`, que otra publicada del mismo proveedor en una compañía que no pertenece a la misma matriz
- **THEN** la factura se confirma sin error

#### Scenario: Factura cancelada

- **WHEN** la factura con el mismo proveedor y `correlative` está cancelada
- **THEN** no cuenta como duplicado y la nueva se confirma

#### Scenario: Mismo número de control, proveedores distintos

- **WHEN** dos facturas de proveedores distintos comparten el mismo `correlative`
- **THEN** el guardado se permite, pues la unicidad se valida por proveedor

#### Scenario: Mismo número de control entre venta y compra

- **WHEN** una factura de venta y una factura de proveedor comparten el mismo `correlative`
- **THEN** el guardado se permite en ambas, pues la validación de ventas y compras es independiente

### Requirement: Correlativo en diarios de contingencia

En facturas de diarios de contingencia (`is_contingency` del `account.journal`), el `correlative` DEBE (MUST) ser obligatorio cuando la facturación por series no está activa, y único por diario entre los documentos de contingencia.

#### Scenario: Contingencia sin correlativo

- **WHEN** se guarda una factura de un diario de contingencia sin número de control y sin series activas
- **THEN** se lanza un error de validación exigiendo el correlativo

#### Scenario: Correlativo repetido en el diario

- **WHEN** dos facturas de contingencia del mismo diario tienen el mismo correlativo
- **THEN** se lanza un error indicando que debe ser único por diario

### Requirement: Compras internacionales usan la DUA como número de control

En facturas de un diario con `is_purchase_international` (de `l10n_ve_accountant`), el sistema DEBE (MUST) copiar `declaration_unique_of_customs` al campo `correlative` en la creación y en cada escritura; si el documento deja de ser internacional y el correlativo era la DUA, ambos campos se limpian.

#### Scenario: Registro de una importación

- **WHEN** se crea una factura de compra internacional con número de declaración de aduana y sin correlativo
- **THEN** `correlative` queda igual a `declaration_unique_of_customs`

### Requirement: Prohibición de líneas con subtotal cero o negativo

El sistema DEBE (MUST) impedir guardar facturas con líneas de producto cuyo
`price_subtotal` sea menor o igual a cero (constraint `_check_price_in_zero`),
exceptuando las líneas de descuento reconocidas por `_get_discount_lines`, las
secciones/notas y los flujos con contexto `from_pos` o `from_loyalty`. La
validación compara `price_subtotal` (no `price_unit`) para no dejar pasar
líneas cuyo `price_unit` sea positivo pero terminen en subtotal cero tras un
descuento no marcado como línea de descuento -- y, por esa misma comparación
`<= 0`, también bloquea cualquier línea de producto SUELTA con subtotal
NEGATIVO (no solo exactamente cero), aunque el mensaje de error hable solo de
"precio cero". No hay forma de crear una línea de producto con subtotal
negativo que no sea una línea de descuento reconocida -- para netear montos
de signo mixto bajo el mismo impuesto, la línea negativa debe ser una línea de
descuento real, no un producto suelto.

#### Scenario: Línea en cero

- **WHEN** se guarda una factura con una línea de producto a precio cero fuera de POS/lealtad
- **THEN** se lanza un error "An invoice cannot have a line with a price of zero"

#### Scenario: Línea de producto suelta con subtotal negativo

- **WHEN** se guarda una factura con una línea de producto (no una línea de
  descuento reconocida) cuyo `price_subtotal` es negativo (ej.
  `price_unit` negativo)
- **THEN** se lanza el mismo error "An invoice cannot have a line with a price of zero", aunque el subtotal no sea exactamente cero

#### Scenario: Línea de descuento

- **WHEN** la línea a precio no positivo es una línea de descuento reconocida
- **THEN** la factura se guarda sin error

### Requirement: Descuento por monto fijo en líneas de factura

La compañía DEBE (MUST) tener `discount_type` (Selection: `percent`/`amount`, default `percent`) que determina, de forma homogénea para todas las facturas y líneas del sistema (no por línea ni por documento), si `account.move.line` opera con el `discount` (%) nativo o con `discount_fixed` (monto fijo sobre el subtotal bruto de la línea, precisión "Product Price"). Cuando `discount_type = 'amount'` y la línea tiene `discount_fixed` distinto de cero (`account.move.line._uses_discount_fixed()`), la Base Imponible, los impuestos y el Total de la línea se calculan directamente a partir de `discount_fixed` — sin pasar por el campo `discount` (%) en ningún punto del cálculo:

- `account.tax._prepare_base_line_for_taxes_computation` inyecta el porcentaje exacto (`account.move.line._get_exact_discount_percentage()`, sin redondear a la precisión "Discount" de 2 decimales) en el `base_line` que arma el motor de impuestos, así que `_compute_totals` (price_subtotal/price_total) usa esa razón exacta.
- `l10n_ve_accountant._compute_foreign_subtotal` (foreign_subtotal/foreign_price_total) se sobreescribe con el mismo patrón, usando la misma razón exacta en vez de `discount`, para que el monto en moneda alterna no se desincronice del nativo.

El campo `discount` NUNCA se escribe ni se lee para este cálculo: se queda en su valor por defecto (0.0) mientras `discount_fixed` esté activo. Esto aplica sin importar el origen de la escritura de `discount_fixed` — formulario, `create()`/`write()` por código, importación, RPC — porque no depende de ningún onchange, sino de los `@api.depends("discount_fixed")` agregados a los computes de totales. La vista de factura muestra `discount_fixed` en vez de `discount` (`column_invisible`/`invisible` sobre `parent.discount_type`) según ese ajuste.

Un `discount_fixed` que alcance o supere el subtotal bruto de la línea (`price_unit * quantity`) DEBE (MUST) bloquear el guardado con un error en términos de monto fijo (no de porcentaje).

`discount` y `discount_fixed` son mutuamente excluyentes, decidido enteramente por `discount_type` de la compañía (no por comparación de valores anteriores): cualquier `create()`/`write()`/onchange del formulario que toque alguno de los dos campos fuerza el que NO corresponde al `discount_type` vigente a 0.0, en la misma operación. Con `discount_type = 'amount'`, `discount` siempre queda en 0.0 sin importar qué se intente escribir en él. Con `discount_type = 'percent'`, `discount_fixed` siempre queda en 0.0 sin importar qué se intente escribir en él.

#### Scenario: Modo amount fuerza discount a 0 sin importar qué se escriba

- **WHEN** la compañía tiene `discount_type = 'amount'` y una escritura toca `discount` o `discount_fixed` (por cualquier vía)
- **THEN** `discount` queda en 0.0 en esa misma operación, tenga o no un valor previo

#### Scenario: Modo percent fuerza discount_fixed a 0 sin importar qué se escriba

- **WHEN** la compañía tiene `discount_type = 'percent'` y una escritura toca `discount` o `discount_fixed` (por cualquier vía)
- **THEN** `discount_fixed` queda en 0.0 en esa misma operación, tenga o no un valor previo

#### Scenario: Ambos campos en la misma escritura

- **WHEN** se crea o escribe una línea fijando `discount` y `discount_fixed` distintos de cero en la misma operación, con la compañía en modo `amount`
- **THEN** `discount_fixed` conserva su valor y `discount` queda en 0.0 (el config decide, no el orden ni los valores dados)

#### Scenario: Escritura por cualquier vía aplica el descuento

- **WHEN** se crea o escribe una línea con `discount_fixed` distinto de cero, ya sea desde el formulario, `create()`/`write()` por código, o una importación
- **THEN** `price_subtotal`, `price_total`, `foreign_subtotal` y `foreign_price_total` reflejan el descuento fijo, y `discount` permanece en 0.0

#### Scenario: Base Imponible con descuento fijo y cantidad mayor a uno

- **WHEN** una línea tiene cantidad 2, precio unitario $50,00 e IVA 16%, y se ingresa un descuento fijo de $20,00
- **THEN** la Base Imponible queda en $80,00, el IVA en $12,80 y el Total en $92,80

#### Scenario: Exactitud incluso cuando el porcentaje equivalente no es exacto en 2 decimales

- **WHEN** una línea sin impuestos tiene precio unitario $333,33 y descuento fijo $25,55 (cuyo % equivalente, 7.6651...%, no es exacto a 2 decimales)
- **THEN** la Base Imponible queda en $307,78 exactos, sin el arrastre de redondeo que produciría convertir primero a un `discount` (%) de 2 decimales

#### Scenario: Descuento efectivo de la línea con descuento fijo

- **GIVEN** la compañía en modo `amount` y una línea de 3 × $50,00 con descuento fijo de $15,00
- **WHEN** `l10n_ve_accountant` reconstruye montos de la línea con `_get_effective_discount_percent()` (por ejemplo, el Detalle de ventas)
- **THEN** el porcentaje es el equivalente exacto del descuento fijo (10%), no el `discount` nativo (0)
- **AND** el Detalle de ventas muestra Bruto $150,00, Descuento $15,00 y Base $135,00

#### Scenario: `price_unit * quantity` en cero

- **WHEN** se calcula el porcentaje exacto con `price_unit * quantity` igual a cero
- **THEN** el resultado es 0.0, sin división por cero

#### Scenario: Descuento fijo igual o mayor al subtotal bruto de la línea

- **WHEN** se guarda una línea con `discount_fixed` mayor o igual a `price_unit * quantity`
- **THEN** se lanza un error de validación en términos de monto fijo, antes de intentar traducirlo a un porcentaje inválido

#### Scenario: Modo porcentaje activo

- **WHEN** la compañía tiene `discount_type = 'percent'`
- **THEN** la grilla de líneas de factura muestra únicamente `discount` (%), el cálculo nativo de Odoo no se altera, y `discount_fixed` no tiene ningún efecto aunque tenga un valor distinto de cero

### Requirement: Impuesto obligatorio por línea para confirmar

`action_post` DEBE (MUST) impedir confirmar facturas y notas (`out_invoice`, `in_invoice`, `out_refund`, `in_refund`) con alguna línea de producto sin impuestos (`tax_ids` vacío), excluyendo secciones y notas.

#### Scenario: Línea sin impuesto

- **WHEN** se confirma una factura con una línea de producto sin impuesto
- **THEN** se lanza un error de validación pidiendo agregar un impuesto a cada línea

### Requirement: Máximo de productos por factura

El sistema DEBE (MUST) impedir agregar a facturas de venta más líneas que el máximo configurado en `max_product_invoice` de la compañía (por defecto 23), mediante el onchange de `invoice_line_ids`.

#### Scenario: Factura con demasiadas líneas

- **WHEN** un usuario agrega más productos que el máximo configurado en una factura de venta
- **THEN** se lanza un error indicando el máximo de productos permitido

### Requirement: Validación de la Nota de Crédito contra su factura origen al publicar

Al publicar (`_post`) una Nota de Crédito (`out_refund`/`in_refund`) con `reversed_entry_id`, el sistema DEBE (MUST) validar sus líneas de producto contra las de la factura que revierte (`_check_refund_against_origin`); la validación NO se ejecuta al crear ni al editar el borrador. Un producto Almacenable o Consumible que la factura origen no tenga se rechaza; un producto de tipo Servicio ajeno al origen (conceptos financieros como pronto pago, descuento comercial o diferencial cambiario) se permite, sujeto al tope total del requirement siguiente; toda línea de producto sin `product_id` se rechaza. Secciones, subsecciones y notas se ignoran. Una Nota de Crédito sin `reversed_entry_id` no se valida.

#### Scenario: Producto presente en la factura origen

- **WHEN** se publica una Nota de Crédito cuyas líneas de producto son un subconjunto de los productos de su factura origen, dentro de los montos facturados
- **THEN** la Nota de Crédito se publica sin error

#### Scenario: Producto Almacenable/Consumible ajeno al origen

- **WHEN** se publica una Nota de Crédito con un producto Almacenable o Consumible que la factura origen nunca facturó
- **THEN** se lanza un error de validación indicando el producto y la factura origen

#### Scenario: Servicio ajeno al origen

- **WHEN** se publica una Nota de Crédito con un producto de tipo Servicio que la factura origen nunca facturó, sin superar el total facturado
- **THEN** la Nota de Crédito se publica sin error

#### Scenario: Línea sin producto

- **WHEN** se publica una Nota de Crédito con una línea de producto sin `product_id`
- **THEN** se lanza un error de validación pidiendo un producto en cada línea

#### Scenario: Edición del borrador

- **WHEN** se edita una línea de una Nota de Crédito en borrador dejándola fuera de lo permitido (producto ajeno o monto excedido)
- **THEN** la edición se guarda y el error se lanza al intentar publicarla

### Requirement: Monto acreditado contra la factura origen, contando las Notas de Crédito publicadas

Al publicar una Nota de Crédito con `reversed_entry_id`, el sistema DEBE (MUST) impedir que, para cada producto presente en el origen, lo acreditado por ella más lo acreditado por las demás Notas de Crédito del mismo tipo contra el mismo origen que estén **publicadas o se publiquen en la misma operación** supere lo facturado por ese producto en el origen; y, cuando la Nota de Crédito incluya servicios ajenos al origen, que el total acreditado (productos del origen, servicios ajenos y demás Notas de Crédito publicadas) supere el total facturado. Las Notas de Crédito en borrador que no se están publicando no cuentan. La comparación usa la precisión de redondeo de la moneda del documento.

#### Scenario: Nota de Crédito que excede lo facturado por sí sola

- **WHEN** una Nota de Crédito acredita por un producto más de lo facturado por ese producto en el origen
- **THEN** se lanza un error de validación indicando el producto, los montos y la factura origen

#### Scenario: Segunda Nota de Crédito que, sumada a una publicada, excede el origen

- **WHEN** ya existe una Nota de Crédito publicada contra el origen y se publica otra cuyo monto, sumado al ya acreditado, supera lo facturado
- **THEN** se lanza un error de validación indicando el monto ya acreditado por otras Notas de Crédito

#### Scenario: Dos Notas de Crédito publicadas en la misma operación

- **WHEN** se publican juntas dos Notas de Crédito contra el mismo origen que, sumadas, superan lo facturado
- **THEN** se lanza un error de validación

#### Scenario: Borrador olvidado

- **WHEN** existe una Nota de Crédito en borrador que por sí sola excede el origen y se publica otra que respeta el tope
- **THEN** la segunda se publica sin error; el borrador solo se valida cuando se intente publicar

#### Scenario: Servicio ajeno que excede el total facturado

- **WHEN** una Nota de Crédito con un servicio ajeno al origen hace que el total acreditado supere el total facturado
- **THEN** se lanza un error de validación indicando los montos y la factura origen

#### Scenario: Diferencia de redondeo

- **WHEN** el acumulado difiere de lo facturado solo por un arrastre menor a la precisión de la moneda
- **THEN** la Nota de Crédito se publica sin error

### Requirement: Borrador editable desde el asistente de reversión

El asistente "Nota de Crédito" > "Revertir" (`account.move.reversal.refund_moves`) DEBE (MUST) poder crear el borrador de la Nota de Crédito con las cantidades completas de la factura aunque, sumado a Notas de Crédito ya publicadas, exceda lo facturado, para que el usuario lo reduzca antes de publicar (Odoo 17+ no tiene botón de reembolso parcial).

#### Scenario: Segunda Nota de Crédito parcial sobre la misma factura

- **WHEN** una factura ya tiene una Nota de Crédito parcial publicada y el usuario usa "Revertir" de nuevo
- **THEN** se crea el borrador con las cantidades completas de la factura, sin error

#### Scenario: Borrador publicado sin reducir

- **WHEN** el usuario publica ese borrador sin reducir cantidades ni montos
- **THEN** se lanza el error de validación de monto acreditado

#### Scenario: Borrador reducido

- **WHEN** el usuario reduce la cantidad del borrador de modo que el acumulado no supere lo facturado y lo publica
- **THEN** la Nota de Crédito se publica sin error

### Requirement: Exención de la validación por registro

La validación DEBE (MUST) consultar por cada Nota de Crédito `_l10n_ve_skip_refund_origin_validation()`, que por defecto devuelve verdadero solo si la clave de contexto `l10n_ve_skip_refund_origin_validation` está activa **al publicar** (no basta con haberla usado al crear). Los módulos que generan Notas de Crédito con un producto propio PUEDEN (MAY) sobrescribirlo para eximirlas por un campo guardado (p. ej. `l10n_ve_donation` con `is_donation`). La clave de contexto es de uso interno, no se expone en la UI.

#### Scenario: Clave de contexto activa al publicar

- **WHEN** una Nota de Crédito con un producto ajeno al origen se publica con el contexto `l10n_ve_skip_refund_origin_validation=True`
- **THEN** la validación de producto y monto no se ejecuta

#### Scenario: Clave de contexto solo al crear

- **WHEN** la Nota de Crédito se creó con la clave de contexto pero se publica en una llamada posterior sin ella, y ningún módulo la exime por el hook
- **THEN** la validación se ejecuta al publicar

### Requirement: Fecha de factura no posterior a la fecha contable en compras

La configuración `block_invoice_display_date_upper_than_date` (modelo `res.company`, Ajustes de facturación) DEBE (MUST) estar **encendida por defecto** (`default=True`) y en todas las compañías existentes (migración `19.0.1.0.25`). Con ella encendida, el sistema DEBE impedir en documentos de compra (facturas, notas y recibos de proveedor) que `invoice_date_display` sea mayor que la fecha contable `date`, es decir, que la fecha contable sea menor que la fecha de la factura (constraint `_check_invoice_date_display_purchases`).

La opción de apagarla existe solo por criterio del consultor, para ajustes o casos puntuales del cliente; no es un modo de operación normal. Los documentos de venta no se ven afectados.

#### Scenario: Fecha contable anterior a la fecha de la factura

- **WHEN** se guarda una factura de proveedor con fecha contable anterior a su fecha de factura y la configuración encendida
- **THEN** se lanza un error "The invoice date cannot be greater than the accounting date."

### Requirement: Solo documentos contables confirmados se imprimen

`ir.actions.report` DEBE (MUST) filtrar las impresiones (PDF y HTML) de `account.move` a documentos en estado `posted`, lanzando un error cuando ningún documento seleccionado cumple la condición. La restricción NO DEBE (MUST NOT) aplicarse a otros modelos: en particular `sale.order`, cuyas cotizaciones se imprimen y se envían por correo estando en borrador.

#### Scenario: Imprimir factura en borrador

- **WHEN** se solicita el PDF de una factura no publicada
- **THEN** se lanza un error indicando que solo se imprimen documentos publicados

#### Scenario: Imprimir o enviar una cotización en borrador

- **WHEN** se solicita el reporte de una orden de venta en estado `draft` (por el botón Imprimir o por el adjunto que genera el diálogo de envío de correo)
- **THEN** el reporte se genera normalmente, sin restricción alguna

### Requirement: Registro de la fecha-hora de emisión

Al crear un documento o al cambiar su `invoice_date_display`, el sistema DEBE (MUST) almacenar en `invoice_date_display_datetime` esa fecha combinada con la hora local actual, y limpiarlo cuando la fecha se vacía. Día y hora DEBEN (MUST) salir de la misma zona horaria: la del contexto o la del usuario, la misma que usa `context_today` para el default de `invoice_date_display`. Si el documento se crea sin fecha se toma la de hoy en esa zona horaria. El valor se guarda en UTC, como todo `Datetime`, de modo que al mostrarlo en hora local el día coincide con `invoice_date_display`. Un `write()` que no cambia `invoice_date_display` NO DEBE (MUST NOT) cambiar la hora. Al instalar el módulo, el `post_init_hook` completa los documentos sin fecha-hora con el mismo cálculo, en la zona horaria de la compañía (`America/Caracas` si no tiene).

#### Scenario: Establecer la fecha de factura

- **WHEN** se crea una factura con `invoice_date_display`
- **THEN** `invoice_date_display_datetime` queda con esa fecha y la hora local del momento del registro

#### Scenario: Registro después de las 20:00 en Venezuela

- **WHEN** un usuario con zona horaria `America/Caracas` registra una factura el 14/09 a las 22:30 (15/09 02:30 UTC)
- **THEN** `invoice_date_display_datetime` muestra 14/09 22:30 en hora local, no 13/09

#### Scenario: Fecha retroactiva

- **WHEN** ese mismo usuario registra una factura con fecha 10/09
- **THEN** `invoice_date_display_datetime` muestra 10/09 22:30 en hora local

#### Scenario: Registros guardados con el día anterior

- **WHEN** se actualiza el módulo a `19.0.1.0.27` y hay documentos cuyo `invoice_date_display_datetime`, en la zona horaria de su compañía (`America/Caracas` si no tiene), cae en un día distinto de `invoice_date_display`
- **THEN** se les pone el día de `invoice_date_display` conservando la hora local, y el resto de los documentos no se toca

### Requirement: Período fiscal según tipo de contribuyente

El campo `entry_in_period` DEBE (MUST) indicar si un documento entra en el período fiscal vigente: los documentos de compra no cancelados (`in_invoice`, `in_refund`, `in_receipt`) siempre entran; los de venta (`out_invoice`, `out_refund`) entran cuando su `invoice_date` pertenece al mismo mes y año del límite del período **y** no es posterior a ese límite, donde el límite es el día 15 para contribuyentes especiales antes del 15 y el último día del mes en el resto de casos (`_get_period_limit`), excluyendo para especiales los documentos de la primera quincena cuando el límite ya pasó al fin de mes. El tipo de contribuyente se lee de la compañía activa (`self.env.company.taxpayer_type`), no de la compañía del documento, y todo documento en estado `cancel` o de otro tipo de movimiento queda en falso.

#### Scenario: Contribuyente especial en la primera quincena

- **WHEN** la compañía es contribuyente especial, hoy es antes del día 15 y la factura de venta tiene fecha dentro de la primera quincena del mes
- **THEN** `entry_in_period` es verdadero

#### Scenario: Documento cancelado

- **WHEN** el documento está en estado `cancel`
- **THEN** `entry_in_period` es falso

### Requirement: Advertencia de Nota de Débito de proveedor fuera del período fiscal

El wizard `account.debit.note` DEBE (MUST) exponer `l10n_ve_out_of_fiscal_period_warning` (booleano, solo advertencia -- nunca bloquea la creación), verdadero cuando entre las facturas de proveedor (`in_invoice`) seleccionadas (`move_ids`) alguna tiene su `invoice_date_display` en un mes/año distinto al de la fecha de la Nota de Débito elegida en el wizard (`date`). La comparación usa `invoice_date_display` de la factura origen -- su fecha fiscal real -- y no `date` (fecha contable, que solo se DERIVA de `invoice_date_display` vía `_get_accounting_date_source` de `l10n_ve_accountant` y puede quedar posterior si el documento se contabiliza después de emitido). Documentos de venta (`out_invoice`/`out_refund`) nunca disparan la advertencia.

Desde el ticket 15594 la fecha del wizard sigue siendo editable (por defecto hoy) pero solo admite fechas entre la del documento origen y hoy; la advertencia aplica dentro de ese rango.

#### Scenario: Nota de Débito de proveedor en el mismo período que la factura

- **WHEN** se abre el wizard de Nota de Débito sobre una factura de proveedor y la fecha elegida cae en el mismo mes/año que `invoice_date_display` de esa factura
- **THEN** `l10n_ve_out_of_fiscal_period_warning` es falso

#### Scenario: Nota de Débito de proveedor en un período distinto

- **WHEN** la fecha elegida en el wizard cae en un mes/año distinto al de `invoice_date_display` de la factura de proveedor
- **THEN** `l10n_ve_out_of_fiscal_period_warning` es verdadero y el formulario del wizard muestra un aviso, sin impedir crear la nota

#### Scenario: La advertencia ignora la fecha contable de la factura, no su fecha fiscal

- **WHEN** la factura de proveedor fue emitida (`invoice_date_display`) en un mes pero contabilizada (`date`) en otro, y la Nota de Débito se fecha en el mes de emisión
- **THEN** `l10n_ve_out_of_fiscal_period_warning` es falso, porque la comparación usa `invoice_date_display`, no `date`

### Requirement: Fechas de la Nota de Débito respecto a su documento origen

Una Nota de Débito es la misma transacción que su origen. Al crearla (`account.debit.note.create_debit`, `_prepare_default_values`), el sistema DEBE (MUST):

- Tomar `invoice_date` (la "Fecha de Tasa" redefinida por `l10n_ve_accountant`/`l10n_ve_invoice`) siempre del documento origen, nunca del wizard.
- Tomar `invoice_date_display` y `date` de la fecha del wizard (`date`), que por defecto es hoy (`fields.Date.context_today`) y es editable.
- Excepción en compras: si la compañía activa «En compras, la fecha de factura sigue a la fecha de tasa» (`l10n_ve_purchase_date_follows_rate`) y el origen es un documento de compra con `invoice_date` igual a `invoice_date_display`, la nota toma como `invoice_date_display` la fecha de tasa del origen (`account.move._l10n_ve_manual_note_document_date`); `date` sigue siendo la del wizard. Las notas que otros módulos crean por código con el contexto `l10n_ve_note_keeps_document_date` (IGTF) conservan la fecha del wizard.
- Validar con `account.move._l10n_ve_check_note_date` (definido en `l10n_ve_accountant`) que esa fecha no sea anterior a `invoice_date_display` del origen (con `date` como resguardo) ni posterior a hoy; de lo contrario lanza `ValidationError`.
- Emitirse contra UN solo documento: `UserError` si el wizard recibe más de uno, tanto en `default_get` como en `create_debit`.

Aplica a cualquier documento facturable (`is_invoice(include_receipts=True)`), de cliente y de proveedor. Ticket #15594.

#### Scenario: Fecha de la nota entre el origen y hoy

- **WHEN** se crea una Nota de Débito con una fecha entre la del documento origen y hoy, ambas inclusive
- **THEN** `invoice_date_display` y `date` de la nota son esa fecha e `invoice_date` es la del origen

#### Scenario: Fecha por defecto del wizard

- **WHEN** se abre el wizard de Nota de Débito
- **THEN** `date` es hoy según la zona horaria del usuario

#### Scenario: Fecha anterior al origen

- **WHEN** la fecha del wizard es anterior a la fecha del documento origen
- **THEN** `create_debit` lanza `ValidationError` y no se crea ninguna nota

#### Scenario: Fecha futura

- **WHEN** la fecha del wizard es posterior a hoy
- **THEN** `create_debit` lanza `ValidationError` y no se crea ninguna nota

#### Scenario: Wizard sobre varias facturas

- **WHEN** se abre o ejecuta el wizard de Nota de Débito con más de un documento seleccionado
- **THEN** se lanza `UserError` y no se crea ninguna nota

#### Scenario: Nota manual de compra con la fecha de factura que sigue a la tasa

- **GIVEN** la compañía con `l10n_ve_purchase_date_follows_rate` activo y una factura de proveedor con fecha de tasa y fecha de factura iguales
- **WHEN** se crea la nota desde la factura con una fecha de wizard posterior
- **THEN** la nota queda con `invoice_date` e `invoice_date_display` iguales a la fecha de tasa de la factura y `date` igual a la del wizard

#### Scenario: Nota de compra que conserva la fecha del wizard

- **WHEN** la factura de proveedor tiene la fecha de tasa distinta de la de factura, el ajuste está apagado o la nota la crea IGTF con `l10n_ve_note_keeps_document_date`
- **THEN** `invoice_date_display` de la nota es la fecha del wizard, como antes

### Requirement: Una nota se emite contra una sola factura

Por regla contable venezolana, cada Nota de Crédito o de Débito DEBE (MUST) estar ligada a UNA sola factura (o documento facturable) y no a varias. Los wizards `account.move.reversal` (`l10n_ve_accountant`) y `account.debit.note` (`l10n_ve_invoice`) lanzan `UserError` si reciben más de un documento, tanto en `default_get` como al ejecutar. Esto difiere del núcleo, que crea una nota por cada factura seleccionada; aquí se rechaza la selección múltiple para que el usuario emita las notas una por una.

#### Scenario: Wizard sobre varias facturas

- **WHEN** se abre o ejecuta el wizard de NC o de ND con más de un documento facturable seleccionado
- **THEN** se lanza `UserError` y no se crea ninguna nota

### Requirement: Fecha de tasa de la nota bloqueada en el formulario

En el formulario de `account.move`, `invoice_date` (fecha de tasa) DEBE (MUST) ser de solo lectura cuando el documento tiene `reversed_entry_id` o `debit_origin_id` (ver `l10n_ve_accountant`). `invoice_date_display` sigue editable en borrador, con las mismas cotas que el wizard (origen..hoy), validadas al confirmar.

#### Scenario: Nota en borrador

- **WHEN** se abre en borrador una Nota de Crédito o de Débito creada desde su wizard
- **THEN** la "Fecha de tasa" se muestra de solo lectura y la fecha del documento es editable

### Requirement: Próxima cuota por vencer

El campo `next_installment_date` DEBE (MUST) calcularse como el menor `date_maturity` mayor o igual a hoy entre las líneas `payment_term` del documento; sin líneas de término de pago, toma `invoice_date_due`.

#### Scenario: Factura con cuotas futuras

- **WHEN** una factura tiene líneas de término de pago con vencimientos pasados y futuros
- **THEN** `next_installment_date` es el primer vencimiento igual o posterior a hoy

### Requirement: La nota de débito se identifica por el documento

`account.move._is_debit_note()` DEBE (MUST) devolver verdadero solo para una factura (`out_invoice`, `in_invoice`) con `debit_origin_id`, sin importar el diario, y falso para cualquier otro documento, incluidas las notas de crédito y las facturas sin origen de un diario con `is_debit`. Todas las ND de la localización nacen con `debit_origin_id`: el botón «Nota de débito», las de IGTF (`l10n_ve_igtf_note_debit`) y las de diferencial cambiario (`l10n_ve_exchange_difference`). El indicador «Es débito» del diario no identifica el documento: el diferencial cambiario exige un diario de ventas marcado y la ND nativa nace en el diario de su factura. Los libros (`wizard.accounting.reports._is_debit_note`), la forma libre, el título del PDF estándar y los comprobantes y el TXT de retenciones (`l10n_ve_payment_extension`) DEBEN decidir «es ND» con este método. El campo almacenado `is_debit_journal` no cambia: lo siguen usando las vistas y la impresión fiscal. Origen: ticket #16372 de 19, con la regla de 20 de C-175.

#### Scenario: Forma libre de una factura en un diario marcado «Es débito»

- **WHEN** se imprime la forma libre de una factura de cliente sin `debit_origin_id` de un diario con `is_debit`
- **THEN** el título es «FACTURA» y el encabezado muestra el número de factura, sin datos de factura afectada

#### Scenario: Forma libre de una nota de débito

- **WHEN** se imprime la forma libre de una ND con `debit_origin_id`, en cualquier diario
- **THEN** el título es «NOTA DE DÉBITO» y el encabezado muestra la factura afectada, su número de control, su fecha y su total

#### Scenario: Título del PDF estándar de una ND de proveedor

- **WHEN** se imprime el PDF estándar (`account.report_invoice_document`) de una ND de proveedor
- **THEN** el título es «Vendor Debit Note» («Nota de débito de proveedor» en es_VE); la factura de proveedor normal conserva el título del núcleo con su traducción

### Requirement: Control de copias de la forma libre

`print_invoice_free_form` DEBE (MUST) incrementar `free_form_copy_number` en cada impresión y devolver la descarga del adjunto principal cuando ya existe, generando el reporte QWeb solo la primera vez; el adjunto principal del documento solo puede establecerse cuando `free_form_copy_number` es al menos 1 y aún no existe (`_message_set_main_attachment_id`), y el envío por correo (`action_invoice_sent`) también incrementa el contador.

#### Scenario: Reimpresión de la forma libre

- **WHEN** se vuelve a imprimir una factura que ya tiene adjunto principal
- **THEN** se descarga el mismo adjunto en lugar de regenerar el reporte

### Requirement: Dominio de los libros fiscales

El wizard `wizard.accounting.reports` DEBE (MUST) seleccionar para el libro los documentos de las compañías del alcance del libro (`report_company_ids`, ver «Alcance del libro con sucursales nativas») con estado `posted` o `cancel`, fecha contable dentro del rango solicitado, y tipo según el libro (`out_invoice`/`out_refund` para ventas; `in_invoice`/`in_refund`/`in_debit` para compras), ordenados por fecha de documento (`invoice_date_display`); en ventas, los documentos de un mismo día se desempatan por fecha-hora de registro (`invoice_date_display_datetime`) y luego por `id`, de modo que el orden es estable entre generaciones aunque las facturas se modifiquen después de publicarse; `l10n_ve_iot_mf` usa el mismo criterio; cuando todas las columnas internacionales están ocultas por configuración, el libro de compras excluye los diarios internacionales. El libro de ventas DEBE (MUST) exigir `correlative` asignado (distinto de `/` y de vacío): las ventas sin número de control son las de máquina fiscal, que `l10n_ve_account_mf` reporta aparte. El libro de compras NO DEBE (MUST NOT) exigirlo: las facturas de proveedor de máquina fiscal no tienen número de control (Providencia SNAT/2011/00071) y entran con la columna «N° de control» en blanco.

#### Scenario: Generación del libro de ventas

- **WHEN** se genera el libro de ventas de un período
- **THEN** solo aparecen documentos de venta publicados o anulados con número de control dentro del rango de fechas

#### Scenario: Factura de proveedor de máquina fiscal en el libro de compras

- **WHEN** se genera el libro de compras y hay una factura de proveedor publicada sin número de control
- **THEN** la factura aparece en el libro con la columna «N° de control» en blanco

#### Scenario: Varias facturas de venta del mismo día

- **WHEN** se genera el libro de ventas y hay varias facturas con la misma fecha de documento, algunas modificadas después de publicarse (pago, digitalización)
- **THEN** salen ordenadas por la fecha-hora en que se registraron y luego por `id`, y el orden se repite igual en cada generación

### Requirement: Alcance del libro con sucursales nativas

El wizard `wizard.accounting.reports` DEBE (MUST) detectar las sucursales nativas de Odoo (compañías descendientes por `parent_id`) de la compañía activa que comparten su RIF —una sucursal sin RIF propio se considera el mismo contribuyente— y exponer `has_branches`. Cuando `has_branches` es verdadero, el wizard DEBE (MUST) mostrar el campo `branch_scope` con tres valores: `all` (consolidado: la matriz y todas sus sucursales del mismo RIF; valor por defecto), `main` (solo la compañía activa, excluyendo sus sucursales) y `branch` (una sucursal elegida en `branch_company_id`, obligatoria en ese caso y obligatoriamente del mismo RIF). Sin sucursales del mismo RIF el selector DEBE (MUST) permanecer oculto y el libro se genera solo con la compañía activa. Las compañías hijas con RIF distinto NO DEBEN (MUST NOT) incluirse nunca. `report_company_ids` se limita a las compañías a las que el usuario creador del wizard tiene acceso. Los libros consolidados conservan por línea el número de factura y de control de cada sede, ordenan por fecha del documento con una sola numeración de operación y calculan el resumen sobre el total consolidado; el encabezado (razón social, RIF y dirección) y la configuración de alícuotas son los de la compañía del wizard (la matriz), salvo en el alcance `branch`, donde el encabezado es el de la sucursal.

#### Scenario: Libro consolidado desde la matriz

- **WHEN** se genera el libro con la matriz activa y alcance `all`
- **THEN** aparecen los documentos de la matriz y de sus sucursales del mismo RIF, con sus números de control originales, ordenados por fecha, y las compañías con otro RIF quedan excluidas

#### Scenario: Solo la matriz o una sucursal

- **WHEN** el alcance es `main` o `branch`
- **THEN** el libro contiene únicamente los documentos de la matriz, o de la sucursal elegida, respectivamente

#### Scenario: Sucursal activa sin hijos

- **WHEN** la compañía activa es una sucursal sin sucursales propias
- **THEN** el selector de alcance no se muestra y el libro contiene solo sus documentos

### Requirement: Documento sin fecha bloquea el libro

Si un documento seleccionado para el libro no tiene `invoice_date_display`, la generación DEBE (MUST) detenerse con un error que identifica el documento y su id.

#### Scenario: Factura sin fecha de documento

- **WHEN** el libro incluye un documento sin fecha de documento
- **THEN** se lanza un error indicando el nombre y el id del documento

### Requirement: Clasificación de documentos y tipo de transacción en los libros

Cada línea del libro DEBE (MUST) clasificar el documento como FAC (facturas), NC (notas de crédito) o ND (notas de débito) por el documento mismo y no por el diario: NC es una reversión (`out_refund`, `in_refund`), ND una factura con `debit_origin_id` (`account.move._is_debit_note`, ver «La nota de débito se identifica por el documento») y FAC lo demás, en ambos libros. La línea DEBE llenar la columna de número correspondiente al tipo, referenciar la factura afectada (`debit_origin_id` de la ND, `reversed_entry_id` de la NC, «--» en la factura) y asignar el tipo de transacción solo a documentos publicados (`01-REG` facturas, `02-REG` notas de débito, `03-REG` notas de crédito) o `03-ANU` cuando el documento está anulado.

#### Scenario: Nota de débito nativa en el diario de su factura

- **WHEN** una ND creada con el asistente `account.debit.note` está publicada en el diario normal de su factura
- **THEN** la línea del libro la clasifica como ND con transacción `02-REG` y referencia la factura de origen

#### Scenario: Factura en un diario marcado «Es débito»

- **WHEN** una factura publicada sin `debit_origin_id` pertenece a un diario con `is_debit`
- **THEN** la línea del libro la clasifica como FAC con transacción `01-REG` y factura afectada «--»

#### Scenario: Documento anulado

- **WHEN** el documento está en estado `cancel`
- **THEN** el tipo de transacción es `03-ANU`

### Requirement: Documentos anulados con montos en cero

Para documentos con estado distinto de `posted`, `_determinate_amount_taxeds` DEBE (MUST) devolver todos los montos (bases, impuestos, totales, internacionales y no deducibles) en cero, de modo que los anulados aparezcan en el libro sin importes.

#### Scenario: Factura anulada en el libro

- **WHEN** el libro incluye una factura anulada
- **THEN** su línea muestra todas las bases e impuestos en 0

### Requirement: Clasificación por alícuota según la configuración de la compañía

Los montos de cada documento DEBEN (MUST) clasificarse por alícuota (exenta, reducida 8%, general 16%, adicional 31%) comparando el `id` del grupo de impuestos de cada `tax_group` de `tax_totals` con el `tax_group_id` del impuesto configurado en la compañía para el libro correspondiente (`*_aliquot_sale`, `*_aliquot_purchase`, `*_aliquot_purchase_international`, campos de `l10n_ve_accountant`), leyendo los montos en VES desde las cadenas `formatted_base_amount_currency_ves` / `formatted_tax_amount_currency_ves` y convirtiéndolas a float con `convert_currency_to_float`; un grupo con impuesto cero se clasifica como exento cuando no hay alícuota exenta configurada, y las notas de crédito invierten el signo de bases e impuestos. En el libro de compras internacional, las alícuotas cuya columna está oculta por configuración (`not_show_*_purchase_international`) no se resuelven y sus grupos quedan sin clasificar. Los totales `amount_untaxed`/`amount_taxed` de la línea se recalculan sumando las bases (y las bases más los impuestos) ya clasificadas, no se toman del total del documento.

#### Scenario: Factura con IVA general

- **WHEN** un documento tiene un grupo de impuestos igual al de la alícuota general configurada
- **THEN** su base e impuesto se acumulan en las columnas de base imponible 16% e IVA 16% en bolívares

#### Scenario: Nota de crédito

- **WHEN** el documento es una nota de crédito
- **THEN** sus bases e impuestos aparecen con signo negativo

### Requirement: Compras internacionales en columnas separadas

Para documentos de diarios con `is_purchase_international`, el libro de compras DEBE (MUST) trasladar bases e impuestos a las columnas internacionales (dejando las nacionales en cero), usar `tax_base_for_international_purchase` y `tax_amount_for_international_purchase` del documento como base/impuesto general internacional cuando están definidos, calcular el valor total de las importaciones (`amount_import_international`) sumando las columnas internacionales visibles, y excluir del libro la línea cuando todos sus montos internacionales son cero.

#### Scenario: Factura de importación

- **WHEN** una factura pertenece al diario de compra internacional con montos gravados
- **THEN** sus bases e impuestos aparecen solo en las columnas internacionales junto con la DUA y el número de expediente

#### Scenario: Importación sin montos

- **WHEN** todos los montos internacionales del documento son cero
- **THEN** el documento no genera línea en el libro de compras

### Requirement: Columnas de crédito fiscal no deducible

Cuando la compañía activa `config_deductible_tax`, el libro de compras DEBE (MUST) agregar columnas de base, alícuota y crédito fiscal no deducible por cada alícuota no deducible configurada (`no_deductible_general/reduced/extend_aliquot_purchase`), acumulando los montos de los grupos de impuestos correspondientes.

#### Scenario: Compra con IVA no deducible

- **WHEN** un documento tiene un grupo de impuestos igual al de la alícuota general no deducible
- **THEN** su base e impuesto se acumulan en las columnas no deducibles del libro

### Requirement: Columnas de alícuotas configurables

Las columnas de alícuota reducida, adicional e internacionales de los libros DEBEN (MUST) ocultarse según los flags de la compañía (`not_show_reduced_aliquot_sale`, `not_show_extend_aliquot_sale`, `not_show_*_purchase`, `not_show_*_purchase_international`, `not_show_total_purchases_*`), construyendo dinámicamente los grupos de columnas del Excel.

#### Scenario: Alícuota reducida oculta

- **WHEN** la compañía tiene `not_show_reduced_aliquot_sale` activo
- **THEN** el libro de ventas no incluye las columnas de base, alícuota e IVA 8%

### Requirement: Resumen fiscal al pie del libro

Al final de cada libro, el sistema DEBE (MUST) generar el resumen por categoría con cuatro columnas —base e impuesto de facturas/ND y base e impuesto de notas de crédito— calculadas con `_determinate_resume_books` sobre los documentos del período (excluyendo los documentos cuya fecha contable cae fuera del rango) más dos columnas de total neto (suma de la columna de facturas y la de notas de crédito), y una fila final "Total ... del Periodo" cuyas cuatro primeras columnas se sobrescriben con fórmulas `SUM` del rango del resumen. Solo las categorías con alícuota asociada (exenta, general, reducida, adicional y sus variantes internacionales en compras) devuelven importes; las categorías sin alícuota —"Ventas de Exportación", "Ajustes a los Débitos/Créditos Fiscales de Periodos Anteriores" y la propia fila de totales— devuelven siempre cuatro ceros. Las categorías nacionales excluyen los documentos de diarios `is_purchase_international`. Si el dominio del libro no arroja documentos, la generación del resumen DEBE (MUST) fallar con "There are no moves to show".

#### Scenario: Resumen del libro de ventas

- **WHEN** se genera el libro de ventas
- **THEN** el resumen muestra por categoría la base y el débito fiscal separando facturas/ND de notas de crédito, con el total neto por fila

#### Scenario: Categoría sin alícuota asociada

- **WHEN** el resumen incluye la fila de exportación o la de ajustes de períodos anteriores
- **THEN** sus cuatro columnas de base e impuesto se emiten en cero

### Requirement: Aislamiento multi-compañía de secuencias y del wizard de libros

El módulo DEBE (MUST) instalar dos reglas de registro globales: `invoice_correlative_rule` sobre `ir.sequence` y `wizard_accounting_reports_restricted_multi_company` sobre `wizard.accounting.reports`, ambas con dominio `['|', ('company_id','=',False), ('company_id','in',company_ids)]`, de modo que las secuencias de número de control y los wizards de libros de otras compañías queden fuera del alcance del usuario. Las secuencias `invoice.correlative` (padding 5) y `series.invoice.correlative` (padding 5, inactiva) DEBEN (MUST) instalarse como datos `noupdate`.

#### Scenario: Secuencia de otra compañía

- **WHEN** un usuario consulta las secuencias sin tener activa la compañía dueña de una secuencia de número de control
- **THEN** la regla global excluye esa secuencia del resultado

#### Scenario: Instalación del módulo

- **WHEN** se instala el módulo
- **THEN** existen las secuencias `invoice.correlative` activa y `series.invoice.correlative` inactiva

### Requirement: Descarga del libro por controlador autenticado

Las rutas `/web/download_sales_book` y `/web/download_purchase_book` DEBEN (MUST) requerir usuario autenticado (`auth="user"`) y devolver el XLSX como adjunto (`Libro_de_venta.xlsx` / `Libro_de_compra.xlsx`), con la hoja protegida contra edición mediante contraseña. La URL recibe el `wizard_id` del wizard que generó el libro; el controlador DEBE (MUST) rechazar con `AccessError` el wizard inexistente, creado por otro usuario o cuya compañía no esté entre las del usuario, y generar el libro con un entorno elevado a `SUPERUSER_ID` limitado a `report_company_ids`. Se conserva el parámetro `company_id` en las llamadas a `generate_sales_book` / `generate_purchases_book` por compatibilidad con los módulos que las extienden.

#### Scenario: Descarga del libro de compras

- **WHEN** un usuario autenticado ejecuta la generación del libro de compras
- **THEN** el navegador descarga `Libro_de_compra.xlsx` generado a partir de su propio wizard (`wizard_id`)

#### Scenario: Wizard ajeno

- **WHEN** se invoca la ruta con el `wizard_id` de un wizard creado por otro usuario
- **THEN** el controlador responde con un error de acceso y no genera el libro

### Requirement: Ajuste de descuento fijo en el desglose por línea en moneda de la compañía

Cuando una línea de factura usa descuento fijo (`discount_fixed`, con el campo nativo `discount` forzado a 0), el sistema DEBE (MUST) calcular el precio unitario y el monto de descuento de `company_currency_line_totals` (`l10n_ve_accountant`) usando el porcentaje de descuento equivalente exacto de `discount_fixed`, no el campo nativo `discount` -- que en este caso vale 0 y daría un precio unitario incorrecto.

#### Scenario: Línea con descuento fijo

- **WHEN** una línea de factura usa `discount_fixed` en una compañía configurada con descuento por monto fijo
- **THEN** `company_currency_line_totals` de esa línea refleja el descuento real aplicado, con `discount_type` en `'amount'`, y el precio unitario reconstruido reproduce el bruto correcto

### Requirement: Ninguna fecha de factura, nota de crédito, nota de débito o recibo puede ser futura al confirmar

El guard `_check_dates_not_in_future` DEBE (MUST) impedir confirmar cualquier documento que no sea un asiento contable puro (`move_type` distinto de `entry` -- en la práctica, `is_invoice(include_receipts=True)`: factura, nota de crédito, nota de débito o recibo, de venta o de compra) cuando `invoice_date_display` sea posterior a la fecha del día (`fields.Date.context_today`) o `invoice_date` (fecha de la tasa) sea posterior a `invoice_date_display`. `invoice_date` PUEDE (MAY) ser anterior a `invoice_date_display`. La fecha contable (`date`) NO se valida en documentos normales: core la permite a futuro a propósito (documentos que se confirman solos en su fecha). El error de validación identifica el campo y la fecha en conflicto. Tickets #15450 y #15594.

Las mismas reglas aplican a ventas y a compras. Aunque ningún ticket lo pida para compras, impedir facturas con fecha futura es el criterio correcto del producto y el comportamiento de validación no debe depender del tipo de documento. Consecuencia conocida: en una factura de proveedor con fecha de documento anterior a hoy hay que bajar la fecha de tasa (por defecto hoy) para poder confirmarla, porque su `onchange` solo sincroniza ventas.

Un asiento contable (`move_type = 'entry'`) queda fuera del alcance: no tiene `invoice_date` ni `invoice_date_display` con sentido fiscal.

El guard se ejecuta en `action_post` y también antes de los dos caminos de la interfaz que confirman con `_post` sin pasar por `action_post`: la acción "Confirm Entries" de lista y kanban (`action_validate_moves_with_confirmation`) y el botón "Confirm" del asistente `validate.account.move` (incluida la casilla "Force"). Sin ese cubrimiento, una factura con `invoice_date_display` de hoy e `invoice_date` de mañana se confirmaría desde la lista sin ningún aviso, porque el núcleo solo pide confirmación cuando `date` es futura. `_post` en sí no se bloquea: los llamadores internos directos (donación, reverso de IGTF, cron) lo hacen de forma intencional.

La validación no es un `@api.constrains` de guardado para las fechas futuras: un borrador con alguna de esas fechas en el futuro SÍ se puede crear y guardar; solo se bloquea confirmarlo mientras siga así. Sin zona horaria (cron o usuarios de integración sin `tz`), `context_today` usa UTC; entre las 20:00 y las 24:00 de Caracas puede aceptarse un documento fechado "mañana" local (limitación conocida).

Una nota de débito (`account.debit.note`) no es un modelo distinto: es un `account.move` con `debit_origin_id`, así que pasa por el mismo guard sin lógica adicional.

Notas (`reversed_entry_id` o `debit_origin_id`), ticket #15594:
- `invoice_date_display` no puede ser anterior al `invoice_date_display` del origen (con `date` como resguardo), ni posterior a hoy: se valida en los wizards, en el guard y al confirmar desde "Confirm Entries".
- `invoice_date` (tasa) DEBE ser igual al del origen al confirmar, y es de solo lectura en el formulario (ventas y compras). No aplica a las notas automáticas de diferencial cambiario, cuya tasa es la del pago (`_l10n_ve_allows_future_date()`).
- Los mensajes del guard nombran el documento, porque "Confirm Entries" valida todo el lote y lo aborta si un borrador no cumple.
- La fecha contable (`date`) de una nota NO puede ser anterior a su propio `invoice_date_display` (constraint de guardado `_check_note_accounting_date`), de modo que editarla directamente (multi-edición de la lista, edición rápida o RPC) no permite esquivar el rango del origen. `date` posterior es válido (fecha de bloqueo).

Exención: la ND/NC de diferencial cambiario (`l10n_ve_exchange_difference`) toma la fecha del pago y la ND de IGTF se confirma desde el flujo de pago; ambas se confirman con el contexto `l10n_ve_skip_future_date_check`. El contexto por sí solo no basta (se puede enviar por RPC): el guard solo lo respeta si `_l10n_ve_allows_future_date()` devuelve `True` para el documento. Ese método devuelve `False` por defecto y lo sobreescriben `l10n_ve_exchange_difference` (notas con `l10n_ve_exchange_diff_entry` y `l10n_ve_exchange_payment_id`) y `l10n_ve_igtf_note_debit` (ND con `l10n_ve_igtf_note_debit_origin`, `origin_payment_to_pay_igtf` y `debit_origin_id`). Esas marcas no se exponen en ningún formulario ni las escribe un `onchange`. La fecha de la ND de IGTF no cambia (hoy; su cálculo es en VEF).

#### Scenario: Factura de venta con invoice_date_display posterior a hoy

- **WHEN** se confirma una factura de venta cuyo `invoice_date_display` es posterior a hoy
- **THEN** se lanza un error de validación indicando que esa fecha no puede ser posterior a hoy

#### Scenario: Nota de crédito con invoice_date_display futuro

- **WHEN** se confirma una nota de crédito de venta cuyo `invoice_date_display` es posterior a hoy
- **THEN** se lanza un error de validación

#### Scenario: Fecha contable futura no se bloquea

- **WHEN** se confirma una factura de proveedor cuyo `date` (fecha contable) es posterior a hoy y `invoice_date_display` es hoy o anterior
- **THEN** la confirmación procede con normalidad

#### Scenario: Recibo de venta o de compra con fecha futura

- **WHEN** se confirma un recibo (`out_receipt`/`in_receipt`) cuyo `invoice_date_display` es posterior a hoy
- **THEN** se lanza el mismo error de validación que en una factura

#### Scenario: Nota de débito hereda el guard de su action_post

- **WHEN** se confirma una nota de débito (venta o compra) con `invoice_date_display` posterior a hoy
- **THEN** se lanza el mismo error de validación, sin código específico para notas de débito

#### Scenario: Un asiento contable puro no se valida

- **WHEN** se confirma un `account.move` con `move_type = 'entry'` y `date` posterior a hoy
- **THEN** la confirmación procede con normalidad; el guard no aplica a asientos

#### Scenario: Guardar un borrador con fecha futura no se bloquea

- **WHEN** se crea o guarda en borrador una factura, nota de crédito, nota de débito o recibo con alguna fecha futura, sin confirmarla
- **THEN** el guardado se permite; el bloqueo solo aplica al llamar `action_post`

#### Scenario: Fecha de hoy confirma sin error

- **WHEN** se confirma un documento con `invoice_date_display` hoy o anterior e `invoice_date` no posterior a `invoice_date_display`
- **THEN** la confirmación procede con normalidad

#### Scenario: Nota confirmada con fecha anterior a su origen

- **WHEN** se edita en borrador una nota de crédito o de débito con `invoice_date_display` anterior al del origen y se confirma
- **THEN** se lanza un error de validación indicando la fecha del documento original

#### Scenario: invoice_date posterior a invoice_date_display

- **WHEN** se confirma un documento cuyo `invoice_date` es posterior a su `invoice_date_display`
- **THEN** se lanza un error de validación

#### Scenario: El contexto de exención no basta

- **WHEN** se confirma una factura común con fecha futura y el contexto `l10n_ve_skip_future_date_check=True`
- **THEN** el guard sigue bloqueándola, porque `_l10n_ve_allows_future_date()` es `False`

#### Scenario: Nota automática con exención

- **WHEN** se confirma una ND/NC de diferencial cambiario o una ND de IGTF con el contexto de exención
- **THEN** el guard no la bloquea

#### Scenario: Confirm Entries no esquiva el guard

- **WHEN** se confirma desde la lista, el kanban o el asistente "Confirm Entries" (con o sin "Force") un borrador cuya fecha no cumple las reglas del guard
- **THEN** se lanza el mismo error de validación y el documento sigue en borrador

#### Scenario: Tasa de una nota distinta a la de su origen

- **WHEN** se confirma una nota de crédito o de débito cuyo `invoice_date` (tasa) es distinto al de su documento origen
- **THEN** se lanza un error de validación, también en notas de proveedor

#### Scenario: Fecha contable de una nota editada antes de su fecha de documento

- **WHEN** se edita la fecha contable (`date`) de una nota para que sea anterior a su `invoice_date_display` y se guarda
- **THEN** se lanza un error de validación y no se guarda


### Requirement: Filtro por diario de débito encendido por defecto en compañías nuevas

La configuración `auto_select_debit_note_journal` (modelo `res.company`, Ajustes de facturación, "Filtrar por Diario de Débito") DEBE (MUST) estar **encendida por defecto** (`default=True`) en las compañías nuevas. Con ella encendida, el asistente de nota de débito (`account.debit.note`, `_compute_filter_enabled`) restringe la elección del diario a los diarios adecuados para la nota de débito. El cambio de valor por defecto NO DEBE (MUST NOT) alterar las compañías ya existentes: no hay migración, de modo que quienes ya operan conservan su valor actual y pueden encenderla desde Ajustes.

#### Scenario: Compañía nueva

- **WHEN** se crea una compañía nueva
- **THEN** `auto_select_debit_note_journal` queda en `True`

#### Scenario: Compañía existente en producción

- **WHEN** se actualiza el módulo en una base donde la compañía ya tenía la configuración apagada
- **THEN** la configuración permanece apagada
