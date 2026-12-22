## ADDED Requirements

### Requirement: Formas de pago completas en el documento TFHKA

Con «Mostrar cuadro de pago» activo, antes de enviar una factura a TFHKA el sistema DEBE (MUST) verificar que todos sus pagos lleguen a `formasPago`. Si la factura tiene pagos sin asiento contable (método de pago sin cuenta de pago) cuyo monto no cubre ninguna conciliación de la factura, el sistema DEBE (MUST) dejarla en error de datos, sin llamar a TFHKA, con un mensaje que nombre cada pago, su diario y su método de pago. Cada pago DEBE (MUST) informarse por lo que el cliente pagó de esta factura, en la moneda del pago, más la parte del IGTF que le toca, también si es un anticipo cruzado: sin lo que se llevó a otra cuenta (diferencia marcada como pagada o descuento por pronto pago) y sin el sobrante de un cobro de más. Un error al armar `formasPago` NO DEBE (MUST NOT) enviar la factura sin ese bloque: DEBE (MUST) dejarla en error de datos con el motivo. La suma de `formasPago` en bolívares (las formas en divisa convertidas con su `tipoCambio`) DEBE (MUST) ser igual a lo pagado de la factura en la moneda de la compañía, sin los cruces con otras facturas o notas de crédito ni lo que se llevó a otra cuenta, más el IGTF del documento. El margen DEBE (MUST) cubrir solo el redondeo de cada forma (monto y tipo de cambio), el del IGTF en la moneda del pago y la diferencia de cambio de la factura con su porcentaje de IGTF (con dólares a 860, unos 9 Bs. por forma, cerca de un centavo de dólar, más esa diferencia); si no coincide, el sistema DEBE (MUST) dejarla en error de datos mostrando ambos montos.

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

#### Scenario: Factura en bolívares pagada en USD con IGTF

- **WHEN** una factura de 116.000 Bs. se paga con 138,91 USD, IGTF incluido, a 860,1753
- **THEN** la factura sale: la diferencia de 6,95 Bs. es el redondeo del pago y del IGTF en dólares

#### Scenario: Diferencia marcada como pagada

- **WHEN** una factura de 116.000 se paga con 115.000 y la diferencia se marca como pagada
- **THEN** la factura sale e informa 115.000, lo que entró al banco

#### Scenario: Anticipo con IGTF

- **WHEN** un anticipo de 1.030 USD con IGTF se cruza con una factura de 1.000 USD
- **THEN** la forma informa 1.030, con el IGTF del cruce, y la suma cuadra

#### Scenario: Falta un pago y hay diferencia de cambio

- **WHEN** una factura en USD se pagó con dos pagos a otra tasa y uno no está en `formasPago`
- **THEN** queda en error de datos: el margen por la diferencia de cambio no tapa el pago que falta

#### Scenario: Cruce con nota de crédito

- **WHEN** la factura de 116 se cruzó con una nota de crédito de 58 y se cobraron 58
- **THEN** una sola forma de 58 cuadra: el cruce no es forma de pago

#### Scenario: Error al armar formasPago

- **WHEN** falla el armado de una forma de pago
- **THEN** la factura queda en error de datos con el motivo, en vez de salir sin `formasPago`
