## 1. Código

- [x] 1.1 `_paymentOriginLabel` en `payment_screen.js`: lo cobrado en la moneda de cobro (`tender_amount` con
      `formatCurrencyById`) cuando el pago lo tiene y la moneda no es la alterna de la compañía

## 2. Pruebas

- [x] 2.1 Hoot «_paymentOriginLabel (moneda de cobro)» en `static/tests/unit/payment_screen.test.js`: pago EUR, vuelto
      EUR, Bs. en la caja USD, moneda igual a la alterna y pago con lo cobrado en 0 (escritas, no ejecutadas)
- [x] 2.2 Python `test_payments_origin_returns_the_collected_euros` en `tests/test_pos_tender_currency.py` (escrita,
      no ejecutada)
- [x] 2.3 Reproducción en `posconsultoria_igtf`: venta `Caja Bs. - 000002` (5,00 € + 4.336,63 Bs.) y reembolso con
      5,47 € tecleados (NC CBF/2026/0025, cambio de 475,51 Bs.). Con el arreglo (assets regenerados, hash
      0071f9e): venta 264-1-000004 (NC CBF/2026/0030), el popup muestra «Efectivo EUR 5,058.66 Bs.F / 5.00 € /
      $ 5.47» y, eligiendo los dos pagos, el reembolso 264-1-000005 devuelve -5,00 € (-5.058,66 Bs.) y -4.336,63 Bs.
      con el IGTF de 151,76, sin cambio (NC CBF/2026/0031)

## 3. Spec

- [x] 3.1 Requisito «Consulta de pagos de la orden original en reembolsos» con la moneda de cobro y dos escenarios
