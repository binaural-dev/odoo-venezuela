## ADDED Requirements

### Requirement: Los asientos que no son facturas cuadran en moneda alterna

Cuando los apuntes de un asiento que no es factura calculan su importe alterno convirtiendo su balance (rama de conversión de `_get_non_invoice_foreign_value`), el sistema DEBE (MUST) asignar la diferencia de redondeo a un solo apunte: el convertido de mayor importe alterno absoluto.

Si las demás líneas del asiento (ajuste manual, moneda alterna, `not_foreign_recalculate`) difieren de la conversión exacta de su balance solo por redondeo (medio céntimo por línea como máximo), el asiento DEBE (MUST) quedar cuadrado en moneda alterna contra ellas. Si difieren más, vienen de otra tasa: esa diferencia NO DEBE (MUST NOT) absorberse y los apuntes convertidos solo DEBEN (MUST) sumar el redondeo de su total.

Las líneas que no se convierten NO DEBEN (MUST NOT) recibir la diferencia. Los importes en moneda de la compañía NO cambian.

#### Scenario: Asiento con tres débitos y un crédito

- **WHEN** a 40 Bs/USD se registra un asiento con tres débitos de 10,21 Bs y un crédito de 30,63 Bs
- **THEN** cada débito queda en 0,26 USD y el crédito en 0,78 USD, y el asiento cuadra en USD

#### Scenario: Cobro repartido entre facturas

- **WHEN** el haber trae su USD fijo por ajuste (0,26 y 0,51) y el debe son tres líneas de 10,21 Bs convertidas a 40 Bs/USD
- **THEN** una de las líneas del debe baja a 0,25 USD, el asiento cuadra en 0,77 USD y las líneas del haber no cambian

#### Scenario: Línea fija a otra tasa

- **WHEN** el haber trae 1,00 USD fijo por 30,63 Bs y el debe convierte 30,63 Bs a 40 Bs/USD
- **THEN** el debe queda en 0,77 USD y la diferencia no se esconde

#### Scenario: Asiento ya cuadrado

- **WHEN** la suma de los alternos redondeados ya es igual al alterno del total
- **THEN** ningún apunte cambia

#### Scenario: Edición de las líneas

- **WHEN** se modifican los importes de un asiento y se recalculan sus apuntes
- **THEN** la diferencia de redondeo se vuelve a calcular y el asiento sigue cuadrado en USD

#### Scenario: Ajuste manual

- **WHEN** un apunte tiene un ajuste manual de débito o crédito alterno
- **THEN** su valor se respeta y no recibe la diferencia de redondeo
