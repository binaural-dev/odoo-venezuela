## ADDED Requirements

### Requirement: Rango del código de máquina fiscal en métodos de pago con IGTF

Cuando un método de pago del PdV tiene IGTF activo (`apply_igtf`, "Aplica IGTF", de `l10n_ve_pos_igtf`), el sistema DEBE (MUST) exigir que su "Código en Maquina fiscal" (`code_fiscal_printer`) sea exactamente uno de los códigos 20, 21, 22, 23 o 24 (cadena ASCII; no se aceptan dígitos Unicode no ASCII como "٢٠"), y DEBE (MUST) rechazar al guardar cualquier otro valor, incluido el vacío, con un error que indica el método de pago y el valor actual. La validación DEBE (MUST) aplicarse tanto al crear como al modificar el código o el indicador IGTF. Con IGTF inactivo, o si `l10n_ve_pos_igtf` no está instalado, el sistema NO DEBE (MUST NOT) aplicar esta validación.

#### Scenario: Código fuera del rango con IGTF activo

- **WHEN** se guarda un método de pago con IGTF activo y Código en Maquina fiscal "01"
- **THEN** el sistema rechaza el guardado con un error de validación

#### Scenario: Código límite inferior con IGTF activo

- **WHEN** se guarda un método de pago con IGTF activo y Código en Maquina fiscal "20"
- **THEN** el método de pago se guarda sin error

#### Scenario: Código límite superior con IGTF activo

- **WHEN** se guarda un método de pago con IGTF activo y Código en Maquina fiscal "24"
- **THEN** el método de pago se guarda sin error

#### Scenario: Código no numérico con IGTF activo

- **WHEN** se guarda un método de pago con IGTF activo y Código en Maquina fiscal "2A"
- **THEN** el sistema rechaza el guardado con un error de validación

#### Scenario: IGTF inactivo

- **WHEN** se guarda un método de pago sin IGTF y con Código en Maquina fiscal "01"
- **THEN** el método de pago se guarda sin error

#### Scenario: Cambio a un código inválido en un método de pago IGTF válido

- **WHEN** un método de pago con IGTF activo y Código en Maquina fiscal "20" se modifica a "01"
- **THEN** el sistema rechaza la modificación con un error de validación

#### Scenario: Activar IGTF en un método de pago con código inválido

- **WHEN** se activa IGTF en un método de pago cuyo Código en Maquina fiscal es "01"
- **THEN** el sistema rechaza la modificación con un error de validación

#### Scenario: Código vacío con IGTF activo

- **WHEN** se guarda un método de pago con IGTF activo y Código en Maquina fiscal vacío
- **THEN** el sistema rechaza el guardado con un error de validación, porque un código vacío haría que el PdV descarte la línea de pago y no se emita el IGTF

#### Scenario: Borrar el código de un método de pago IGTF válido

- **WHEN** a un método de pago con IGTF activo y Código en Maquina fiscal "20" se le borra el código
- **THEN** el sistema rechaza la modificación con un error de validación

#### Scenario: Escritura de varios métodos de pago con uno inválido

- **WHEN** se activa IGTF a la vez en varios métodos de pago y al menos uno tiene Código en Maquina fiscal fuera del rango
- **THEN** el sistema rechaza la escritura completa con un error de validación

#### Scenario: Dígitos Unicode no ASCII con IGTF activo

- **WHEN** se guarda un método de pago con IGTF activo y Código en Maquina fiscal "٢٠" (dígitos arábigo-índicos)
- **THEN** el sistema rechaza el guardado con un error de validación, aunque `isdecimal()` lo acepte y `int()` lo convierta en 20

#### Scenario: Módulo IGTF ausente: sin validación

- **WHEN** `l10n_ve_pos_igtf` no está instalado y se guarda un método de pago con Código en Maquina fiscal "01" (o vacío)
- **THEN** el método de pago se guarda sin error, porque no existe `apply_igtf` y no se aplica la validación
