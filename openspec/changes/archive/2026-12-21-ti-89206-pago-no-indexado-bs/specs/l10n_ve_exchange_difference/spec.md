## MODIFIED Requirements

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

La elección SHALL mostrarse solo si hay diferencial en Bs (moneda de la
compañía): la nota solo registra el monto en Bs. Un diferencial solo en moneda
alterna (por ejemplo, el pago en Bs no indexado) SHALL registrarse siempre con
el asiento de diferencial alterno, sin ofrecer la nota.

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

#### Scenario: Diferencial solo en moneda alterna

- **GIVEN** la nota es el valor por defecto de la compañía
- **WHEN** un pago en Bs no indexado de una factura en USD deja solo diferencial alterno
- **THEN** la revisión muestra el diferencial con «Asiento contable» y no muestra «Registrar diferencial como»
- **AND** se crea el asiento de diferencial alterno y ninguna nota
