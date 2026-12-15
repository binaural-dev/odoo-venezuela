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
ganancia, publicadas al momento en el diario de compras de la factura, con su
numeración nativa, en Bs y con 0 en la moneda alterna. El número de factura
del proveedor (`name`) se completa después en la nota publicada, y el número de
control con el asistente del requisito «Número de control de la nota de
diferencial de proveedor». Al romper la conciliación se revierten como las de cliente.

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
nota configurados (y en clientes el diario de ND con su secuencia), y con al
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
