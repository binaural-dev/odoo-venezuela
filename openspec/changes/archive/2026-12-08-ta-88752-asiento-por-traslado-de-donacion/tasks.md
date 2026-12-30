## 1. l10n_ve_donation — un asiento de valoración por traslado de donación

- [x] 1.1 `models/stock_move.py`: `_create_account_move` llama a `super()` una vez por traslado (`grouped("picking_id")`), con la marca `is_donation` y el motivo como referencia
- [x] 1.2 Versión del manifest a `19.0.3.0.7` (la 19.0.3.0.6 ya la usa el PR 1725)

## 2. Pruebas

- [x] 2.1 `tests/test_donation_batch_entries.py` (10): dos entregas al mismo beneficiario con sus montos en las dos monedas, sin beneficiario, entrega sola, entrega con recepción, recepciones y entrega sin motivo, mismos montos que validados por separado, reversión como Gestor y rechazo a quien no lo es

## 3. Verificación

- [x] 3.1 `/l10n_ve_donation` completo sobre la rama: 239 pruebas, 0 fallos, cobertura 97 %
- [x] 3.2 En pantalla, sobre copias del staging de donaciones: dos entregas al mismo beneficiario, sin beneficiario, en la misma sucursal y en dos sucursales (con `binaural_subsidiary_stock` de `maintenance-19.0`), y revertir un asiento del lote
- [x] 3.3 Recibo y Certificado de Donación: texto idéntico antes y después en lote de dos entregas, lote mixto y entrega sola
- [x] 3.4 Revisión previa con el revisor contable de la vertical: sin cambios en montos, cuentas ni moneda alterna
- [x] 3.5 Aprobada por José Hernández (Producto) en la tarea 88752, 08/12/2026
- [ ] 3.6 Confirmación de Contabilidad (Andreína Tortolero) sobre la decisión 2.2, en el chatter de la tarea 88752

## 4. Spec

- [x] 4.1 REQ-DON-040 en `openspec/specs/l10n_ve_donation/spec.md` (este change, archivado), a continuación de REQ-DON-039
