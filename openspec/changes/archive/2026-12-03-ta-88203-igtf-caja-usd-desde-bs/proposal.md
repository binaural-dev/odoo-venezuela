## Why

Tarea 88203 «POS caja USD: «Validar» no se habilita al saldar el IGTF con Efectivo Bs. tras un pago en divisa, el
restante foráneo queda sin cubrir (intermitente)» (https://www.binauraldev.com/odoo/action-345/88203).

En una caja PdV con moneda USD y compañía en Bs., `l10n_ve_pos_igtf` calcula el IGTF en la moneda de la caja y
`binaural_pos_multicurrency` lo convierte. La máquina fiscal (TFHKA) recibe los pagos en Bs. y calcula ELLA el
IGTF de cada pago en divisa: round(round(pago en Bs., 2) × 3 %, 2).

Ejemplo: orden $ 237,63 (tasa 924,3534), factura de 219.654,10 Bs. PdV: 3 % de $ 237,63 = $ 7,13 × 924,3534 =
6.590,64 Bs. Máquina fiscal: 219.654,10 × 3 % = 6.589,62 Bs. Diferencia de 1,02 Bs.: los pagos no suman
subtotal + IVA + IGTF, la MF responde NAK y el asiento no cuadra con lo fiscal.

## What Changes

Solo en cajas cuya moneda NO es la de la compañía (la caja en Bs. no cambia):

- `l10n_ve_pos_igtf` (`order_model.js`, `_igtfLineAmounts`, el cálculo por línea de `_igtfBaseState` y del total
  con IGTF tecleado): por cada línea que genera IGTF consulta, solo si existe,
  `this._getCompanyIgtfForPayment(payment, excludeLine, base)` (lo define `binaural_pos_multicurrency`, que no depende de
  este módulo). Si devuelve `{local, company}`, el IGTF de la línea es `local` y su monto en Bs. es `company`.
  Sin él, el cálculo de siempre.
- Campos nuevos `company_igtf_amount` en `pos.order` y `pos.payment` (Float, firmado, en la moneda de la
  compañía, 0 = «no calculado en Bs.»). El PdV los llena en `update_igtf()` y los envía en `serializeForORM`
  (orden y cada pago); también en init/export JSON y en `PosPayment` (`set_company_igtf_amount`).
- `get_refund_igtf` devuelve `company_igtf_amount` y `refunded_company_igtf_amount` (Bs.). `_getRefundIgtfTarget`
  expone `company_igtf` (null si la venta tiene IGTF sin su monto en Bs.) y `_applyRefundIgtf` lo reparte entre las
  líneas de pago y fija `company_igtf_amount` de la orden.
- `pos.payment._create_payment_moves`: si `company_igtf_amount` no es 0 y la caja no está en la moneda de la
  compañía, la línea del IGTF usa ese monto en Bs. y la CxC el resto. Con 0, la conversión de siempre.
- Pruebas nuevas (Python y Hoot), escritas y no ejecutadas por indicación del usuario.

## Capabilities

### New Capabilities

(ninguna)

### Modified Capabilities

- `l10n_ve_pos_igtf`: requirement nuevo «IGTF de la caja en otra moneda calculado desde los Bs.». Se modifican
  «Asiento de pago con IGTF convertido a la moneda de la compañía» y «Reembolso devuelve el IGTF cobrado en la
  orden original».

## Non-goals y limitaciones

- **Un pago en divisa que también paga su propio IGTF** (p. ej. $ 244,76 todo en $): la MF podría calcular el IGTF
  sobre todo el `2XX`. Igual que hoy en la caja Bs.; solo se documenta.
- **Datos históricos.** Sin migración ni script: los campos nuevos valen 0 y esas órdenes convierten como antes.
- **Caja en Bs.** Sin cambios de comportamiento.

## Impact

- **Código:** `l10n_ve_pos_igtf/models/pos_order.py`, `models/pos_payment.py`,
  `static/src/app/overrides/models/order_model.js` y `payment_model.js`.
- **Pruebas:** `tests/test_pos_igtf_refund.py` y `static/tests/unit/{company_igtf_hook,refund_igtf}.test.js`.
- **Versión:** `l10n_ve_pos_igtf` 19.0.1.5.3 a 19.0.1.6.0. Campos nuevos Float sin migración (0 por defecto).
- **Despliegue:** `-u l10n_ve_pos_igtf`, junto con `binaural_pos_multicurrency` 19.0.1.17.0 (integra-addons), que
  define el recorrido en Bs. y `_getCompanyIgtfForPayment`. Solo el gancho no cambia nada sin ese módulo.
