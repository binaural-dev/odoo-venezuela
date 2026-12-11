## Why

Una factura pagada por completo en la moneda de la compañía, pero conciliada a una tasa de la moneda alterna distinta a la de la factura (pago en otra fecha, anticipo), seguía mostrando un saldo residual en `foreign_amount_residual` por mezclar la tasa de la factura con la del pago, aunque la obligación ya estaba saldada.

## What Changes

- `account.move.line._compute_foreign_amount_residual` devuelve 0 en `foreign_amount_residual` y `foreign_amount_residual_currency` cuando la línea está conciliada (`reconciled`), y depende de `reconciled` para recalcularse al conciliar o desconciliar.
- Migración `17.0.0.0.68`: recalcula con el propio compute del modelo los residuales ya almacenados de las líneas conciliadas, respetando `tax_lock_date` y `fiscalyear_lock_date` de cada compañía.
- Pruebas del compute y de la migración.

## Impact

- Módulo: `l10n_ve_accountant` (`account.move.line`, `account.move.foreign_amount_residual`, wizard de registro de pago que lo lee).
- Datos: campos almacenados `foreign_amount_residual` y `foreign_amount_residual_currency` de líneas ya conciliadas; las líneas no conciliadas y los períodos bloqueados no se modifican.
- La spec completa de `l10n_ve_accountant` queda como deuda en una tarea aparte.
