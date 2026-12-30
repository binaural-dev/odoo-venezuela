## 1. Backend (`l10n_ve_pos_igtf/models`)

- [x] 1.1 `pos.order.company_igtf_amount` y `pos.payment.company_igtf_amount` (Float, 0 por defecto, sin migración)
- [x] 1.2 `get_refund_igtf`: `company_igtf_amount` y `refunded_company_igtf_amount` (Bs.)
- [x] 1.3 `_create_payment_moves`: la línea del IGTF usa `company_igtf_amount` si no es 0 y la caja no está en la
      moneda de la compañía
- [x] 1.4 Versión 19.0.1.6.0

## 2. Frontend (`static/src/app/overrides/models`)

- [x] 2.1 `_igtfLineAmounts` (lo usan `_igtfBaseState` y `_igtfLineAmount`): consulta `_getCompanyIgtfForPayment` si
      existe; cada línea lleva `companyIgtf`; `dueWithOwnIgtf` pasa la propia línea como `excludeLine`
- [x] 2.1.1 `_igtfFullInvoiceAmount`: «TOTAL a Pagar con IGTF» con el mismo cálculo, sin línea
- [x] 2.2 `update_igtf()`: `set_company_igtf_amount` por línea y `company_igtf_amount` de la orden (se reinician a 0)
- [x] 2.3 `PosPayment`: prop, `set_company_igtf_amount`, init/export JSON. `PosOrder`: init/export JSON y
      `serializeForORM` (orden y pagos)
- [x] 2.4 `_getRefundIgtfTarget` (`company_igtf`) y `_applyRefundIgtf` (reparto entre líneas)

## 3. Pruebas (ejecutadas el 2026-12-15 sobre 19.0 con la 88776 incluida)

- [x] 3.1 `tests/test_pos_igtf_refund.py`: asiento con `company_igtf_amount`, con 0, y `get_refund_igtf` en Bs.
- [x] 3.2 `static/tests/unit/company_igtf_hook.test.js` y reembolso en `refund_igtf.test.js`

## 4. Ejecución

- [x] 4.1 Pruebas con binaural-dev/integra-addons#3433 (recorrido en Bs.), 2026-12-15: Hoot `@l10n_ve_pos_igtf` 49/49,
      `@l10n_ve_pos` 199/199 y `@binaural_pos_multicurrency` 65/65; Python de `binaural_pos_multicurrency` 115 sin
      fallos. Python de `l10n_ve_pos_igtf` (sin integra-addons): 24 sin fallos
- [x] 4.2 Prueba funcional en una base local (2026-12-03): caja USD con pago en $ y «Efectivo Bs.» para el IGTF, dos
      pagos en $, pago mixto y reembolso total; caja Bs. sin cambios
