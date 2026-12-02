## ADDED Requirements

### Requirement: Retenciones ya liquidadas por pagos de otro flujo

`account.retention` DEBE (MUST) ofrecer el hook `_skip_retention_payments()`, que por defecto devuelve `False`. Cuando otro módulo lo devuelve `True` para una retención (por ejemplo, el Punto de Venta, donde la retención es un método de pago del pedido y su asiento ya pagó la factura), `action_post` DEBE (MUST) seguir aplicando las demás validaciones (número, alícuota, duplicados, fechas) y escribir el número del comprobante en las facturas, pero NO DEBE (MUST NOT) comparar la retención con el saldo de la factura, crear pagos de retención ni conciliarlos. Las retenciones que no usan el hook DEBEN (MUST) mantener el flujo actual, también cuando se publican en el mismo lote que una que sí lo usa.

#### Scenario: Retención liquidada en otro flujo

- **WHEN** una retención de cliente cuya factura ya está pagada devuelve `True` en `_skip_retention_payments()` y se publica
- **THEN** queda emitida, sin pagos de retención, y la factura recibe el número del comprobante

#### Scenario: Sin el hook

- **WHEN** la misma retención se publica sin el hook
- **THEN** se rechaza porque supera el saldo de la factura, como hasta ahora

#### Scenario: Lote mixto

- **WHEN** se publican juntas una retención que usa el hook y otra que no
- **THEN** la primera queda sin pagos y la segunda crea y concilia su pago como siempre
