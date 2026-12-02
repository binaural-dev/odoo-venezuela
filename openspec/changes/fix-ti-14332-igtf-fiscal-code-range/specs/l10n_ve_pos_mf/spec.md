## ADDED Requirements

### Requirement: Rango del código de impresora fiscal en métodos de pago con IGTF

Cuando un método de pago del PdV tiene IGTF activo (`apply_igtf`, de `l10n_ve_pos_igtf`), el sistema DEBE (MUST) exigir que su Código de Impresora Fiscal (`code_fiscal_printer`) sea un código numérico entre 20 y 24, ambos incluidos, y DEBE (MUST) rechazar al guardar cualquier otro valor con un error que indica el método de pago y el valor actual. Con IGTF inactivo, o si `l10n_ve_pos_igtf` no está instalado, el sistema NO DEBE (MUST NOT) aplicar esta validación.

#### Scenario: Código fuera del rango con IGTF activo

- **WHEN** se guarda un método de pago con IGTF activo y Código de Impresora Fiscal "01"
- **THEN** el sistema rechaza el guardado con un error de validación

#### Scenario: Códigos límite del rango con IGTF activo

- **WHEN** se guarda un método de pago con IGTF activo y Código de Impresora Fiscal "20" (o "24")
- **THEN** el método de pago se guarda sin error

#### Scenario: Código no numérico con IGTF activo

- **WHEN** se guarda un método de pago con IGTF activo y Código de Impresora Fiscal "2A"
- **THEN** el sistema rechaza el guardado con un error de validación

#### Scenario: IGTF inactivo

- **WHEN** se guarda un método de pago sin IGTF y con Código de Impresora Fiscal "01"
- **THEN** el método de pago se guarda sin error
