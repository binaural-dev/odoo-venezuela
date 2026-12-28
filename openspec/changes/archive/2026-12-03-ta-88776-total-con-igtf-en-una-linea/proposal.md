## Why

Tarea 88776 «Reembolso con IGTF - Fase 2»
(https://www.binauraldev.com/odoo/action-1963/5782/action-345/88776). Corrección del consultor en la tarea:
al teclear a mano el monto en divisas con el IGTF sumado, aunque sea el que muestra la pantalla ("TOTAL a Pagar
con IGTF"), el botón "Validar" no se habilita.

Ejemplo en la caja Bs. (924,3534 Bs./$): venta de 9.983,01 Bs. ($ 10,80), IGTF 299,49 Bs. ($ 0,32), total con
IGTF $ 11,12. Al teclear $ 11,12 en Efectivo $, `set_foreign_amount` fija la base al Bs. exacto pero convierte el
excedente ($ 0,32) con la tasa: 295,79 Bs. La línea vale 10.278,80 Bs. y quedan 3,70 Bs. pendientes, con la
alterna en $ 0,00. Pasa cada vez que el IGTF en divisa se redondea hacia abajo, y también en EUR
(`setTenderAmount`). Ya pasaba en las ventas antes de la 88776.

Además, en un reembolso, lo adeudado en la alterna se calculaba con la tasa viva y no con la de la venta original
(la que muestra la pantalla): otro día, con la tasa más alta, la línea devolvía de más.

## What Changes

- `l10n_ve_pos_igtf` (`payment_model.js`, `set_foreign_amount`): si lo tecleado es lo adeudado más el IGTF que
  genera la propia línea (venta con método `apply_igtf` que cubre la base pendiente), la línea vale en la caja la
  base pendiente más el IGTF del PdV, exactos. Se acepta la suma de las partes ya convertidas (como el panel) y la
  conversión del total, que pueden diferir en un céntimo. Si es más, el excedente sobre lo adeudado, convertido,
  como hasta ahora.
- `l10n_ve_pos_igtf` (`payment_model.js`, `_getOverpaidTenderLocalAmount`): lo mismo para la moneda de cobro (EUR).
- `l10n_ve_pos_igtf` (`order_model.js`, `_igtfLineAmount`): único cálculo del IGTF de una línea, usado por
  `_igtfBaseState` y por el ajuste de lo tecleado, para que este espere exactamente el IGTF que generará la línea.
- `l10n_ve_pos_igtf` (`payment_model.js`): en un reembolso, un monto tecleado sin "-" se toma como salida (el
  primer dígito borra la precarga negativa), igual que en `l10n_ve_pos`.
- `l10n_ve_pos_igtf` (`payment_model.js`): lo adeudado en la alterna y el excedente se convierten con
  `_convertOrderAmount` / `_convertForeignOrderAmount` de `l10n_ve_pos` (en un reembolso, la tasa de la venta
  original; en una venta, la tasa viva de siempre).
- `l10n_ve_pos_igtf` (`order_model.js`, `get_foreign_total_with_igtf`): en un reembolso con IGTF fijo, el alterno del
  total de referencia usa el IGTF ya convertido a la tasa de la venta original (`foreign_igtf_amount`); si no, la
  conversión de la orden (`_convertOrderAmount`), la misma con la que se compara lo tecleado.

## Impact

- Solo frontend del PdV (`l10n_ve_pos_igtf`); sin cambios de modelo ni de versión (el PR de la 88776 sigue sin
  publicarse, en 19.0.1.5.3).
- Pruebas Hoot en `payment_tender_igtf.test.js` y `refund_igtf.test.js`, escritas y no ejecutadas por indicación
  del usuario.
