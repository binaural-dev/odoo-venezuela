## Why

Con `l10n_ve_igtf` instalado, un borrador de factura en moneda alterna (USD) al que se le escribía una línea (por ejemplo desde un botón) quedaba con residual 0 y `payment_state` en «Pagado» (tickets 16782, 16784, 16785). El #1708 corrigió `l10n_ve_accountant`, pero el override de `_get_tax_totals_summary` de IGTF repetía la lectura circular y las pruebas de ese PR corren sin IGTF.

Causa: `_compute_amount` lee `tax_totals` en borrador; el override leía dentro de él `bi_igtf`, `payment_state`, `amount_total` y `amount_total_signed`, campos almacenados que se recalculan desde `_compute_amount`. La lectura reentraba el cálculo con `tax_totals` protegido y dejaba el residual en 0.

## What Changes

- `account.tax._get_tax_totals_summary` (`l10n_ve_igtf`): para un borrador calcula el total y el total con signo desde las líneas contables (`product`, `tax`, `rounding`, `non_deductible_*`), y usa `bi_igtf = 0`, `foreign_bi_igtf = 0` y `payment_state = not_paid`. Para facturas publicadas todo sigue igual.
- Prueba `test_draft_residual_igtf.py`: hereda las pruebas de `l10n_ve_accountant` con IGTF instalado.
- Versión de `l10n_ve_igtf`: 19.0.1.2.40.
- Depende del #1682 (compuerta de `bi_igtf`); se fusiona después de él.

## Impact

- **Specs afectadas**: `l10n_ve_igtf` (bloque IGTF en el resumen de impuestos).
- **Código**: `l10n_ve_igtf/models/account_tax.py`. Sin vistas, textos ni migración.
- **Lo que no cambia**: el bloque IGTF y los totales de facturas publicadas.
