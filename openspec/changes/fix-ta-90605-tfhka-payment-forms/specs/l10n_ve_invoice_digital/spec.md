## ADDED Requirements

### Requirement: Formas de pago completas en el documento TFHKA

Con «Mostrar cuadro de pago» activo, antes de enviar una factura a TFHKA el sistema DEBE (MUST) verificar que todos sus pagos lleguen a `formasPago`. Si la factura tiene pagos sin asiento contable (método de pago sin cuenta de pago), el sistema DEBE (MUST) dejarla en error de datos, sin llamar a TFHKA, con un mensaje que nombre cada pago, su diario y su método de pago. Un error al armar `formasPago` NO DEBE (MUST NOT) enviar la factura sin ese bloque: DEBE (MUST) dejarla en error de datos con el motivo. La suma de `formasPago` en bolívares (las formas en divisa convertidas con su `tipoCambio`) DEBE (MUST) ser igual a lo pagado de la factura en la moneda de la compañía, sin los cruces con otras facturas o notas de crédito, más el IGTF del documento, con un margen por redondeo y por la diferencia de cambio de la factura; si no coincide, el sistema DEBE (MUST) dejarla en error de datos mostrando ambos montos.

#### Scenario: Pago sin asiento

- **WHEN** la factura tiene un pago del diario Efectivo Bs. cuyo método de pago no tiene cuenta, y se genera su factura digital
- **THEN** queda en error de datos con un mensaje que nombra el pago, el diario y el método de pago, sin llamar a TFHKA

#### Scenario: Formas de pago completas

- **WHEN** la factura de 116 se pagó con Efectivo 60 y Banesco 56, todos con asiento
- **THEN** sale con las dos formas y la suma coincide con lo pagado

#### Scenario: Falta un pago en formasPago

- **WHEN** la suma de `formasPago` es 76 y la factura se pagó 116
- **THEN** queda en error de datos con los dos montos

#### Scenario: IGTF y pagos en divisa

- **WHEN** un pago en divisa incluye el IGTF del documento
- **THEN** la suma de `formasPago` en bolívares se compara con lo pagado más el IGTF

#### Scenario: Cruce con nota de crédito

- **WHEN** la factura de 116 se cruzó con una nota de crédito de 58 y se cobraron 58
- **THEN** una sola forma de 58 cuadra: el cruce no es forma de pago

#### Scenario: Error al armar formasPago

- **WHEN** falla el armado de una forma de pago
- **THEN** la factura queda en error de datos con el motivo, en vez de salir sin `formasPago`
