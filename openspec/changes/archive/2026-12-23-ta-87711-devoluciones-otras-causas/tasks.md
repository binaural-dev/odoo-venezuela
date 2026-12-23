## 1. Implementación

- [x] 1.1 Override de `_prepare_picking_default_values` en `l10n_ve_stock_account/wizard/stock_return_picking.py`.
- [x] 1.2 `is_return` en las dependencias de `_compute_allowed_reason_ids` y `other_causes` permitido en devoluciones; las entradas no son guía en `_compute_is_dispatch_guide`.
- [x] 1.3 Vista del traslado: motivo y texto visibles en devoluciones de entrada.
- [x] 1.4 Guía impresa: «Otras causas: <texto>».
- [x] 1.5 Versión 19.0.2.1.15.

## 2. Pruebas

- [x] 2.1 `l10n_ve_stock_account/tests/test_return_transfer_reason.py`: proveedor, cliente, motivo editable, devolución de devolución, guía impresa, guía/numeración y cambio.
- [x] 2.2 `l10n_ve_donation/tests/test_stock_return_picking.py`: la devolución de una entrega normal toma «Otras causas».

## 3. Spec

- [x] 3.1 Actualizar `openspec/specs/l10n_ve_stock_account/spec.md` y `openspec/specs/l10n_ve_donation/spec.md`.
