## ADDED Requirements

### Requirement: Los asientos que no son facturas cuadran en moneda alterna

En un asiento que no es factura, los apuntes que valoran su balance a la tasa (rama de conversión de `_get_non_invoice_foreign_value`) DEBEN (MUST) sumar en la moneda alterna el redondeo de su total exacto. La diferencia entre la suma de sus valores redondeados y ese redondeo DEBE (MUST) repartirse de a una unidad de la moneda alterna entre los apuntes que pueden absorberla, empezando por los que más perdieron al redondear (mayor resto).

NO DEBEN (MUST NOT) absorber la diferencia los apuntes de banco o caja, CxC, CxP, cuentas de anticipo, las cuentas del diario (principal, transitoria, pagos o cobros pendientes) ni las de origen y destino del pago, porque su monto alterno se concilia contra la factura o el extracto. La decisión va por el papel de la cuenta y no por la marca `reconcile`: una cuenta de gasto, ingreso o diferencial cambiario marcada como conciliable sí puede absorberla. Si ningún apunte puede absorberla, el asiento DEBE (MUST) quedar como estaba.

Las líneas en la moneda alterna, con ajuste manual o con `not_foreign_recalculate` DEBEN (MUST) conservar su monto y no entran al reparto: si su valor viene de otra tasa, la diferencia es real y DEBE (MUST) quedar a la vista. Los importes en la moneda de la compañía NO cambian. Al cambiar el debe, el haber, la cuenta, el ajuste manual o `not_foreign_recalculate` de un apunte, el reparto DEBE (MUST) recalcularse con todos los apuntes del asiento.

#### Scenario: Asiento con tres débitos y un crédito

- **WHEN** a 40 Bs/USD se registra un asiento manual con tres débitos de 10,21 Bs y un crédito de 30,63 Bs
- **THEN** dos débitos quedan en 0,26 USD, uno en 0,25 USD, el crédito en 0,77 USD y el asiento cuadra en USD

#### Scenario: Asiento ya cuadrado

- **WHEN** la suma de los alternos redondeados ya es igual al redondeo del total exacto
- **THEN** ningún apunte cambia

#### Scenario: Pago con diferencia cancelada contra una cuenta conciliable

- **GIVEN** una cuenta de pérdida en diferencial cambiario marcada como conciliable, como en el plan `l10n_ve`
- **WHEN** a 40 Bs/USD una factura de 20,59 Bs se paga con 10,30 Bs y la diferencia de 10,29 Bs se cancela contra esa cuenta
- **THEN** el banco queda en 0,26 USD, la CxC en 0,51 USD, la diferencia en 0,25 USD, el asiento cuadra en USD y al conciliar no se crea un asiento de diferencia en cambio

#### Scenario: Pago de más con la ganancia en una cuenta conciliable

- **WHEN** a 40 Bs/USD una factura de 20,59 Bs se paga con 31,01 Bs y la diferencia de 10,42 Bs va a una cuenta de ganancia en diferencial conciliable
- **THEN** el banco queda en 0,78 USD, la CxC en 0,51 USD y la ganancia en 0,27 USD

#### Scenario: Banco y CxC conservan su conversión

- **WHEN** un asiento tiene banco 10,30 Bs y gasto 10,29 Bs contra CxC 20,59 Bs a 40 Bs/USD
- **THEN** el banco queda en 0,26 USD y la CxC en 0,51 USD aunque sea la que más perdió al redondear, y el gasto absorbe el céntimo (0,25 USD)

#### Scenario: Ningún apunte puede absorber la diferencia

- **WHEN** todos los apuntes valorados a la tasa son de banco o CxC
- **THEN** cada uno conserva su conversión y el asiento queda como estaba

#### Scenario: Línea fija de otra tasa

- **WHEN** dos débitos de 1.800 Bs se valoran a la tasa y el crédito trae 100,00 USD fijos en la moneda alterna
- **THEN** los débitos suman 90,00 USD, el crédito sigue en 100,00 USD y la diferencia no se esconde

#### Scenario: Quitar un ajuste manual

- **WHEN** se quita el ajuste manual de un apunte del asiento
- **THEN** se recalcula el reparto de todos los apuntes y el asiento vuelve a cuadrar en USD

#### Scenario: Línea excluida del recálculo

- **WHEN** un apunte tiene `not_foreign_recalculate` y cambian los ajustes de los demás
- **THEN** su monto alterno no cambia
