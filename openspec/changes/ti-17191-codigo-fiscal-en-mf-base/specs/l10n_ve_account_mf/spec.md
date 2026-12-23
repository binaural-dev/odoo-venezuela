## MODIFIED Requirements

### Requirement: Coexistencia con l10n_ve_pos_mf

Los campos compartidos DEBEN (MUST) definirse con los mismos nombres y semántica que en `l10n_ve_pos_mf` — `mf_invoice_number`, `mf_serial` y `mf_reportz` en `account.move` — para que Odoo fusione las definiciones cuando ambos módulos están instalados, y `l10n_ve_pos_mf` encadena su override de `report_z` sobre esta implementación vía `super`. `account.tax.fiscal_code` no se define aquí: lo aporta `l10n_ve_mf_base`.

#### Scenario: Ambos módulos instalados

- **WHEN** `l10n_ve_account_mf` y `l10n_ve_pos_mf` están instalados juntos
- **THEN** una impresión desde cualquiera de los dos escribe en los mismos campos de `account.move`, y `report_z` actualiza tanto facturas como pedidos POS pendientes
