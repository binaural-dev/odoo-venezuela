## 1. l10n_ve_stock — recálculo de type_steps

- [x] 1.1 `@api.depends` sobre los cinco `warehouse_id.*_type_id` en `_compute_type_steps`
- [x] 1.2 Migración `19.0.1.0.14/post-migrate.py` (todos los tipos, activos y archivados; log de cambiados)
- [x] 1.3 Tests: almacén nuevo `pick_pack_ship`, qc/store/xdock/pos en False, migración sobre NULL forzado sin cambiar `type_delivery_step`

## 2. Cierre

- [ ] 2.1 Subir versión del manifest a 19.0.1.0.14 (líder)
- [ ] 2.2 Traducciones: sin textos visibles nuevos
