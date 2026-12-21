## ADDED Requirements

### Requirement: El reembolso conserva la posición fiscal de la venta

Una orden de reembolso creada desde la pantalla de órdenes del PdV DEBE (MUST) quedar con la posición fiscal de la orden que reembolsa, o sin posición fiscal si esa orden no tenía, y su nota de crédito con la misma. NO DEBE (MUST NOT) tomar la posición fiscal por defecto de la caja ni la del cliente, ni al crearla ni si se vuelve a asignar el cliente antes de validarla. Elegir el cliente en una venta DEBE (MUST) seguir calculando su posición fiscal.

#### Scenario: Venta Fiscal en una caja con Operativo por defecto

- **WHEN** el cajero reembolsa una venta con posición Fiscal en una caja cuya posición por defecto es Operativo, y la orden destino está vacía y sin cliente
- **THEN** el reembolso y su nota de crédito quedan con posición Fiscal, sin que el cajero la cambie

#### Scenario: Venta Operativa

- **WHEN** el cajero reembolsa una venta con posición Operativo
- **THEN** el reembolso y su nota de crédito quedan con posición Operativo, aunque la caja tenga otra por defecto

#### Scenario: Cliente con posición fiscal propia

- **WHEN** el cliente de la venta tiene una posición fiscal distinta a la de la venta
- **THEN** el reembolso queda con la de la venta

#### Scenario: Venta sin posición fiscal

- **WHEN** el cajero reembolsa una venta sin posición fiscal en una caja que tiene una por defecto
- **THEN** el reembolso queda sin posición fiscal

#### Scenario: Cliente reasignado durante el pago del reembolso

- **WHEN** otro módulo vuelve a asignar el cliente de un reembolso abierto, como hace el «Cambio» de Sitef al guardar el teléfono
- **THEN** el reembolso conserva la posición fiscal de la venta y su total no cambia
