## 1. Corrección

- [x] 1.1 Agregar `setBufferAmount` en `l10n_ve_pos/static/src/overrides/utils/number_buffer.js`.
- [x] 1.2 Usarla en las cuatro cargas con monto formateado de `l10n_ve_pos/static/src/overrides/screens/payment_screen/payment_screen.js`.
- [x] 1.3 Versión: la 19.0.1.32.8 que ya sube este PR en `l10n_ve_pos/__manifest__.py`.

## 2. Pruebas

- [x] 2.1 Prueba Hoot en `l10n_ve_pos/static/tests/unit/payment_quick_amount_buttons.test.js`, que falla sin el arreglo.
- [x] 2.2 Suite Hoot de `l10n_ve_pos` completa: solo fallan las 18 que ya fallaban en 19.0.
- [x] 2.3 Comprobar en la caja: +50 sobre 11.249,43 Bs y sobre un pago en divisa de más de mil.
