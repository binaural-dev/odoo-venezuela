## ADDED Requirements

### Requirement: Rango del código de máquina fiscal en métodos de pago con IGTF

Cuando un método de pago del PdV tiene IGTF activo (`apply_igtf`, "Aplica IGTF", de `l10n_ve_pos_igtf`), el sistema DEBE (MUST) exigir que su "Código en Maquina fiscal" (`code_fiscal_printer`) sea un código numérico entre 20 y 24, ambos incluidos, y DEBE (MUST) rechazar al guardar cualquier otro valor, incluido el vacío, con un error que indica el método de pago y el valor actual. La validación DEBE (MUST) aplicarse tanto al crear como al modificar el código o el indicador IGTF. Con IGTF inactivo, o si `l10n_ve_pos_igtf` no está instalado, el sistema NO DEBE (MUST NOT) aplicar esta validación.

#### Scenario: Código fuera del rango con IGTF activo

- **WHEN** se guarda un método de pago con IGTF activo y Código en Maquina fiscal "01"
- **THEN** el sistema rechaza el guardado con un error de validación

#### Scenario: Códigos límite del rango con IGTF activo

- **WHEN** se guarda un método de pago con IGTF activo y Código en Maquina fiscal "20" (o "24")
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

#### Scenario: Escritura de varios métodos de pago con uno inválido

- **WHEN** se activa IGTF a la vez en varios métodos de pago y al menos uno tiene Código en Maquina fiscal fuera del rango
- **THEN** el sistema rechaza la escritura completa con un error de validación
