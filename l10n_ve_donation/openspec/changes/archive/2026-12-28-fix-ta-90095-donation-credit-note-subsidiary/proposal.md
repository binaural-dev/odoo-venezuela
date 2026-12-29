## Why

Al confirmar una factura de donación, el módulo crea sola una nota de crédito que la reversa, con el diario de la factura. A esa nota no se le pasaba la sucursal de la factura. Como no venía, `binaural_subsidiary` le ponía la sucursal predeterminada del usuario, y si la factura era de otra sucursal el diario y la nota no coincidían: la confirmación se rechazaba con «La sucursal debe ser igual para el diario y el registro» y la factura quedaba en borrador. (Tarea 90095, reportada por Producto en las pruebas del ambiente de Donaciones con sucursales Caracas y Valencia.)

## What Changes

- `l10n_ve_donation`: la nota de crédito automática de una factura de donación copia la sucursal de la factura (`account_analytic_id`) cuando ese campo existe. Usa la misma condición que ya se usa para la tarifa (`pricelist_id`), porque `binaural_subsidiary` no es dependencia de `l10n_ve_donation`.
- No se toca el control de `binaural_subsidiary`: está bien.
- Prueba automática del caso con sucursal distinta a la del usuario; se omite si sucursales no está instalado.
- Versión de `l10n_ve_donation`: 19.0.3.0.12. Sin textos nuevos ni migración.

## Impact

- **Specs afectadas**: `l10n_ve_donation` (requisito nuevo REQ-DON-054).
- **Código**: `l10n_ve_donation/models/account_move.py` (`_reverse_moves`), `l10n_ve_donation/tests/test_donation_credit_note_regression.py`.
- **Sin `binaural_subsidiary`**: el comportamiento es el de siempre, sin error por el campo que no existe.
- **Misma sucursal del usuario y de la factura**: funciona como hoy.

## References

- Tarea: https://binaural.odoo.com/odoo/action-1963/5796/action-345/90095
- PR: https://github.com/binaural-dev/odoo-venezuela/pull/1809
