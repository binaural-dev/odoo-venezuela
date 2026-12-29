## MODIFIED Requirements

### Requirement: Código fiscal del impuesto y resolución del código de la línea

El campo `account.tax.fiscal_code`, que define `l10n_ve_mf_base`, DEBE (MUST) cargarse en el PdV vía `_load_pos_data_fields`. Al construir la línea fiscal, el código DEBE (MUST) tomarse del PRIMER impuesto de la línea (`line.tax_ids[0].fiscal_code`), eliminando un prefijo `t` si existe; una línea sin impuestos usa `"0"` (exento).

#### Scenario: Línea sin impuestos

- **WHEN** una línea de la orden no tiene impuestos asociados
- **THEN** su `fiscal_code` en el payload es `"0"`

#### Scenario: Línea con varios impuestos

- **WHEN** una línea tiene dos impuestos y el primero tiene `fiscal_code = 1`
- **THEN** el payload usa `"1"` e ignora el resto de impuestos
