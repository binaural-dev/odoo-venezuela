## 1. Implementación

- [x] 1.1 Campo `foreign_currency_inverse_rate` en `l10n_ve_pos/models/pos_order.py`, con `compute_inverse_rate` de `l10n_ve_rate` y dependiente solo de `foreign_currency_rate`.
- [x] 1.2 Columna opcional y «Agrupar por › Tasa» en `l10n_ve_pos/views/pos_order.xml`.
- [x] 1.3 Migración `l10n_ve_pos/migrations/19.0.1.36.0/pre-10-foreign_currency_inverse_rate.py` y versión 19.0.1.36.0.
- [x] 1.4 Traducciones en `l10n_ve_pos/i18n/es_VE.po`.

## 2. Pruebas

- [x] 2.1 USD invertida, otra moneda tal cual y tasa 0, `l10n_ve_pos/tests/test_pos_order_inverse_rate.py`.
- [x] 2.2 El histórico no cambia al cambiar la moneda alterna de la compañía.
- [x] 2.3 La migración llena los pedidos existentes y no corre en una instalación nueva.

## 3. Spec

- [x] 3.1 Agregar el requirement «Tasa de la caja en la lista de pedidos» a `openspec/specs/l10n_ve_pos/spec.md`.
