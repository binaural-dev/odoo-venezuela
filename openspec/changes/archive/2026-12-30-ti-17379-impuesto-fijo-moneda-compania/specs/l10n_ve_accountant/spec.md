## ADDED Requirements

### Requirement: Impuesto fijo expresado en moneda de la compañía

En compañías con país fiscal Venezuela, el monto de un impuesto de tipo fijo SHALL interpretarse en la moneda de la compañía y convertirse con la tasa del documento, tanto a la moneda del documento como a la moneda alterna. La línea de impuesto en moneda de la compañía SHALL conservar el monto exacto (cantidad × monto del impuesto), salvo que el usuario haya escrito a mano el monto en la moneda del documento.

#### Scenario: Factura en moneda extranjera

- **GIVEN** una compañía en VEF con moneda alterna USD, tasas USD 500 y EUR 600, y un impuesto fijo de 100 Bs
- **WHEN** se factura una cantidad de 10 en EUR
- **THEN** el impuesto fijo es 1,67 EUR, 1.000,00 VEF y 2,00 USD, y el asiento cuadra en las dos monedas (`test_third_currency_invoice`)

#### Scenario: Factura en la moneda de la compañía

- **WHEN** la misma factura se hace en VEF
- **THEN** el impuesto fijo es 1.000,00 VEF y 2,00 USD (`test_company_currency_invoice`)
