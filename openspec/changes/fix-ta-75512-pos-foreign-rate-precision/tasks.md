## 1. Correccion en el PdV

- [x] 1.1 `init_conversion_rate` devuelve `foreign_inverse_rate` (precision completa) tambien en la base USD, no `foreign_rate` redondeado (`l10n_ve_pos/static/src/overrides/models/order_model.js`)
- [x] 1.2 Unificar en un solo `return` las ramas VEF, VES y USD, que quedaron identicas, y conservar el comentario sobre la precision (`l10n_ve_pos/static/src/overrides/models/order_model.js`)

## 2. Version y spec

- [x] 2.1 Subir la version del modulo a `17.0.0.2.2` (la base esta en `17.0.0.2.1`) (`l10n_ve_pos/__manifest__.py`)
- [x] 2.2 Escribir el proposal del change (`openspec/changes/fix-ta-75512-pos-foreign-rate-precision/proposal.md`)
- [x] 2.3 Escribir la spec del requisito (`openspec/changes/fix-ta-75512-pos-foreign-rate-precision/specs/l10n_ve_pos/spec.md`)
- [x] 2.4 Escribir este `tasks.md` (`openspec/changes/fix-ta-75512-pos-foreign-rate-precision/tasks.md`)

## 3. Pendientes

- [ ] 3.1 Ejecutar en una instancia v17 con compania USD y moneda alterna VES: pedido de PdV alto, facturar y comparar el total en Bs del ticket contra el de la factura (sin archivo; validacion manual, evidencia en el cuerpo del PR)
- [ ] 3.2 Archivar el change al mergear: mover a `openspec/specs/l10n_ve_pos/spec.md` (`openspec/changes/fix-ta-75512-pos-foreign-rate-precision/`)
