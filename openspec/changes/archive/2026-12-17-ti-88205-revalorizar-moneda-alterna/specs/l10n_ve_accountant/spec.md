# Spec delta: l10n_ve_accountant (tarea 88205)

## ADDED Requirements

### Requirement: El diferencial cambiario alterno cuadra el libro alterno con un solo método

`l10n_ve_accountant` SHALL calcular el diferencial alterno como el neto alterno consumido de las dos líneas conciliadas
(cada una con su alterno fijo), sin excluir las facturas en moneda alterna, y escribirlo en el asiento nativo si el
core crea uno o en un asiento alterno independiente si no. La diferencia SHALL ser la misma con los módulos de
diferencial por nota de débito/crédito (`l10n_ve_exchange_difference`).

#### Scenario: Pago en Bs contra factura en USD

- **WHEN** un pago normal en Bs cierra una factura en USD con otra tasa
- **THEN** el libro alterno de la cuenta por cobrar/pagar queda en 0,00 y la diferencia queda en un asiento alterno independiente (Bs 0,00) si el core no creó diferencial nativo.

#### Scenario: Cruce de anticipo con redondeo de IGTF

- **THEN** Las líneas de redondeo de IGTF (cuentas de diferencia por redondeo de cliente/proveedor) siguen siendo solo en Bs y con alterno 0,00; el cruce balancea siempre y no afecta el neto alterno.

#### Scenario: Factura en USD, pago en VEF con alterno propio distinto

- **GIVEN** una factura de 21,64 USD (20.003,01 VEF) y un pago normal de 20.003,01 VEF cuyo alterno quedó en 22,49 USD (tasa de su fecha)
- **WHEN** se concilian y el widget valora el pago a la fecha mayor
- **THEN** los VEF cuadran exactos y no se crea asiento nativo
- **AND** se crea un asiento solo alterno por la diferencia de 0,85 USD y el alterno de la cuenta por cobrar queda en 0,00
