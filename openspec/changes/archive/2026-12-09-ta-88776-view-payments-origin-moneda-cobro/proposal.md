## Why

Tarea 88776 «Reembolso con IGTF - Fase 2»
(https://www.binauraldev.com/odoo/action-1963/5782/action-345/88776). Error del consultor en la caja Bs.: el reembolso
de una venta pagada con 5 € (5.086,99 Bs.) y Efectivo Bs. registró en la NC Efectivo EUR con 5,43. Ese 5,43 es el
alterno en $ del pago tecleado como euros. Se devolvieron 5,43 × 1.017,40 = 5.524,47 Bs. y los 437,48 de más salieron
como cambio en Efectivo Bs.

Ningún código copia el alterno a la línea en EUR. La precarga, el IGTF y `binaural_pos_multicurrency` sacan los
euros de los Bs. El cajero teclea lo que lee en «View Payments Origin», cuya etiqueta (`_paymentOriginLabel`) muestra
el pago en Bs. y su alterno en $, pero nunca lo cobrado en la moneda del método, aunque el RPC ya devuelve
`tender_amount` y `tender_currency_id`. La tercera moneda de cobro (`0055a9386`, tarea 86066,
binaural-dev/odoo-venezuela#1569) hizo que el método en EUR se teclee en euros, pero no adaptó el popup. Pasa igual
en 19.0.

Reproducido en `posconsultoria_igtf`: venta `Caja Bs. - 000002` (5,00 € = 5.058,66 Bs., $ 5,47, y 4.336,63 Bs.). En
su reembolso, 5,47 € tecleados devolvieron 5.534,17 Bs. y dejaron un cambio de 475,51 Bs. (NC CBF/2026/0025); 5 €
devuelven justo los 5.058,66 Bs.

## What Changes

- `l10n_ve_pos` (`payment_screen.js`, `_paymentOriginLabel`): si el pago tiene moneda de cobro y lo cobrado guardado,
  y esa moneda no es la alterna de la compañía (`pos.config.foreign_currency_id`), la etiqueta agrega lo cobrado:
  «Efectivo EUR 5,058.66 Bs.F / 5.00 € / $ 5.47». En la caja USD, «Efectivo Bs. (USD)» muestra los Bs. cobrados,
  que hoy no salen en ningún lado. Un pago con `tender_amount` en 0 (sincronizado sin tasa del día de esa moneda) queda como hoy.
- Sin cambios en el código Python (solo una prueba), en textos traducibles ni en la versión: `l10n_ve_pos` ya va en 19.0.1.32.4 en
  binaural-dev/odoo-venezuela#1704.

## Capabilities

### New Capabilities

(ninguna)

### Modified Capabilities

- `l10n_ve_pos`: «Consulta de pagos de la orden original en reembolsos». La etiqueta muestra lo cobrado en la
  moneda de cobro. Suma dos escenarios: pago cobrado en una moneda de cobro y pago sin lo cobrado guardado.

## Impact

- **Código:** `l10n_ve_pos/static/src/overrides/screens/payment_screen/payment_screen.js`.
- **Pruebas:** `l10n_ve_pos/static/tests/unit/payment_screen.test.js` (Hoot) y
  `l10n_ve_pos/tests/test_pos_tender_currency.py` (el RPC devuelve lo cobrado y su moneda).
- **Despliegue:** `-u l10n_ve_pos` (assets del PdV). Sin campos nuevos y sin migración.
