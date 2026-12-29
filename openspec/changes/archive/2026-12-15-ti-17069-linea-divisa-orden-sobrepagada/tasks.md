## 1. Corrección

- [x] 1.1 Cargar el teclado con el vuelto propuesto en `l10n_ve_pos/static/src/overrides/screens/payment_screen/payment_screen.js`.
- [x] 1.2 Comparar el signo en `set_foreign_amount`, en `l10n_ve_pos/static/src/overrides/models/payment_model.js`.

## 2. Pruebas

- [x] 2.1 Prueba Hoot en `l10n_ve_pos/static/tests/unit/payment_overpaid_order_line.test.js`, que falla sin el arreglo.
- [x] 2.2 Suites Hoot de `l10n_ve_pos`, `l10n_ve_pos_igtf` y `binaural_pos_retencion_iva`: solo fallan las 18 que ya fallaban en 19.0.
- [x] 2.3 Comprobar en la caja: sumar, teclear y borrar en la segunda línea, en divisa y en Bs.
