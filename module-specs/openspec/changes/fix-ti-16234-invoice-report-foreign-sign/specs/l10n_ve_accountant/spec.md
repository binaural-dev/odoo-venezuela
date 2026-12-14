## ADDED Requirements

### Requirement: Signo de los montos en moneda alterna del reporte de facturas

`account.invoice.report` DEBE (MUST) mostrar `foreign_subtotal` y `foreign_price_total` con el mismo signo que `price_subtotal` y `price_total` según el tipo de documento: positivo en facturas de cliente y notas de crédito de proveedor, negativo en notas de crédito de cliente, facturas de proveedor y recibos de proveedor.

#### Scenario: Factura de cliente

- **WHEN** se publica una factura de cliente (`out_invoice`) con moneda alterna configurada en la compañía
- **THEN** las líneas del reporte muestran `foreign_subtotal` y `foreign_price_total` mayores que cero

#### Scenario: Nota de crédito de cliente

- **WHEN** se publica una nota de crédito de cliente (`out_refund`)
- **THEN** las líneas del reporte muestran `foreign_subtotal` y `foreign_price_total` menores que cero

#### Scenario: Factura de proveedor

- **WHEN** se publica una factura de proveedor (`in_invoice`)
- **THEN** las líneas del reporte muestran `foreign_subtotal` y `foreign_price_total` menores que cero

#### Scenario: Nota de crédito de proveedor

- **WHEN** se publica una nota de crédito de proveedor (`in_refund`)
- **THEN** las líneas del reporte muestran `foreign_subtotal` y `foreign_price_total` mayores que cero
