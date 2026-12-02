## 1. Correccion del compute (ya publicado en el PR)

- [x] 1.1 Quitar `foreign_balance` del `@api.depends` de `_compute_foreign_debit_credit` (`l10n_ve_accountant/models/account_move_line.py`)
- [x] 1.2 Dejar de leer `self.foreign_balance` en la rama de impuesto/termino de pago de `_get_foreign_value` (devuelve `None`) (`l10n_ve_accountant/models/account_move_line.py`)
- [x] 1.3 Escribir `foreign_balance` junto con `foreign_debit`/`foreign_credit` en las lineas de impuesto y de termino de pago de un asiento publicado (`l10n_ve_accountant/models/account_move.py`)

## 2. Tests

- [x] 2.1 Test de regresion: `_compute_foreign_debit_credit` no depende de `foreign_balance` (`l10n_ve_accountant/tests/test_coverage_gaps.py`)
- [x] 2.2 Test del invariante (no de regresion): `foreign_balance == foreign_debit - foreign_credit` tras recalculos consecutivos y publicacion; factura en VEF (unica moneda permitida por `_check_currency_id`) con moneda alterna USD (`l10n_ve_accountant/tests/test_coverage_gaps.py`)
- [x] 2.3 Descartado un test de comportamiento (corromper `foreign_balance` por SQL y forzar el recalculo): pasa tambien con el codigo anterior (comprobado en v17); la regresion la cubre el estructural 2.1 (`l10n_ve_accountant/tests/test_coverage_gaps.py`)
- [x] 2.4 Etiquetar `test_coverage_gaps` con el tag `l10n_ve_accountant` (`l10n_ve_accountant/tests/test_coverage_gaps.py`)

## 3. Version y spec

- [x] 3.1 Subir la version del modulo a `17.0.0.0.66` (`l10n_ve_accountant/__manifest__.py`)
- [x] 3.2 Escribir el proposal del change (`openspec/changes/fix-ti-14979-foreign-balance-circular/proposal.md`)
- [x] 3.3 Escribir la spec del requisito corregido (`openspec/changes/fix-ti-14979-foreign-balance-circular/specs/l10n_ve_accountant/spec.md`)
- [x] 3.4 Escribir este `tasks.md` (`openspec/changes/fix-ti-14979-foreign-balance-circular/tasks.md`)

## 4. Pendientes

- [x] 4.1 Ejecutar los tests en una instancia v17: `-u l10n_ve_accountant --test-tags l10n_ve_accountant` (corrida previa a esta ronda: 199 tests OK, 0 fallos)
- [x] 4.2 Corrida en v17 antes de descartar el test 2.3: 200 tests OK; con la produccion de la base (sin el fix) el test estructural 2.1 falla, como debe
- [x] 4.2b Suite completa tras descartar el test 2.3: 199 tests OK, 0 fallos, 0 errores (`-u l10n_ve_accountant --test-tags l10n_ve_accountant`)
- [ ] 4.3 Archivar el change al mergear: mover a `openspec/specs/l10n_ve_accountant/spec.md` (`openspec/changes/fix-ti-14979-foreign-balance-circular/`)
