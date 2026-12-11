## ADDED Requirements

### Requirement: Saldo en moneda alterna nulo en líneas conciliadas

`account.move.line` DEBE (MUST) mostrar `foreign_amount_residual` y `foreign_amount_residual_currency` en cero cuando la línea está conciliada por completo, sin importar que la conciliación se haya registrado a una tasa de la moneda alterna distinta a la de la factura. `account.move` DEBE (MUST) reflejar ese cero en `foreign_amount_residual`.

#### Scenario: Factura pagada a una tasa distinta

- **WHEN** una factura se paga por completo en la moneda de la compañía en una fecha cuya tasa de la moneda alterna difiere de la tasa de la factura
- **THEN** la línea de cuentas por cobrar o pagar queda con `foreign_amount_residual` en cero y la factura con `foreign_amount_residual` en cero

#### Scenario: Pago parcial

- **WHEN** una factura tiene un pago parcial y la línea no queda conciliada por completo
- **THEN** la línea conserva el saldo pendiente en moneda alterna

#### Scenario: Desconciliación

- **WHEN** se desconcilia el pago de una factura que estaba pagada
- **THEN** el saldo en moneda alterna de la línea se recalcula y deja de ser cero

### Requirement: Corrección de residuales ya almacenados al actualizar el módulo

La actualización a la versión `17.0.0.0.68` DEBE (MUST) poner en cero el `foreign_amount_residual` y el `foreign_amount_residual_currency` almacenados de las líneas ya conciliadas por completo, usando el mismo cálculo del modelo. La actualización NO DEBE (MUST NOT) modificar líneas no conciliadas, líneas con conciliación parcial ni líneas cuyo asiento esté en un período bloqueado por `tax_lock_date` o `fiscalyear_lock_date` de su compañía.

#### Scenario: Factura pagada antes de la actualización

- **WHEN** se actualiza el módulo y existe una línea conciliada por completo con un residual en moneda alterna distinto de cero
- **THEN** la línea queda con ambos residuales en cero

#### Scenario: Línea no conciliada o con pago parcial

- **WHEN** se actualiza el módulo y la línea no está conciliada por completo
- **THEN** sus residuales almacenados no cambian

#### Scenario: Período bloqueado

- **WHEN** se actualiza el módulo y el asiento de la línea tiene fecha igual o anterior a `tax_lock_date` o `fiscalyear_lock_date` de la compañía
- **THEN** sus residuales almacenados no cambian

#### Scenario: Ejecución repetida

- **WHEN** la migración se ejecuta más de una vez
- **THEN** el resultado es el mismo que tras la primera ejecución
