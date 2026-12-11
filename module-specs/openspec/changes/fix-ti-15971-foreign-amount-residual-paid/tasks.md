## 1. Modelo

- [x] 1.1 `l10n_ve_accountant/models/account_move_line.py`: `_compute_foreign_amount_residual` devuelve 0 en líneas conciliadas y depende de `reconciled`.
- [x] 1.2 `l10n_ve_accountant/__manifest__.py`: versión `17.0.0.0.68`.

## 2. Datos existentes

- [x] 2.1 `l10n_ve_accountant/migrations/17.0.0.0.68/post-migration.py`: recalcular los residuales de líneas conciliadas, fuera de períodos bloqueados.

## 3. Pruebas

- [x] 3.1 `l10n_ve_accountant/tests/test_coverage_gaps.py`: factura pagada a tasa distinta queda con residual 0.
- [x] 3.2 `l10n_ve_accountant/tests/test_migration_foreign_residual_paid.py`: la migración corrige líneas conciliadas y no toca no conciliadas, parciales ni períodos bloqueados.

## 4. Deuda

- [ ] 4.1 Crear la spec completa de `l10n_ve_accountant` en una tarea aparte.
