## ADDED Requirements

### Requirement: El vuelto en moneda nacional llega a la máquina fiscal

Para una factura sin pagos en divisa marcada con `has_change`, el driver SHALL
leer el monto a pagar de S2 antes de los pagos y, si los pagos agrupados por
método lo superan, SHALL mandarlos todos como pagos parciales `2XX` por lo
entregado, de menor a mayor, sin `1XX`, y cerrar con `199`. En cualquier otro
caso SHALL mantener el cierre con `1XX` por el método de mayor monto.

#### Scenario: Vuelto en un método

- **GIVEN** una factura con monto a pagar 34.479,63 marcada con vuelto
- **WHEN** se paga con 37.590,22 en el método 19
- **THEN** el driver manda `219` por 37.590,22, ningún `1XX`, y cierra con `199`

#### Scenario: Vuelto en varios métodos

- **GIVEN** una factura con monto a pagar 17.316,00 marcada con vuelto
- **WHEN** se paga con 15.000 en el método 01 y 5.000 en el 02
- **THEN** el driver manda `202` por 5.000 y después `201` por 15.000, sin `1XX`

#### Scenario: Diferencia de redondeo

- **GIVEN** una factura marcada con vuelto cuyo monto a pagar en S2 es 17.316,01
- **WHEN** los pagos suman 17.316,00
- **THEN** el driver cierra con `101` como antes

#### Scenario: Sin vuelto

- **GIVEN** una factura sin la marca de vuelto
- **WHEN** se arman los pagos
- **THEN** el driver no lee S2 y cierra con `1XX` como antes

### Requirement: El PdV marca la venta con vuelto

`get_data_invoice` SHALL marcar `has_change` en una venta (no en una nota de
crédito) cuando `order.change` es distinto de 0 o algún pago es negativo, y
`_convertOrderForDriver` SHALL pasar la marca al driver. Los pagos negativos no
SHALL enviarse a la máquina.

#### Scenario: Orden cuadrada

- **GIVEN** una venta cobrada con 120 en efectivo y un vuelto de −20 registrado en Tarjeta
- **WHEN** se arman los datos de la factura fiscal
- **THEN** la venta va marcada con vuelto y solo se envía el pago de 120
