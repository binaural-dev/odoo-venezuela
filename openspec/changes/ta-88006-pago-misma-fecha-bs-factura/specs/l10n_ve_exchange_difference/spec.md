## ADDED Requirements

### Requirement: Fecha del asiento de diferencia en compras

El asiento interno de diferencial cambiario de una factura de proveedor DEBE (MUST) llevar la fecha de la factura (la más reciente de los dos apuntes, como el asiento nativo), no la del pago ni la del anticipo. La regla del diario solo se aplica cuando la fecha cae en un periodo bloqueado.

#### Scenario: Pago de compra posterior a la factura

- **GIVEN** una factura de proveedor del día 0 pagada el día 3 con diferencial real
- **WHEN** se genera el asiento de diferencial
- **THEN** el asiento queda fechado el día de la factura

#### Scenario: Fecha en periodo bloqueado

- **WHEN** la fecha de la factura cae en un periodo bloqueado
- **THEN** se aplica la regla del diario para la fecha del asiento
