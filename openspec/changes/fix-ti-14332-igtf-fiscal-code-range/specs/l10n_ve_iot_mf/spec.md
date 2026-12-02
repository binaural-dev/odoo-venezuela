## ADDED Requirements

### Requirement: Rango del método de pago fiscal en diarios con IGTF

Cuando un diario tiene IGTF activo (`is_igtf`, de `l10n_ve_igtf`), el sistema DEBE (MUST) exigir que su Método de Pago Fiscal (`payment_method`) sea un código numérico entre 20 y 24, ambos incluidos, y DEBE (MUST) rechazar al guardar cualquier otro valor con un error que indica el diario y el valor actual. Con IGTF inactivo, o si `l10n_ve_igtf` no está instalado, el sistema NO DEBE (MUST NOT) aplicar esta validación.

#### Scenario: Código fuera del rango con IGTF activo

- **WHEN** se guarda un diario con IGTF activo y Método de Pago Fiscal "01"
- **THEN** el sistema rechaza el guardado con un error de validación

#### Scenario: Códigos límite del rango con IGTF activo

- **WHEN** se guarda un diario con IGTF activo y Método de Pago Fiscal "20" (o "24")
- **THEN** el diario se guarda sin error

#### Scenario: Código no numérico con IGTF activo

- **WHEN** se guarda un diario con IGTF activo y Método de Pago Fiscal "2A"
- **THEN** el sistema rechaza el guardado con un error de validación

#### Scenario: IGTF inactivo

- **WHEN** se guarda un diario sin IGTF y con Método de Pago Fiscal "01"
- **THEN** el diario se guarda sin error
