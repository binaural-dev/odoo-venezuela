## ADDED Requirements

### Requirement: El pago consume en moneda alterna lo que corresponde a cada cuota
Cuando una conciliación parcial cierra una línea de un documento y deja abierta la contraparte, a la
misma tasa y con diferencia de a lo sumo una unidad de redondeo, la contraparte SHALL consumir el
monto alterno de la línea cerrada, y la conciliación parcial SHALL guardar lo consumido por cada lado.

#### Scenario: Un pago cubre dos cuotas
- **WHEN** se paga completa una factura de 200 VEF a dos cuotas con la tasa 949,2226
- **THEN** el pago consume 0,11 y 0,10 y no se crea ningún asiento de diferencial

#### Scenario: Desconciliar una cuota y volver a conciliarla
- **WHEN** se desconcilia cualquiera de las dos cuotas y se concilia de nuevo
- **THEN** la factura queda saldada en ambas monedas sin asiento de diferencial

#### Scenario: Dos pagos separados
- **WHEN** la factura se paga con dos pagos de 100 VEF
- **THEN** se crea un asiento de diferencial de 0,01, porque los pagos suman 0,22 contra 0,21
