## 1. l10n_ve_donation — «Es Donación», selector de tipos y formulario por pasos

- [x] 1.1 `views/account_move_views.xml`: `invisible="move_type != 'entry' and not is_donation"` en «Es Donación»
- [x] 1.2 `models/stock_picking.py`: `_compute_picking_type_domain` con `super()` y el filtro `is_donation_picking_type = False` cuando el traslado no es donación
- [x] 1.3 `views/stock_picking_views.xml`: formulario por pasos y sin «Es consignación», «Es devolución», «Es guía de despacho» ni «Fecha de Recepción» en las donaciones
- [x] 1.4 Versión del manifest a `19.0.3.0.6`

## 2. Pruebas

- [x] 2.1 `tests/test_donation_visibility.py` (13): «Es Donación» en factura normal, factura y nota de crédito de una venta de donación y asiento manual; el selector de tipos en un traslado normal, en el menú Donaciones y en un traslado que ya es donación
- [x] 2.2 `tests/test_donation_form_steps.py` (13): cada paso del formulario, la donación ya guardada y el traslado normal sin cambios

## 3. Verificación

- [x] 3.1 `/l10n_ve_donation` completo en base nueva: 255 pruebas, 0 fallos, cobertura 97 %
- [x] 3.2 Con `l10n_ve_donation`, `binaural_stock_dispatch_note`, `l10n_ve_inventory_book` y `binaural_operative`: 396 pruebas, un solo error que ya existe en `19.0` (`test_reset_to_draft_button_keeps_the_standard_condition`, por el `invisible` que `binaural_operative` sobrescribe en el botón)
- [x] 3.3 Prueba a mano en el navegador sobre una copia del staging de donaciones
- [x] 3.4 CI del PR: pre-commit y pruebas en verde
- [x] 3.5 Probado y aprobado por José Hernández (Producto) en el staging, tarea 88735, 08/12/2026

## 4. Spec

- [x] 4.1 REQ-DON-037, REQ-DON-038 y REQ-DON-039 en `openspec/specs/l10n_ve_donation/spec.md` (este change, archivado)
