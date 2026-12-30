## ADDED Requirements

### Requirement: Consistencia de foreign_balance con foreign_debit y foreign_credit

Toda linea contable DEBE cumplir `foreign_balance = foreign_debit - foreign_credit` despues de
cualquier recalculo de la linea, incluidas las lineas de impuesto y de termino de pago de un
asiento ya publicado. El recalculo de `foreign_debit` y `foreign_credit` NO DEBE dejar
`foreign_balance` con un valor desactualizado.

#### Scenario: Cambios de precio antes de publicar

- **WHEN** se cambia el precio unitario de una factura en borrador en varias ocasiones
  consecutivas y luego se publica
- **THEN** en todas las lineas del asiento `foreign_balance` es igual a
  `foreign_debit - foreign_credit`

#### Scenario: Redistribucion del residual al publicar

- **WHEN** se publica una factura y se redistribuye el residual del termino de pago entre sus
  lineas de termino de pago, o se recalculan sus lineas de impuesto
- **THEN** en cada una de esas lineas `foreign_balance` es igual a `foreign_debit - foreign_credit`

#### Scenario: Recalculo con foreign_balance desactualizado

- **WHEN** se recalcula `foreign_debit`/`foreign_credit` de una linea de impuesto o de termino
  de pago cuyo `foreign_balance` esta desactualizado
- **THEN** `foreign_debit` y `foreign_credit` conservan sus valores (no se copian desde
  `foreign_balance`)

#### Scenario: Asiento nuevo

- **WHEN** se crea y publica una factura nueva con moneda alterna configurada en la compania
- **THEN** en todas las lineas del asiento `foreign_balance` es igual a
  `foreign_debit - foreign_credit`
