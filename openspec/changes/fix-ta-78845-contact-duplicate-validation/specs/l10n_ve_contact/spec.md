## ADDED Requirements

### Requirement: Validacion de NIF y correo duplicados segun la configuracion de la compania

El sistema DEBE validar el NIF (`prefix_vat` + `vat`) y el correo duplicados de un contacto
segun la configuracion de la compania: por compania, general o apagada. Cuando una validacion
falla DEBE mostrar un mensaje no vacio, y cuando ambas validaciones estan apagadas NO DEBE
lanzar ningun error.

#### Scenario: Validaciones apagadas con NIF o correo duplicado

- **WHEN** ambas validaciones (por compania y general) estan apagadas y se crea o edita un
  contacto con un NIF o un correo que ya tiene otro contacto
- **THEN** la operacion se completa sin error

#### Scenario: Validacion por compania

- **WHEN** la validacion por compania esta activa y se crea o edita un contacto con un NIF o un
  correo que ya tiene otro contacto de la misma compania
- **THEN** el sistema rechaza la operacion con un mensaje de error que indica el duplicado en la
  compania

#### Scenario: Validacion general

- **WHEN** la validacion general esta activa y se crea o edita un contacto con un NIF o un
  correo que ya tiene otro contacto
- **THEN** el sistema rechaza la operacion con un mensaje de error que indica el duplicado

### Requirement: El NIF se valida aunque el envio traiga solo uno de sus campos

El sistema DEBE validar el NIF duplicado de un contacto con los valores finales de `prefix_vat`
y `vat` del registro, tambien cuando la creacion o la edicion envia solo `vat` o solo
`prefix_vat`.

#### Scenario: Se envia solo el numero de NIF

- **WHEN** hay una validacion activa y se crea o edita un contacto enviando solo `vat`, con un
  numero que ya existe para el mismo prefijo del contacto
- **THEN** el sistema rechaza la operacion con el mensaje de NIF duplicado

#### Scenario: Se envia solo el prefijo del NIF

- **WHEN** hay una validacion activa y se edita el `prefix_vat` de un contacto de modo que,
  junto con su `vat` actual, coincide con el NIF de otro contacto
- **THEN** el sistema rechaza la operacion con el mensaje de NIF duplicado

### Requirement: Los contactos hijos no se validan como NIF duplicado

El sistema DEBE validar el NIF duplicado solo para las entidades comerciales (contactos cuyo
`commercial_partner_id` es ellos mismos). Los contactos hijos reciben `vat` de su entidad
comercial por sincronizacion del core, pero no `prefix_vat`; por eso NO DEBEN considerarse
duplicados de su entidad ni de sus hermanos, y NO DEBEN ser reportados como NIF duplicado al
validar otro contacto.

#### Scenario: Segundo contacto hijo de una empresa

- **WHEN** hay una validacion activa (por compania o general) y se crea un segundo contacto hijo
  de una empresa con NIF J-312345678
- **THEN** la creacion se completa sin error y el hijo conserva el `vat` de la empresa

#### Scenario: Primer contacto hijo de una persona

- **WHEN** hay una validacion activa y se crea el primer contacto hijo de un padre con NIF
  V-27436422
- **THEN** la creacion se completa sin error y el hijo conserva el `vat` del padre

#### Scenario: Cambio del NIF de una empresa con varios hijos

- **WHEN** hay una validacion activa y se cambia el `vat` de una empresa que tiene dos o mas
  contactos hijos
- **THEN** la edicion se completa sin error y los hijos reciben el nuevo `vat`

#### Scenario: Una entidad con hijos sigue siendo detectada como duplicada

- **WHEN** hay una validacion activa y se crea otra entidad comercial con el mismo NIF que una
  empresa que ya tiene contactos hijos
- **THEN** el sistema rechaza la operacion con el mensaje de NIF duplicado

### Requirement: El correo duplicado se valida aunque falle la consulta al CNE

El sistema DEBE validar el correo duplicado de un contacto nuevo aunque la consulta al CNE para
obtener su nombre falle. La falla del CNE NO DEBE omitir la validacion del correo.

#### Scenario: Consulta al CNE fallida con correo duplicado

- **WHEN** hay una validacion de correo activa y se crea un contacto con NIF y sin nombre, la
  consulta al CNE falla y el correo ya lo tiene otro contacto
- **THEN** el sistema rechaza la operacion con el mensaje de correo duplicado
