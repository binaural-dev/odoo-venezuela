## Why

`account.tax.fiscal_code` le dice a la máquina fiscal con qué tasa imprimir cada línea. Estaba definido tres veces (`l10n_ve_pos_mf`, `l10n_ve_account_mf` y `l10n_ve_iot_mf`) y solo `l10n_ve_pos_mf` y `l10n_ve_iot_mf` lo ponían en el formulario del impuesto (ticket 17191). Con `l10n_ve_account_mf` y sin PdV no había dónde configurarlo: el código quedaba en 0 y la máquina imprimía todas las líneas como exentas.

## What Changes

- `l10n_ve_mf_base`: define `account.tax.fiscal_code` y lo pone en el formulario del impuesto. Pasa a depender de `account`.
- `l10n_ve_pos_mf` y `l10n_ve_account_mf`: dejan de definir el campo y su vista.
- Pre-migración en esos dos módulos: crea el xmlid `l10n_ve_mf_base.field_account_tax__fiscal_code` si no existe. Sin él, actualizar uno solo de los dos hace que `ir.model.data._process_end` borre el campo, la columna y los códigos configurados.
- Versiones: `l10n_ve_mf_base` 19.0.1.3.0, `l10n_ve_pos_mf` 19.0.3.4.0, `l10n_ve_account_mf` 19.0.1.4.1.

## Impact

- **Specs afectadas**: `l10n_ve_mf_base`, `l10n_ve_pos_mf`, `l10n_ve_account_mf`.
- **Despliegue**: `-u l10n_ve_mf_base`, que arrastra a los módulos que dependen de él.
- **Lo que no cambia**: el nombre, el tipo y los valores del campo; cómo cada módulo arma la línea fiscal; `l10n_ve_pos_mf_self_order`, que solo lee el campo. `mf_invoice_number`, `mf_serial` y `mf_reportz` (`account.move`) siguen definidos en cada módulo.
- **Fuera del cambio**: `l10n_ve_iot_mf`, el módulo anterior por IoT Box, sigue definiendo el campo y su vista. Es incompatible con `l10n_ve_account_mf` y su retiro va aparte. Hasta entonces, en una base que lo tenga junto a `l10n_ve_mf_base` el campo sale dos veces en el formulario.
