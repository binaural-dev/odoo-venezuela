## ADDED Requirements

### Requirement: Cuenta por cobrar de respaldo en pagos del POS

`pos.payment` DEBE (MUST) resolver la cuenta por cobrar de la línea de crédito del pago en este orden: la cuenta por cobrar del partner en la compañía de la orden, la cuenta de la línea por cobrar de la factura de la orden, y la cuenta por cobrar de POS por defecto de la compañía de la orden. `pos.order` DEBE (MUST) usar esa misma cuenta para ubicar y conciliar las líneas de la factura y del pago.

#### Scenario: Partner sin cuenta por cobrar en la compañía

- **WHEN** se valida un pago del POS con factura y el partner no tiene cuenta por cobrar configurada en la compañía de la orden
- **THEN** el pago usa la cuenta de la línea por cobrar de la factura y la factura queda conciliada con su pago

#### Scenario: Partner sin cuenta y orden sin factura

- **WHEN** se valida un pago del POS sin factura y el partner no tiene cuenta por cobrar en la compañía de la orden
- **THEN** el pago usa la cuenta por cobrar de POS por defecto de la compañía de la orden

#### Scenario: Ninguna cuenta disponible

- **WHEN** se valida un pago del POS y no existe cuenta por cobrar del partner, de la factura ni por defecto de la compañía
- **THEN** el sistema lanza un `UserError` que indica el cliente y la compañía, sin abortar la transacción de base de datos con un error genérico

### Requirement: Cuenta IGTF validada por compañía de la orden

`pos.payment` DEBE (MUST) tomar la cuenta IGTF de la compañía de la orden y DEBE (MUST) lanzar un `UserError` si esa compañía no la tiene configurada.

#### Scenario: Pago con IGTF y compañía distinta de la activa

- **WHEN** se valida un pago con IGTF de una orden cuya compañía no es la compañía activa del usuario
- **THEN** el monto IGTF se acredita a la cuenta IGTF de la compañía de la orden

#### Scenario: Compañía sin cuenta IGTF

- **WHEN** se valida un pago con IGTF y la compañía de la orden no tiene cuenta IGTF configurada
- **THEN** el sistema lanza un `UserError` que indica la compañía
