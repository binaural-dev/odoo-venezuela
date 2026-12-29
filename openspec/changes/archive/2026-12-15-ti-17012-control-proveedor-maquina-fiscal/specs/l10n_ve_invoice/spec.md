## MODIFIED Requirements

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
