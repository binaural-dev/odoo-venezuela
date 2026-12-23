## ADDED Requirements

### Requirement: Código fiscal del impuesto

`account.tax` DEBE (MUST) tener el campo `fiscal_code` (Integer, default 0: 0 exento, 1 IVA general, 2 IVA reducido, 3 IVA adicional), editable en el formulario del impuesto. El campo y su lugar en el formulario se definen solo en este módulo: los demás módulos de máquina fiscal NO DEBEN (MUST NOT) volver a definirlos.

#### Scenario: Máquina fiscal desde Contabilidad, sin PdV

- **GIVEN** una base con `l10n_ve_account_mf` y sin `l10n_ve_pos_mf`
- **WHEN** se abre un impuesto en Contabilidad → Configuración → Impuestos
- **THEN** el formulario muestra «Código Fiscal (MF)» y permite editarlo

#### Scenario: Varios módulos de máquina fiscal instalados

- **WHEN** `l10n_ve_pos_mf`, `l10n_ve_account_mf` y `l10n_ve_iot_mf` están instalados juntos
- **THEN** el campo sale una sola vez en el formulario del impuesto

### Requirement: Los códigos fiscales se conservan al actualizar

Al actualizar desde una versión en la que `l10n_ve_pos_mf`, `l10n_ve_account_mf` o `l10n_ve_iot_mf` definían `fiscal_code`, cada impuesto DEBE (MUST) conservar su código, aunque se actualice solo uno de esos módulos y no `l10n_ve_mf_base`.

#### Scenario: Se actualiza solo un módulo dependiente

- **GIVEN** una base con impuestos con código fiscal configurado
- **WHEN** se actualiza solo `l10n_ve_pos_mf`, `l10n_ve_account_mf` o `l10n_ve_iot_mf`
- **THEN** la columna `account_tax.fiscal_code` sigue existiendo y cada impuesto tiene el mismo código que antes
