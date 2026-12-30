## 1. Código

- [x] 1.1 `_paymentOriginLabel`: con moneda de cobro, orden cobrado / local / alterno y `name` junto al método
- [x] 1.2 Versión 19.0.1.32.7 en `l10n_ve_pos/__manifest__.py`

## 2. Pruebas

- [x] 2.1 Hoot «_paymentOriginLabel (moneda de cobro)»: textos al orden nuevo, `name` en el vuelto y caso con las
      cifras del ticket
- [x] 2.2 Hoot con el filtro `_paymentOriginLabel` en la instancia poscon2: 16 de 16 (2026-12-15). Las demás suites no se corrieron
- [x] 2.3 Recorrido en la caja (base `poscon2_igtf`, venta 263-1-000001): el modal muestra «Efectivo EUR 200.00 € / 203,479.69 Bs.F / $ 217.17»
- [x] 2.4 `test_payments_origin_returns_the_name_before_the_amount` en `tests/test_pos_tender_currency.py`. Lo que comprueba se
      verificó con `odoo shell` sobre un pago real; la prueba la corre el CI

## 3. Spec

- [x] 3.1 Requisito «Consulta de pagos de la orden original en reembolsos» y escenario «Pago cobrado en una moneda de cobro»
