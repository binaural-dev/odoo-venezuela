## MODIFIED Requirements

### Requirement: La ND/NC aplica a facturas de CLIENTE y de PROVEEDOR elegibles

(Antes: «La ND/NC solo aplica a facturas de CLIENTE elegibles».)

El sistema SHALL crear ND/NC SOLO para documentos originales:
- `out_invoice`, `out_refund`, `in_invoice` e `in_refund`
- SIN `debit_origin_id` (no es ND/débito de otro documento)
- SIN `reversed_entry_id` (no es NC reversal de otro documento)
- SIN `l10n_ve_igtf_note_debit_origin` (no es ND generada por `l10n_ve_igtf`)
- que no sean una nota de este módulo ni su reversión

y SOLO cuando el diferencial se registra con nota: lo elige el usuario al pagar
(`l10n_ve_exchange_mode` = `note`) o, sin elección, el ajuste de la compañía
para clientes (`l10n_ve_exchange_use_nd_nc`) o para proveedores
(`l10n_ve_exchange_use_nd_nc_vendor`).

En proveedores la ND (`in_invoice` con `debit_origin_id`) se emite con pérdida y
la NC (`in_refund`, `reversed_entry_id` puesto después de cerrarla) con
ganancia, publicadas al momento, en Bs y con 0 en la moneda alterna. El número de factura
del proveedor (`name`) se completa después en la nota publicada, y el número de
control con el asistente del requisito «Número de control de la nota de
diferencial de proveedor». Al romper la conciliación se revierten como las de cliente.

Diario de cada nota: toda ND de diferencial SHALL ir al diario de la compañía
con «Débito» (`is_debit`) del tipo del lado, ventas en clientes y compras en
proveedores (`res.company._l10n_ve_exchange_debit_journal(side)`, la misma
regla del asistente de nota de débito de la localización), nunca al diario de la
factura. Un diario «Débito» del otro tipo no sirve. Toda NC SHALL ir al
diario de la factura, numerada con su secuencia de notas de crédito. La
reversión de una NC (que es una ND) SHALL ir al diario «Débito» de su tipo, y
la de una ND (que es una NC) a su mismo diario.

Lo que SHALL tener el diario de ND: en clientes, su secuencia propia de ND
(`l10n_ve_exchange_debit_note_sequence_id`, exigida al emitir) y su secuencia de
NC (`refund_sequence_id`, exigida al guardar los ajustes y al revertir). En
proveedores SHALL tener también su secuencia propia de ND de diferencial, que
numera la nota igual que en clientes (después se le carga el número de factura
del proveedor), y SHALL numerar aparte sus NC (`refund_sequence`); las dos se
exigen al ofrecer la nota, al emitir, al guardar los ajustes y al revertir. Si falta el diario o algo de lo
anterior: la revisión no ofrece la nota; guardar los ajustes con la nota activa
para ese lado lanza `ValidationError` que dice qué falta; y la creación de la
nota lanza `UserError` sin guardar nada.

El asiento misceláneo y cualquier otro documento siguen el comportamiento nativo
de Odoo. El asiento genérico nativo se etiqueta con
`l10n_ve_exchange_diff_entry = True` para trazabilidad cuando alguno de los dos
ajustes está activo, sin alterar su validación nativa (ej. la fecha de la
secuencia).

#### Scenario: Factura de proveedor con pérdida y nota

- **GIVEN** una factura de compra en USD a una tasa menor que la del pago
- **WHEN** se paga eligiendo «Nota de débito/crédito»
- **THEN** se publica una ND de proveedor por la diferencia en Bs, con 0 en USD, a la cuenta de pérdida
- **AND** la CxP queda en 0 en Bs y en USD, sin asiento automático

#### Scenario: Factura de proveedor con ganancia y asiento

- **GIVEN** una factura de compra en USD a una tasa mayor que la del pago
- **WHEN** se paga eligiendo «Asiento contable»
- **THEN** se genera solo el asiento genérico nativo y ninguna nota

## ADDED Requirements

### Requirement: El usuario elige al pagar cómo se registra el diferencial

Cuando el pago desde la factura («Pagar», también en lote) o la aplicación de un
pago pendiente («Agregar», conciliación bancaria) deja diferencia en cambio, la
revisión del TA-88008 SHALL mostrar «Registrar diferencial como»: «Nota de
débito/crédito» o «Asiento contable». El valor por defecto SHALL venir del
ajuste de la compañía para clientes o para proveedores y el usuario lo puede
cambiar. Si cambia la opción, al confirmar SHALL ensayarse otra vez y mostrarse
el nuevo resultado sin guardar nada.

La opción de nota SHALL estar disponible solo con el producto y la tarifa de la
nota configurados, el diario de ND de su tipo completo (ver «Diario de cada nota»), y con al
menos un contacto que la permita cuando la compañía lo valida. En un lote la
elección vale para todas las facturas; a los contactos que no permiten la nota
se les registra el asiento.

#### Scenario: Sin diferencial no se pide nada

- **WHEN** el pago o el cruce no deja diferencia en cambio
- **THEN** se hace directo, sin mostrar la elección

#### Scenario: Cambiar la opción en la revisión

- **GIVEN** la revisión muestra el diferencial con «Nota de débito/crédito»
- **WHEN** el usuario elige «Asiento contable» y confirma
- **THEN** la revisión se vuelve a mostrar con el asiento, sin guardar nada
- **AND** al confirmar otra vez se genera solo el asiento

#### Scenario: Cancelar la revisión

- **WHEN** el usuario cierra la revisión sin confirmar
- **THEN** no se registra el pago ni se concilia nada

#### Scenario: Contacto que no permite la nota

- **GIVEN** la compañía valida que el contacto permita la nota y el contacto no la permite
- **THEN** la opción de nota no está disponible y se usa el asiento contable


### Requirement: Fecha de la nota de diferencial

La nota de diferencial (cliente o proveedor, ND o NC, con pago normal o
anticipo) SHALL fecharse como el asiento de diferencial. La base SHALL ser la
fecha del cruce: la más reciente de los dos documentos, con las facturas a su
fecha de factura (`invoice_date_display`), así que la nota nunca queda antes de
su factura ni del pago. La fecha contable SHALL salir de `_get_accounting_date`
del tipo y del diario de la nota, la regla de Odoo (`journal.accounting_date`):
si la base cae en un período bloqueado, se lleva al primer período abierto
según la secuencia del diario, y en compras se mueve además según esa
secuencia, como una factura de proveedor. En clientes la fecha de la nota es la
contable; en proveedores la fecha de factura queda en la del cruce y solo la
contable se mueve. La revisión del TA-88008 SHALL avisar el movimiento.

#### Scenario: Pago anterior a la factura

- **GIVEN** una factura de cliente o de proveedor del 2026-08-01 pagada con fecha 2026-01-15
- **WHEN** se elige la nota
- **THEN** la nota lleva fecha de factura 2026-08-01, nunca la del pago

#### Scenario: Período bloqueado

- **GIVEN** el período de ventas o de compras bloqueado al 2026-09-30 y un cruce del 2026-08-01
- **WHEN** se elige la nota
- **THEN** la fecha contable de la nota es posterior al 2026-09-30 (la que da `_get_accounting_date`)
- **AND** la revisión del pago avisa que la fecha del diario de la nota se mueve por el bloqueo

#### Scenario: La revisión anuncia lo que se crea

- **GIVEN** un cruce con diferencial nativo y alterno, con nota o con asiento, con o sin fecha movida
- **THEN** la revisión muestra el monto nativo, el alterno, la fecha y el diario del documento que se crea
- **AND** con nota, la nota lleva solo el monto nativo (0 en la moneda alterna) y el alterno sale aparte en su asiento, cuyo diario y fecha avisa el mensaje
- **AND** si la fecha de la nota se mueve, el aviso de fechas movidas nombra su diario y la fecha con que queda

#### Scenario: NC de proveedor sin secuencia de notas de crédito

- **GIVEN** un diario de compras sin secuencia de notas de crédito (`refund_sequence_id`)
- **WHEN** el cruce de una factura de proveedor deja una ganancia y se elige la nota
- **THEN** se lanza `UserError` pidiendo configurar la secuencia de NC del diario, como en clientes
- **AND** no se registra el pago ni se crea la nota

#### Scenario: ND de proveedor en el diario de compras «Débito»

- **GIVEN** un diario de compras con «Débito» y secuencia de NC
- **WHEN** el cruce de una factura de proveedor deja una pérdida y se elige la nota
- **THEN** la ND se publica en ese diario, no en el de la factura, y su reversión al desconciliar queda en el mismo diario
- **AND** la NC de una ganancia queda en el diario de la factura, y su reversión (una ND) va al diario de compras «Débito»

#### Scenario: Sin diario de compras «Débito»

- **GIVEN** la compañía solo tiene un diario «Débito» de ventas, o el de compras no numera aparte sus NC
- **WHEN** se paga una factura de proveedor con diferencial
- **THEN** la revisión no ofrece la nota y registra el asiento
- **AND** guardar los ajustes con la nota de proveedor activa lanza `ValidationError` que dice qué falta

### Requirement: La nota de diferencial no deja huecos ni queda sin poder revertirse

Durante el ensayo de la revisión (TA-88008), la nota NO DEBE (MUST NOT) tomar su número (ND, NC) ni el número de control: se numera solo en la ejecución real (`_l10n_ve_skip_external`). La nota DEBE (MUST) encontrarse y revertirse al quitar el cruce, también cuando se creó al aplicar una nota de crédito. Solo se ofrece la nota si el diario «Débito» de su lado tiene la secuencia de ND y la de NC, y si el producto de la nota lleva solo el impuesto Exento de su lado (venta en clientes, compra en proveedores).

#### Scenario: Pago con revisión y nota

- **WHEN** un pago con nota pasa por la revisión y se confirma, aunque se cambie de opción
- **THEN** la secuencia de número de control y la de ND suben exactamente 1

#### Scenario: Se quita el cruce de una nota de crédito

- **WHEN** una factura y su nota de crédito se cruzaron con «Agregar» y «Nota», en cliente o en proveedor, y se quita el cruce
- **THEN** la nota de diferencial se revierte

#### Scenario: Diario de ND de cliente sin secuencia de NC

- **WHEN** el diario «Débito» de ventas no tiene secuencia de NC
- **THEN** la nota no se ofrece y emitirla da un error claro

#### Scenario: Producto de la nota con IVA de compra

- **WHEN** el producto de la nota tiene un impuesto de compra distinto del Exento
- **THEN** guardar los ajustes falla, la nota de proveedor no se ofrece y emitirla da un error claro, sin guardar nada

### Requirement: Número de control de la nota de diferencial de proveedor

La nota de proveedor se publica al momento, pero su número de control lo da el
documento del proveedor. En la revisión del pago o del cruce de UNA factura de
proveedor con «Nota de débito/crédito» elegida SHALL mostrarse el campo opcional
«Número de control de la nota»; si se carga, SHALL asignarse a la nota creada.
Si no se carga, la factura de origen SHALL mostrar un aviso y la nota un botón
«Asignar número de control», que abren un asistente para cargarlo. Una vez
asignado, el aviso y el botón SHALL desaparecer.

#### Scenario: Cargado al pagar

- **GIVEN** una factura de proveedor con diferencial y la nota elegida
- **WHEN** el usuario carga el número de control en la revisión y confirma
- **THEN** la nota se crea publicada con ese número de control y sin aviso pendiente

#### Scenario: Asignado después

- **GIVEN** una nota de proveedor publicada sin número de control
- **THEN** la factura de origen muestra el aviso y la nota el botón
- **WHEN** el usuario asigna el número desde el aviso o desde el botón
- **THEN** la nota queda con el número y desaparecen el aviso y el botón

#### Scenario: Varias facturas o asiento contable

- **WHEN** el pago es de varias facturas, de cliente, o se elige el asiento contable
- **THEN** no se pide el número de control al pagar
