## ADDED Requirements

### Requirement: Opción de cierre directo de un pago en divisas

El payload de factura, nota de crédito y nota de débito DEBE (MUST) traer `close_with_direct_payment` activo solo si hay un pago con código de divisa y ese pago puede cobrar todo lo que falte: en una compañía en Bs., siempre (el saldo ya va aparte y un diario sin IGTF impide imprimir); en una compañía en otra moneda, si el documento está pagado completo y todos sus diarios en divisas cobran IGTF. Una nota de crédito que toma los pagos de un pedido del PdV NO DEBE (MUST NOT) activarlo.

#### Scenario: Factura pagada en divisas

- **WHEN** una factura se paga completa con un diario IGTF en divisas
- **THEN** la opción va activa

#### Scenario: Factura pagada en Bs.

- **WHEN** ningún pago tiene código de divisa
- **THEN** la opción va inactiva

#### Scenario: Compañía en USD con saldo

- **WHEN** la compañía es en USD y la factura está pagada en parte
- **THEN** la opción va inactiva: la máquina cobraría IGTF sobre el saldo
