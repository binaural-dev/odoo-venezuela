## Why

En las bases migradas desde la versión 17, abrir *Inventario > Desechar* o *Fabricación > Desechar* falla con `Invalid field stock.scrap.is_donation`. La versión 17 de `l10n_ve_donation` escribía el dominio `[('is_donation', '=', False)]` en la acción nativa `stock.action_stock_scrap` para separar los desechos de las donaciones por scrap. En 19 no hay donación por scrap ni campo `stock.scrap.is_donation`, pero el dominio sigue guardado en la acción: actualizar `stock` (`-u stock`) no lo limpia porque su XML no declara `domain`.

## What Changes

- Migración `migrations/19.0.3.0.5/post-migration.py`: vacía el dominio de `stock.action_stock_scrap` (como queda en una instalación nueva) solo si sigue siendo el que escribió la versión 17, escrito con tuplas o con listas.
- Prueba `tests/test_migration_scrap_action.py`: instalación nueva sin dominio, dominio viejo vaciado y la lista abre, variante con listas, otro dominio intacto, dominio que no se puede evaluar intacto, acción inexistente.
- Versión del manifest de `l10n_ve_donation` a `19.0.3.0.5`.

## Out of scope

- Cualquier otro dominio de la acción: se conserva tal cual, aunque lo haya puesto un usuario.
- `maintenance-19.0`: esa línea todavía tiene la donación por scrap y el campo `is_donation`, así que el dominio es válido y el error no se da.

## Impact

- **Specs afectadas**: `l10n_ve_donation` (requisito nuevo REQ-DON-036).
- **Código**: solo la migración y su prueba. Sin cambios de modelos, vistas ni textos.
- **Qué ve el usuario**: en las bases migradas desde 17, los menús Desechar vuelven a abrir la lista de desechos.
