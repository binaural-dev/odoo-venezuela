## ADDED Requirements

### Requirement: Nota de crédito o débito de una factura en dos monedas

Una nota de crédito o de débito DEBE (MUST) heredar de su factura la opción «Factura multimoneda» y la moneda de línea, y conservarlas aunque su propia tarifa esté en la moneda base y no tenga cobros. Es el caso de una factura con tarifa en bolívares y «Mostrar cuadro de pago», que pasa a dos monedas al cobrarla en divisa. Si la factura va en una sola moneda y la tarifa de la nota está en la moneda base, la opción DEBE (MUST) seguir bloqueada. Abrir una factura publicada que ya tiene nota, una nota publicada o un documento digitalizado NO DEBE (MUST NOT) apagarle la multimoneda que ya tiene; una factura sin nota que pierde su cobro en divisa DEBE (MUST) volver a una sola moneda. Un documento digitalizado NO DEBE (MUST NOT) recibirla después por un cobro. Al marcar «Mostrar cuadro de pago» en una factura con tarifa en bolívares ya cobrada en divisa, la moneda de línea DEBE (MUST) ser la del cobro.

#### Scenario: Nota de una factura en bolívares cobrada en divisa

- **WHEN** se crea la nota de crédito o de débito de una factura con tarifa en bolívares, «Mostrar cuadro de pago» y un cobro en dólares
- **THEN** la nota se crea en dos monedas, con el dólar como moneda de línea, y las conserva al abrirla

#### Scenario: Reversión con factura nueva

- **WHEN** se usa «Revertir y crear factura» sobre esa factura, lo que rompe la conciliación con su cobro
- **THEN** la nota de crédito se publica y conserva las dos monedas

#### Scenario: Nota de una factura en una sola moneda

- **WHEN** se activa «Factura multimoneda» en la nota de una factura en bolívares que va en una sola moneda
- **THEN** se rechaza, porque no hay segunda moneda que informar

#### Scenario: Factura original tras «Revertir y crear factura»

- **WHEN** se abre la factura original, ya sin su cobro conciliado
- **THEN** conserva las dos monedas, y la nota también

#### Scenario: Cobro en divisa anulado antes de enviar

- **WHEN** se rompe la conciliación del cobro en dólares de una factura publicada, sin nota y sin digitalizar, y se abre
- **THEN** vuelve a una sola moneda

#### Scenario: Factura digitalizada y cobrada después

- **WHEN** una factura enviada en una sola moneda se cobra en divisa y se abre
- **THEN** sigue en una sola moneda

#### Scenario: Casilla marcada después de cobrar

- **WHEN** se marca «Mostrar cuadro de pago» en una factura con tarifa en bolívares ya cobrada en dólares
- **THEN** la factura pasa a dos monedas con el dólar como moneda de línea y se puede digitalizar
