## Why

En produccion hubo lineas contables publicadas donde `foreign_debit` y `foreign_credit` se
recalculaban bien pero `foreign_balance` quedaba desactualizado (por ejemplo 0.0). La causa era
una dependencia circular entre `_compute_foreign_debit_credit` y `_compute_foreign_balance`
(ticket 14979, relacionado con 14115).

## What Changes

- `foreign_balance` deja de ser dependencia del compute de `foreign_debit`/`foreign_credit`.
- Las lineas de impuesto y de termino de pago de un asiento ya publicado escriben
  `foreign_balance` junto con `foreign_debit`/`foreign_credit`.
- Test de regresion que verifica `foreign_balance == foreign_debit - foreign_credit`.

## Impact

- Modulo: `l10n_ve_accountant` (`account.move`, `account.move.line`).
- Sin cambios de esquema ni de vistas. No repara datos historicos ya desactualizados.
