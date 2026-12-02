## ADDED Requirements

### Requirement: Consistencia de foreign_balance con foreign_debit y foreign_credit

Toda linea contable DEBE cumplir `foreign_balance = foreign_debit - foreign_credit` despues de
cualquier recalculo de la linea, incluidas las lineas de impuesto y de termino de pago de un
asiento ya publicado. El recalculo de `foreign_debit` y `foreign_credit` NO DEBE dejar
`foreign_balance` con un valor desactualizado.

#### Scenario: Recalculo de una linea de impuesto o de termino de pago de un asiento publicado

- **WHEN** se publica una factura y luego se recalculan los montos alternos de sus lineas de
  impuesto o de termino de pago (por ejemplo tras cambiar el precio unitario en varias ocasiones
  consecutivas antes de publicar o al redistribuir el residual del termino de pago)
- **THEN** en cada una de esas lineas `foreign_balance` es igual a `foreign_debit - foreign_credit`

#### Scenario: Asiento nuevo

- **WHEN** se crea y publica una factura nueva con moneda alterna configurada en la compania
- **THEN** en todas las lineas del asiento `foreign_balance` es igual a
  `foreign_debit - foreign_credit`
