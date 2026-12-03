## ADDED Requirements

### Requirement: IGTF de la caja en otra moneda calculado desde los Bs.

En una caja cuya moneda NO es la de la compañía, el IGTF de cada pago en divisa DEBE (MUST) calcularse en la
moneda de la compañía sobre los Bs. de la porción de base que cubre ese pago (el mismo monto que recibe la máquina
fiscal), y el IGTF en la moneda de la caja DEBE (MUST) derivarse de él. `l10n_ve_pos_igtf` DEBE (MUST) consultar
ese cálculo por `_getCompanyIgtfForPayment(payment, excludeLine, base)` solo si el método existe, desde el
único cálculo por línea (`_igtfLineAmounts`, del que sale `_igtfLineAmount`), y guardar el IGTF en Bs. en
`company_igtf_amount` de la línea y de la orden. El total con IGTF tecleado en una línea (`dueWithOwnIgtf`) DEBE
(MUST) consultarlo con la propia línea como `excludeLine`, para esperar el mismo IGTF que `update_igtf` generará.
El renglón «TOTAL a Pagar con IGTF» (`get_total_with_igtf`, `get_foreign_total_with_igtf`) DEBE (MUST) consultarlo
sin línea (`payment` null) con la factura completa como base. Sin ese método, o con resultado nulo, el cálculo NO
DEBE (MUST NOT) cambiar. La caja en la moneda de la compañía NO DEBE (MUST NOT) cambiar.

#### Scenario: Orden de $ 237,63 pagada en divisa

- **GIVEN** una caja USD con la compañía en Bs., orden de $ 237,63 (219.654,10 Bs.) a 924,3534
- **WHEN** se paga con Efectivo $ y el gancho devuelve local 7,13 y company 6.589,62
- **THEN** la línea lleva `igtf_amount` 7,13 y `company_igtf_amount` 6.589,62, igual que la orden

#### Scenario: Total del panel desde los Bs.

- **GIVEN** una orden de $ 10,50 en la caja USD (3 % en la caja: $ 0,32) y el gancho devuelve local 0,31
- **THEN** «TOTAL a Pagar con IGTF» muestra $ 10,81, el total que se cobrará

#### Scenario: Sin el gancho

- **GIVEN** que `_getCompanyIgtfForPayment` no existe, o devuelve null
- **WHEN** se actualiza el IGTF
- **THEN** el IGTF es el 3 % de la base cubierta y `company_igtf_amount` queda en 0

### Requirement: Asiento con el IGTF en Bs. de la caja en otra moneda

El IGTF del pago (`igtf_amount`) DEBE (MUST) convertirse a la moneda de la compañía con la tasa del pago. Si
`company_igtf_amount` no es 0 y la moneda del pago no es la de la compañía, la línea del IGTF DEBE (MUST) usar ese
monto en la moneda de la compañía y la cuenta por cobrar el resto, con el mismo signo. Con 0 se convierte como
siempre.

#### Scenario: Asiento con el IGTF calculado en Bs.

- **GIVEN** un pago de $ 103 con `company_igtf_amount` 2.773,06 en una caja USD
- **WHEN** se crea el asiento de pago
- **THEN** el crédito del IGTF es 2.773,06 y el de la CxC es 103 × tasa − 2.773,06
- **AND** el asiento cuadra

#### Scenario: Orden sin IGTF en Bs.

- **GIVEN** un pago con `company_igtf_amount` 0
- **WHEN** se crea el asiento
- **THEN** el IGTF es `igtf_amount` × tasa, como antes

### Requirement: Reembolso devuelve el IGTF en Bs. cobrado en la orden original

Además del IGTF en la moneda de la caja, `get_refund_igtf` DEBE (MUST) devolver `company_igtf_amount` y
`refunded_company_igtf_amount` (Bs., positivos; 0 si la venta no lo guardó). El PdV DEBE (MUST) repartir el IGTF
en Bs. prorrateado entre las líneas de pago del reembolso y fijar `company_igtf_amount` de la orden; si alguna
original tiene IGTF sin su monto en Bs., `company_igtf_amount` DEBE (MUST) quedar en 0.

#### Scenario: Reembolso total de una venta con IGTF en Bs.

- **GIVEN** una venta con IGTF $ 7,13 y 6.589,62 Bs.
- **WHEN** se reembolsa completa
- **THEN** la orden y la línea llevan `company_igtf_amount` -6.589,62

#### Scenario: Venta anterior sin IGTF en Bs.

- **GIVEN** una venta con IGTF pero `company_igtf_amount` 0
- **WHEN** se reembolsa
- **THEN** `company_igtf_amount` del reembolso es 0 y el asiento convierte como antes
