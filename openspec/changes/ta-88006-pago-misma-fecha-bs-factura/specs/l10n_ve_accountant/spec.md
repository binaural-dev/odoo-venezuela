## ADDED Requirements

### Requirement: Fecha del asiento de diferencia de compras

El asiento de diferencia generado desde `l10n_ve_accountant` para compras DEBE (MUST) conservar la fecha de la factura (`_l10n_ve_keep_exchange_entry_date`), y solo cambiarla cuando viola un bloqueo contable.

#### Scenario: Compra con fecha de pago posterior

- **WHEN** se concilia una factura de proveedor con un pago posterior
- **THEN** el asiento de diferencia conserva la fecha de la factura
