## ADDED Requirements

### Requirement: El vuelto en moneda nacional llega a la máquina fiscal

Para una factura sin pagos en divisa marcada con `has_change`, el driver SHALL
leer el monto a pagar de S2 antes de los pagos y, si los pagos agrupados por
método lo superan, SHALL mandarlos todos como pagos parciales `2XX` por lo
entregado, de menor a mayor, sin `1XX`, y cerrar con `199`.

#### Scenario: Vuelto en un método

- **GIVEN** una factura con monto a pagar 34.479,63 marcada con vuelto
- **WHEN** se paga con 37.590,22 en el método 19
- **THEN** el driver manda `219` por 37.590,22, ningún `1XX`, y cierra con `199`

#### Scenario: Vuelto en varios métodos

- **GIVEN** una factura con monto a pagar 17.316,00 marcada con vuelto
- **WHEN** se paga con 15.000 en el método 01 y 5.000 en el 02
- **THEN** el driver manda `202` por 5.000 y después `201` por 15.000, sin `1XX`

#### Scenario: Se pierde la respuesta del pago que cruza el total

- **GIVEN** una factura con vuelto pagada con 20.000 en el método 19
- **WHEN** el `219` no recibe respuesta y S2 muestra el pago registrado
- **THEN** el driver no reenvía el `219` y cierra con `199`

### Requirement: Fuera de ese caso el cierre sigue con 1XX

El driver SHALL mantener el cierre con `1XX` por el método de mayor monto si la
factura no tiene la marca de vuelto, si S2 no se puede leer, si los pagos no
superan el monto a pagar o si los pagos anteriores al último ya lo cubren.

#### Scenario: Diferencia de redondeo

- **GIVEN** una factura marcada con vuelto cuyo monto a pagar en S2 es 17.316,01
- **WHEN** los pagos suman 17.316,00
- **THEN** el driver cierra con `101` como antes

#### Scenario: Sin vuelto

- **GIVEN** una factura sin la marca de vuelto
- **WHEN** se arman los pagos
- **THEN** el driver no lee S2 y cierra con `1XX` como antes

#### Scenario: S2 no se puede leer

- **GIVEN** una factura marcada con vuelto y una máquina que no responde a S2
- **WHEN** se paga con 20.000 en el método 19
- **THEN** el driver cierra con `119` como sin vuelto

#### Scenario: Un pago anterior al último ya cubre el monto a pagar

- **GIVEN** una factura con monto a pagar 17.316,00 marcada con vuelto
- **WHEN** se paga con 18.000 en el método 02 y 20.000 en el 01
- **THEN** el driver manda `202` por 18.000 y cierra con `101`

### Requirement: Solo la factura usa el monto a pagar

Las notas de crédito y de débito SHALL armar los pagos como antes, aunque sus
datos traigan la marca de vuelto o un monto a pagar.

#### Scenario: Nota de crédito

- **GIVEN** una nota de crédito cuyos datos traen vuelto y monto a pagar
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

#### Scenario: Nota de crédito con pago negativo

- **GIVEN** un reembolso con un pago negativo y otro positivo
- **WHEN** se arman los datos de la nota de crédito fiscal
- **THEN** la nota no va marcada con vuelto
