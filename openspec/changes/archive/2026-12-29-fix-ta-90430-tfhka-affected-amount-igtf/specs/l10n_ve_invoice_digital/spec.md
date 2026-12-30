## ADDED Requirements

### Requirement: Monto de la factura afectada en notas de crédito y débito

Al digitalizar una nota de crédito o de débito, `montoFacturaAfectada` DEBE (MUST) ser el total de la factura afectada, expresado en la moneda del documento. Solo si la factura afectada tiene IGTF cobrado (`tax_totals["igtf"]["apply_igtf"]`) DEBE (MUST) enviarse su total con IGTF (`amount_total_igtf`, o `foreign_amount_total_igtf` cuando el documento va en la moneda de la compañía), que es lo que pagó el cliente. NO DEBE (MUST NOT) sumarse el IGTF sugerido que `l10n_ve_igtf` publica para una factura sin pagos en divisa.

#### Scenario: Factura afectada sin IGTF

- **WHEN** se digitaliza una NC o una ND de una factura de 11.043,20 sin IGTF cobrado
- **THEN** `montoFacturaAfectada` es `11043.2`, no `11374.5` (el total con un 3 % de IGTF sugerido)

#### Scenario: Factura afectada con IGTF cobrado

- **WHEN** la factura afectada se pagó en divisa y tiene IGTF cobrado
- **THEN** `montoFacturaAfectada` es su total con IGTF

#### Scenario: Documento en otra moneda que la compañía

- **WHEN** la NC o la ND va en una moneda distinta de la de la compañía
- **THEN** se aplica la misma regla con `amount_total` / `amount_total_igtf`, convertidos a la moneda del documento si la factura afectada está en otra
