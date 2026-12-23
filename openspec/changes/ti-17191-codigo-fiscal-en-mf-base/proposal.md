## Why

`account.tax.fiscal_code` le dice a la máquina fiscal con qué tasa imprimir cada línea. Estaba definido tres veces (`l10n_ve_pos_mf`, `l10n_ve_account_mf` y `l10n_ve_iot_mf`) y solo `l10n_ve_pos_mf` y `l10n_ve_iot_mf` lo ponían en el formulario del impuesto (ticket 17191):

- Con `l10n_ve_account_mf` y sin PdV no había dónde configurarlo: el código quedaba en 0 y la máquina imprimía todas las líneas como exentas.
- Con `l10n_ve_pos_mf` y `l10n_ve_iot_mf` juntos, el campo salía dos veces en el formulario.

## What Changes

- `l10n_ve_mf_base`: define `account.tax.fiscal_code` y lo pone en el formulario del impuesto. Pasa a depender de `account`.
- `l10n_ve_pos_mf`, `l10n_ve_account_mf` y `l10n_ve_iot_mf`: dejan de definir el campo y su vista. `l10n_ve_iot_mf` pasa a depender de `l10n_ve_mf_base`.
- Pre-migración en esos tres módulos: crea el xmlid `l10n_ve_mf_base.field_account_tax__fiscal_code` si no existe. Sin él, actualizar uno solo de los tres hace que `ir.model.data._process_end` borre el campo, la columna y los códigos configurados.
- Versiones: `l10n_ve_mf_base` 19.0.1.3.0, `l10n_ve_pos_mf` 19.0.3.4.0, `l10n_ve_account_mf` 19.0.1.4.1, `l10n_ve_iot_mf` 19.0.1.0.5.

## Impact

- **Specs afectadas**: `l10n_ve_mf_base`, `l10n_ve_pos_mf`, `l10n_ve_account_mf`.
- **Despliegue**: `-u l10n_ve_mf_base`, que arrastra a los módulos que dependen de él. En una base con `l10n_ve_iot_mf` y sin `l10n_ve_mf_base`, `-u l10n_ve_iot_mf`, que instala la base; hasta entonces Odoo no carga `l10n_ve_iot_mf`, porque le falta una dependencia.
- **Lo que no cambia**: el nombre, el tipo y los valores del campo; cómo cada módulo arma la línea fiscal; `l10n_ve_pos_mf_self_order` y `binaural_club_socios_mf` (integra-addons), que solo leen el campo. `mf_invoice_number`, `mf_serial` y `mf_reportz` (`account.move`) siguen definidos en cada módulo.
