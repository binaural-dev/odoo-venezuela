## 1. `l10n_ve_base`: recálculo en bloques genérico

- [x] 1.1 `models/base.py`: parche de `BaseModel._recompute_field`, umbral 20.000, bloque 5.000,
      kill switch `L10N_VE_BASE_CHUNKED_RECOMPUTE=0`, guarda por campo y por anidamiento.
- [x] 1.2 `tests/test_chunked_recompute.py` (7 tests): bloque grande se trocea cargando, kill
      switch, el modelo extiende `base`, uso normal no se trocea, otros campos no se calculan entre
      bloques, cola pequeña no se trocea, estado limpio tras una excepción.

## 2. `l10n_ve_base`: reejecución tras convertir la línea operativa

- [x] 2.1 `hooks.py`: `pre_init_hook` reejecuta el proceso (`os.execv`) tras convertir y commitear,
      marcando `L10N_VE_BASE_OPERATIVE_REEXEC`; si ya estaba marcada, lanza el `UserError` de
      siempre en vez de reejecutar de nuevo.
- [x] 2.2 `tests/test_operative_bridge.py`: `test_pre_init_hook_converts_saves_and_stops` fuerza el
      guard (antes dependía del estado ambiental del proceso — en un proceso limpio disparaba el
      `os.execv` real a mitad del test suite, truncando silenciosamente el resto de los tests con
      exit code 0); `test_pre_init_hook_converts_commits_and_reexecutes` (nuevo) cubre la rama real
      del re-exec con `os.execv` mockeado.

## 3. `l10n_ve_stock_account`: protección de campos pesados

- [x] 3.1 `models/stock_picking.py`: `MISSING_COLUMNS` (13 campos pesados, sin default — se
      recalculan después) y `DEPENDENCY_COLUMNS` (2 columnas de otros modelos que esos cómputos
      leen directo, con `DEFAULT` + backfill porque nada las recalcula);
      `_l10n_ve_stock_account_create_missing_columns`, `_l10n_ve_stock_account_protect_heavy_fields`
      (catch-up antes de proteger, para que el mecanismo genérico de arriba lo trocee) y
      `_l10n_ve_stock_account_release_heavy_fields_protection`.
- [x] 3.2 `migrations/19.0.2.1.14/pre-10-create_missing_columns.py` y
      `post-10-release_heavy_fields_protection.py`; `post_init_hook` existente extendido para
      liberar la protección también en instalación nueva.
- [x] 3.3 `tests/test_heavy_fields_chunking.py` (6 tests): el catch-up nunca hace `commit()`, pasa
      por el troceador genérico en bloques, la protección se empuja después del catch-up, una
      segunda llamada en el mismo proceso no hace nada, la bandera salta el catch-up pero sigue
      protegiendo, y `DEPENDENCY_COLUMNS` rellena su default al recrearse (hallazgo de la revisión
      de código, bloqueante 2: antes dejaba `NULL` en compañías/contactos existentes).

## 4. Revisión de código (PR odoo-venezuela#1843)

- [x] 4.1 Bloqueante 1 (sin OpenSpec): este change.
- [x] 4.2 Bloqueante 2 (columnas SQL sin default): `DEPENDENCY_COLUMNS` separado de
      `MISSING_COLUMNS`, con `SET DEFAULT` + `UPDATE ... WHERE ... IS NULL` solo cuando la columna
      es genuinamente nueva; 15 columnas sin necesidad real (sin default que algún cómputo pesado
      lea) salen de la precreación SQL y vuelven a quedar a cargo del ORM, como siempre.
- [x] 4.3 Validación: 262 tests de `l10n_ve_stock_account` + 57 de `l10n_ve_base`, 0 fallos, en una
      base desechable (`-i l10n_ve_stock_account --test-enable --test-tags
      /l10n_ve_stock_account,/l10n_ve_base`), confirmando además que el proceso arranca una sola
      vez (sin re-exec real de por medio tras el fix de 2.2).

## 5. Cierre

- [x] 5.1 Archivar el change y volcarlo en `openspec/specs/l10n_ve_base/spec.md` y
      `openspec/specs/l10n_ve_stock_account/spec.md`.
