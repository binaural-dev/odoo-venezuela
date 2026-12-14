## ADDED Requirements

### Requirement: Fecha del asiento de diferencia de compras

El asiento de diferencia generado desde `l10n_ve_accountant` para compras DEBE (MUST) llevar la fecha que calcula el asiento nativo. `_l10n_ve_keep_exchange_entry_date` ya no existe (retirado en `l10n_ve_exchange_difference`).

#### Scenario: Compra con fecha de pago posterior

- **WHEN** se concilia una factura de proveedor con un pago posterior
- **THEN** el asiento de diferencia lleva la misma fecha que el nativo
