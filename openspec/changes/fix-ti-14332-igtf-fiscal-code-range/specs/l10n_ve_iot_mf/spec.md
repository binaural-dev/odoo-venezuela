## ADDED Requirements

### Requirement: Rango del método de pago en diarios con IGTF

Cuando un diario tiene IGTF activo (`is_igtf`, "¿Es un diario de IGTF?", de `l10n_ve_igtf`), el sistema DEBE (MUST) exigir que su "Método de pago" (`payment_method`) sea exactamente uno de los códigos 20, 21, 22, 23 o 24 (cadena ASCII; no se aceptan dígitos Unicode no ASCII como "٢٠"), y DEBE (MUST) rechazar al guardar cualquier otro valor, incluido el vacío, con un error que indica el diario y el valor actual. La validación DEBE (MUST) aplicarse tanto al crear como al modificar el código o el indicador IGTF. Con IGTF inactivo, o si `l10n_ve_igtf` no está instalado, el sistema NO DEBE (MUST NOT) aplicar esta validación.

#### Scenario: Código fuera del rango con IGTF activo

- **WHEN** se guarda un diario con IGTF activo y Método de pago "01"
- **THEN** el sistema rechaza el guardado con un error de validación

#### Scenario: Código límite inferior con IGTF activo

- **WHEN** se guarda un diario con IGTF activo y Método de pago "20"
- **THEN** el diario se guarda sin error

#### Scenario: Código límite superior con IGTF activo

- **WHEN** se guarda un diario con IGTF activo y Método de pago "24"
- **THEN** el diario se guarda sin error

#### Scenario: Código no numérico con IGTF activo

- **WHEN** se guarda un diario con IGTF activo y Método de pago "2A"
- **THEN** el sistema rechaza el guardado con un error de validación

#### Scenario: IGTF inactivo

- **WHEN** se guarda un diario sin IGTF y con Método de pago "01"
- **THEN** el diario se guarda sin error

#### Scenario: Cambio a un código inválido en un diario IGTF válido

- **WHEN** un diario con IGTF activo y Método de pago "20" se modifica a Método de pago "01"
- **THEN** el sistema rechaza la modificación con un error de validación

#### Scenario: Activar IGTF en un diario con código inválido

- **WHEN** se activa IGTF en un diario cuyo Método de pago es "01"
- **THEN** el sistema rechaza la modificación con un error de validación

#### Scenario: Código vacío con IGTF activo

- **WHEN** se guarda un diario con IGTF activo y Método de pago vacío
- **THEN** el sistema rechaza el guardado con un error de validación, porque un código vacío haría que la factura se emita con el código "01" y sin `E|U`

#### Scenario: Borrar el código de un diario IGTF válido

- **WHEN** a un diario con IGTF activo y Método de pago "20" se le borra el Método de pago
- **THEN** el sistema rechaza la modificación con un error de validación

#### Scenario: Escritura de varios diarios con uno inválido

- **WHEN** se activa IGTF a la vez en varios diarios y al menos uno tiene Método de pago fuera del rango
- **THEN** el sistema rechaza la escritura completa con un error de validación

#### Scenario: Dígitos Unicode no ASCII con IGTF activo

- **WHEN** se guarda un diario con IGTF activo y Método de pago "٢٠" (dígitos arábigo-índicos)
- **THEN** el sistema rechaza el guardado con un error de validación, aunque `isdecimal()` lo acepte y `int()` lo convierta en 20

#### Scenario: Módulo IGTF ausente: sin validación

- **WHEN** `l10n_ve_igtf` no está instalado y se guarda un diario con Método de pago "01" (o vacío)
- **THEN** el diario se guarda sin error, porque no existe `is_igtf` y no se aplica la validación
