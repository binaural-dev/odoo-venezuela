## MODIFIED Requirements

### Requirement: Consulta de pagos de la orden original en reembolsos

En un reembolso, la pantalla de pago DEBE (MUST) ofrecer el botón "View Payments Origin", que consulta por RPC `pos.order.get_payments_order_refund` con las órdenes origen de las líneas reembolsadas y muestra en un popup los pagos originales con método y monto alterno. El monto alterno DEBE (MUST) ser el `foreign_amount` guardado del pago o, si el pago no tiene uno, el que resulta de la tasa de la orden (`_amount_to_foreign`); nunca el monto local con el símbolo de la divisa.

#### Scenario: Reembolso con orden origen

- **WHEN** el cajero abre la pantalla de pago de un reembolso y pulsa el botón
- **THEN** se listan los pagos de la orden original (método, etiqueta y monto alterno)

#### Scenario: Pago de unos Bs. que vale 0,00 en divisas

- **WHEN** el cajero abre "View Payments Origin" en el reembolso de una venta pagada con una línea de 3,51 Bs. (o con un vuelto de 3,51 Bs.) a 924,3534 Bs./$
- **THEN** esa línea muestra $ 0,00, no $ 3,51

#### Scenario: Pago guardado sin monto alterno

- **WHEN** el cajero abre "View Payments Origin" y un pago de la orden original no tiene `foreign_amount` (bundle anterior o pago del backend)
- **THEN** la línea muestra el monto local convertido con la tasa de su orden
- **AND** si esa orden tampoco tiene tasa, muestra 0,00
