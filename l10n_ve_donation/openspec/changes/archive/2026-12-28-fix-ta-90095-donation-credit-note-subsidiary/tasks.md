## 1. Código

- [x] 1.1 Copiar `account_analytic_id` de la factura a la nota en `_reverse_moves`, solo si el campo existe (`l10n_ve_donation/models/account_move.py`)
- [x] 1.2 Subir la versión a 19.0.3.0.12 (`l10n_ve_donation/__manifest__.py`)

## 2. Pruebas

- [x] 2.1 Prueba con usuario de Caracas y factura de Valencia: la nota queda con la sucursal y el diario de la factura, publicada, y sus líneas con la analítica de esa sucursal (`l10n_ve_donation/tests/test_donation_credit_note_regression.py`)
- [x] 2.2 La misma prueba con la sucursal del usuario: funciona como antes
- [x] 2.3 Se omite si `binaural_subsidiary` no está instalado

## 3. Spec

- [x] 3.1 Escribir la spec de cambios y archivar el change
