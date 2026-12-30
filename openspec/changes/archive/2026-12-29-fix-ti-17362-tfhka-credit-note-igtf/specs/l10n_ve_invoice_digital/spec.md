## ADDED Requirements

### Requirement: Nota de crédito total con el IGTF y las formas de pago de la factura

Una nota de crédito de cliente que revierte una factura por el mismo total y en la misma moneda DEBE (MUST) emitirse con la base y el importe de IGTF, el total a pagar y las formas de pago (`formasPago`) que informó esa factura, en `totales` y en `totalesOtraMoneda`, aunque la tasa del día sea otra. Los valores DEBEN (MUST) salir de lo último que se envió a The Factory HKA para la factura (`tfhka.api.log`), porque su cobro o su conciliación pueden cambiar después de emitida. Si la factura no se ha enviado o su historial ya se purgó, DEBEN (MUST) salir de los pagos conciliados con ella y de su «Mostrar cuadro de pago», sin contar lo que no es un cobro y no tiene código de forma de pago, como una retención. Un cobro sin código NO DEBE (MUST NOT) omitirse: DEBE (MUST) dejar la nota en error de datos, igual que a la factura. Una nota de crédito parcial no lleva IGTF y conserva sus propias formas de pago.

#### Scenario: Devolución total de una factura cobrada en divisas

- **WHEN** se digitaliza la nota de crédito total de una factura de 116,00 USD que informó 3,48 USD de IGTF y su forma de pago, con otra tasa del día
- **THEN** la nota informa el mismo IGTF, el mismo total a pagar de 119,48 USD, las mismas formas de pago y la tasa que heredó de la factura, en bolívares y en divisa

#### Scenario: Factura cobrada después de enviarla

- **WHEN** la factura se envió sin IGTF ni formas de pago, se cobró después en divisas y se digitaliza su nota de crédito total
- **THEN** la nota se emite sin IGTF ni formas de pago, igual que la factura

#### Scenario: Reversión con factura nueva

- **WHEN** se usa «Revertir y crear factura» sobre una factura enviada con IGTF, lo que rompe la conciliación con su pago
- **THEN** la nota de crédito conserva el IGTF y las formas de pago que informó la factura

#### Scenario: Factura sin historial de envío

- **WHEN** se digitaliza la nota de crédito total de una factura cobrada en divisas cuyo envío ya no está en el historial
- **THEN** el IGTF y las formas de pago se toman del estado actual de la factura en Odoo

#### Scenario: Retención conciliada en una factura sin historial de envío

- **WHEN** la factura sin historial tiene conciliada una retención cuyo diario no tiene código de forma de pago
- **THEN** la nota se emite sin informar la retención como forma de pago

#### Scenario: Cobro sin código en una factura sin historial de envío

- **WHEN** la factura sin historial tiene un cobro cuyo diario de banco no tiene código de forma de pago
- **THEN** la nota queda en error de datos, sin llamar a TFHKA

#### Scenario: Factura rechazada y vuelta a enviar

- **WHEN** TFHKA rechazó el primer envío de la factura y aceptó el segundo, ya cobrada en divisas
- **THEN** la nota informa los valores del segundo

#### Scenario: Factura emitida cuya respuesta se perdió

- **WHEN** TFHKA emitió la factura, su respuesta no llegó y la factura quedó registrada al consultarla
- **THEN** la nota informa los valores de ese envío, aunque la factura se haya cobrado después

#### Scenario: Devolución parcial

- **WHEN** se digitaliza una nota de crédito por un total menor que el de la factura
- **THEN** la nota no informa IGTF y su total a pagar es el de sus líneas

## MODIFIED Requirements

### Requirement: Monto de la factura afectada en notas de crédito y débito

Al digitalizar una nota de crédito o de débito, `montoFacturaAfectada` DEBE (MUST) ser el total de la factura afectada, expresado en la moneda del documento. Si hay registro de su envío (`tfhka.api.log`), DEBE (MUST) ser el `totalAPagar` que se envió, aunque la factura se haya cobrado o desconciliado después. Sin ese registro, y solo si la factura afectada tiene IGTF cobrado (`tax_totals["igtf"]["apply_igtf"]`) DEBE (MUST) enviarse su total con IGTF (`amount_total_igtf`, o `foreign_amount_total_igtf` cuando el documento va en la moneda de la compañía), que es lo que pagó el cliente. NO DEBE (MUST NOT) sumarse el IGTF sugerido que `l10n_ve_igtf` publica para una factura sin pagos en divisa.

#### Scenario: Factura afectada sin IGTF

- **WHEN** se digitaliza una NC o una ND de una factura de 11.043,20 sin IGTF cobrado
- **THEN** `montoFacturaAfectada` es `11043.2`, no `11374.5` (el total con un 3 % de IGTF sugerido)

#### Scenario: Factura afectada con IGTF cobrado

- **WHEN** la factura afectada se pagó en divisa y tiene IGTF cobrado
- **THEN** `montoFacturaAfectada` es su total con IGTF

#### Scenario: Reversión con factura nueva de una factura con IGTF

- **WHEN** se usa «Revertir y crear factura» sobre una factura enviada con IGTF y se digitaliza la nota
- **THEN** `montoFacturaAfectada` es el total que se envió con la factura, igual al total a pagar de la nota

#### Scenario: Documento en otra moneda que la compañía

- **WHEN** la NC o la ND va en una moneda distinta de la de la compañía
- **THEN** se aplica la misma regla con `amount_total` / `amount_total_igtf`, convertidos a la moneda del documento si la factura afectada está en otra
