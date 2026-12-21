## Why

En Contabilidad › Asientos contables, la columna opcional «Total USD» salía en 0,00 en todos los asientos que no son factura (pagos, cierres del PdV, asientos diversos), aunque sus líneas sí tenían monto en moneda alterna. Era un problema de vista: no afectaba saldos ni reportes.

Causa: la columna es el campo `foreign_total_billed` (total facturado en moneda alterna) y `_compute_foreign_total_billed` solo lo llenaba para facturas (exige líneas de factura y `tax_totals`). Cualquier otro asiento salía con 0, y como el campo es `store=True`, los asientos ya creados también quedaron con 0 guardado.

## What Changes

- `_compute_foreign_total_billed` de `account.move`: en los asientos que no son factura (`is_invoice(include_receipts=True)` falso) el valor es la suma de `foreign_debit` de sus líneas, el mismo criterio con el que Odoo calcula `amount_total` de un asiento (suma del debe). Las facturas siguen igual. El `@api.depends` suma `move_type` y `line_ids.foreign_debit` para que se recalcule al editar las líneas.
- Migración `19.0.1.0.54/post-10-entries_foreign_total.py`: un UPDATE por SQL llena los asientos `entry` que tienen 0 con la suma de `foreign_debit` de sus líneas; no recalcula en Python y es idempotente.
- Pruebas: `test_entry_foreign_total.py` (4.000 Bs a tasa 40 = 100,00 USD; al editar a 8.000 Bs pasa a 200,00; asiento sin líneas = 0).
- Versión de `l10n_ve_accountant`: 19.0.1.0.54.

## Impact

- **Specs afectadas**: `l10n_ve_accountant` (totales en moneda alterna).
- **Código**: `l10n_ve_accountant/models/account_move.py` y la migración. Sin vistas ni textos nuevos, no se crea un campo.
- **Qué ve el usuario**: «Total USD» muestra en cada asiento que no es factura el equivalente en la moneda alterna de su «Total» en Bs.
- **Lo que no cambia**: el valor en facturas, notas de crédito y facturas de proveedor. En asientos `entry` el campo valía siempre 0 y solo lo lee esa columna; `binaural_mobile` lo lee únicamente en facturas.
