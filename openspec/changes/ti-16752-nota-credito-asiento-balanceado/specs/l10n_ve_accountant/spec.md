## ADDED Requirements

### Requirement: Reversión de facturas con varias cuotas

`_reverse_moves` de `account.move` DEBE (MUST) producir una nota de crédito balanceada para cualquier factura (venta o compra), en cualquier moneda y con cualquier cantidad y combinación de términos de pago, donde cada cuota es el inverso de la original. Mientras se crea la reversión NO DEBE (MUST NOT) ejecutarse la distribución de la porción real, porque la reversión solo copia saldos que ya cuadraban; el contexto que lo evita NO DEBE (MUST NOT) filtrarse a los registros devueltos. (Antes: la distribución corría dos veces sobre la nota a medio armar e inflaba una cuota.)

#### Scenario: Términos 30% / 70%

- **WHEN** se revierte una factura de venta o de compra con términos «30% ahora, 70% a 60 días»
- **THEN** la nota de crédito queda balanceada y cada cuota es el inverso de la original

#### Scenario: Otra moneda o más cuotas

- **WHEN** la factura está en USD, EUR o en la moneda de la compañía, con 1, 3 o más cuotas, o con monto fijo más porcentajes
- **THEN** la nota de crédito queda balanceada y cada cuota es el inverso de la original

#### Scenario: Redondeo fuera de la reversión

- **WHEN** una factura en USD (~880 Bs/$) tiene una diferencia de redondeo de un centavo entre sus cuotas y no viene de una reversión
- **THEN** la distribución de la porción real sigue absorbiéndola
