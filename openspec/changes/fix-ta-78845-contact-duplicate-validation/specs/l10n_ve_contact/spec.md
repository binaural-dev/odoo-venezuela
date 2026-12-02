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
