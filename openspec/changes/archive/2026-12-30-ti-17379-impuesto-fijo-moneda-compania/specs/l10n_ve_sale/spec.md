## ADDED Requirements

### Requirement: Impuesto fijo en el subtotal alterno de la orden

Los montos alternos de la orden de venta SHALL convertir el impuesto fijo desde la moneda de la compañía con la tasa de la orden, igual que su factura.

#### Scenario: Orden en moneda extranjera y su factura

- **GIVEN** un impuesto fijo de 100 Bs y una orden en USD o EUR
- **WHEN** se confirma y se factura
- **THEN** la orden y la factura muestran el mismo impuesto fijo en Bs, en la moneda del documento y en la alterna (`test_fixed_tax_currency_sale`)
