## Why

En produccion hubo lineas contables publicadas donde `foreign_debit` y `foreign_credit` se
recalculaban bien pero `foreign_balance` quedaba desactualizado (por ejemplo 0.0). La causa era
una dependencia circular entre `_compute_foreign_debit_credit` y `_compute_foreign_balance`
(ticket 14979, relacionado con 14115).

## What Changes

- `foreign_balance` deja de ser dependencia del compute de `foreign_debit`/`foreign_credit`
  (`account_move_line.py`).
- En `_get_foreign_value`, las lineas de impuesto y de termino de pago sin ajuste ya no leen
  `self.foreign_balance`: devuelven `None` y el compute deja `foreign_debit`/`foreign_credit`
  sin tocar (`account_move_line.py`).
- Las lineas de impuesto (`_compute_foreign_tax_balance` y `_compute_foreign_tax_balance_from_lines`
  en `account_move.py`) escriben `foreign_balance` junto con `foreign_debit`/`foreign_credit`.
  `_distribute_foreign_pt_residual` ya escribia `foreign_balance` en las lineas de termino de
  pago, por lo que no cambia.
- Tests: uno estructural (el compute no depende de `foreign_balance`; es el que falla con el
  codigo anterior, comprobado en una instancia v17) y uno del invariante
  `foreign_balance == foreign_debit - foreign_credit` (no detecta el bug por si solo). Se probo
  un test de comportamiento que corrompia `foreign_balance` por SQL y forzaba el recalculo, pero
  pasaba tambien con el codigo anterior, asi que se descarto.

## Impact

- Modulo: `l10n_ve_accountant` (`account.move`, `account.move.line`).
- Sin cambios de esquema ni de vistas. No repara datos historicos ya desactualizados.
