## 1. Captura con el IGTF sumado

- [x] 1.1 `set_foreign_amount`: lo adeudado más el IGTF de la propia línea vale la base pendiente más el IGTF exactos
- [x] 1.2 `_getOverpaidTenderLocalAmount`: lo mismo en la moneda de cobro (EUR)
- [x] 1.3 Conversiones de la orden (`_convertOrderAmount` / `_convertForeignOrderAmount`) para lo adeudado y el
      excedente
- [x] 1.4 `get_foreign_total_with_igtf`: alterno del total del reembolso con `foreign_igtf_amount`
- [x] 1.5 `_igtfLineAmount` como único cálculo del IGTF por línea; reembolso tecleado sin signo como salida
- [x] 1.6 Revisión con Opus: hallazgos 1, 2, 3 y 5 aplicados; el 4 (EUR con montos de céntimos) se deja

## 2. Pruebas

- [x] 2.1 Hoot en `payment_tender_igtf.test.js` (USD, EUR, partes y total, deuda IGTF, método sin IGTF, reembolso,
      tasa de la venta original) y `refund_igtf.test.js` (alterno del total), sin ejecutar
- [x] 2.2 Prueba funcional en la caja Bs. ($ 11,12 y € 10,16 / 10,17 con IGTF sumado), reembolso y caja USD
