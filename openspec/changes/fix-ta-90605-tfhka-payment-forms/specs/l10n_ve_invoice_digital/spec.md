## ADDED Requirements

### Requirement: Formas de pago completas en el documento TFHKA

Con «Mostrar cuadro de pago» activo, antes de enviar una factura a TFHKA el sistema DEBE (MUST) verificar que todos sus pagos lleguen a `formasPago`. Si la factura tiene pagos sin asiento contable (método de pago sin cuenta de pago) cuyo monto no cubre ninguna conciliación de la factura, el sistema DEBE (MUST) dejarla en error de datos, sin llamar a TFHKA, con un mensaje que nombre cada pago, su diario y su método de pago. Cada pago DEBE (MUST) informarse por lo aplicado a esta factura, en la moneda del pago, más su parte proporcional del IGTF del pago. Un error al armar `formasPago` NO DEBE (MUST NOT) enviar la factura sin ese bloque: DEBE (MUST) dejarla en error de datos con el motivo. La suma de `formasPago` en bolívares (las formas en divisa convertidas con su `tipoCambio`) DEBE (MUST) ser igual a lo pagado de la factura en la moneda de la compañía, sin los cruces con otras facturas o notas de crédito, más el IGTF del documento, con un margen por redondeo y por la diferencia de cambio de la factura; si no coincide, el sistema DEBE (MUST) dejarla en error de datos mostrando ambos montos.

#### Scenario: Pago sin asiento

- **WHEN** la factura tiene un pago del diario Efectivo Bs. cuyo método de pago no tiene cuenta, y se genera su factura digital
- **THEN** queda en error de datos con un mensaje que nombra el pago, el diario y el método de pago, sin llamar a TFHKA

#### Scenario: Formas de pago completas

- **WHEN** la factura de 116 se pagó con Efectivo Bs. 40, Banesco 40 y BNC 36, todos con asiento
- **THEN** sale con las tres formas (08, 02 y 05) y la suma coincide con el total

#### Scenario: Un pago para varias facturas

- **WHEN** una sola transferencia de 200 paga una factura de 116 y otra de 84
- **THEN** cada factura informa lo que se le aplicó (116 y 84) y la suma cuadra

#### Scenario: Cobro de más

- **WHEN** un pago de 150 paga una factura de 116
- **THEN** la factura informa 116

#### Scenario: Pago sin asiento cubierto por una conciliación

- **WHEN** un pago sin asiento de 116 quedó `reconciled` porque la factura se concilió con un asiento de banco por 116
- **THEN** la factura sale con la forma de ese asiento y no se bloquea

#### Scenario: Pago sin asiento validado sin conciliar

- **WHEN** un pago sin asiento quedó `reconciled` con «Validar», sin conciliar nada
- **THEN** la factura queda en error de datos nombrando el pago

#### Scenario: Falta un pago en formasPago

- **WHEN** la suma de `formasPago` es 76 y la factura se pagó 116
- **THEN** queda en error de datos con los dos montos

#### Scenario: IGTF y pagos en divisa

- **WHEN** un pago en USD con IGTF, a una tasa distinta de la de la factura, paga una o varias facturas
- **THEN** cada factura informa lo aplicado más su parte del IGTF, y la suma en bolívares cuadra con lo pagado más el IGTF

#### Scenario: Cruce con nota de crédito

- **WHEN** la factura de 116 se cruzó con una nota de crédito de 58 y se cobraron 58
- **THEN** una sola forma de 58 cuadra: el cruce no es forma de pago

#### Scenario: Error al armar formasPago

- **WHEN** falla el armado de una forma de pago
- **THEN** la factura queda en error de datos con el motivo, en vez de salir sin `formasPago`
