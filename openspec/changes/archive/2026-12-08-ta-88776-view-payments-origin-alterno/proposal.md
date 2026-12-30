## Why

Tarea 88776 «Reembolso con IGTF - Fase 2»
(https://www.binauraldev.com/odoo/action-1963/5782/action-345/88776). Corrección del consultor en la tarea
(mail.message 1136479): en un reembolso, «View Payments Origin» mostraba un pago de 3,51 Bs. como «-3.51 USD».

A 924,3534 Bs./$ ese pago vale $ 0,00, igual que un vuelto de unos Bs.: el arreglo del vuelto (ticket 15090)
guarda `foreign_amount` 0. La etiqueta del popup usaba `foreign_amount || amount` y, con el alterno en 0, caía al
monto en Bs. con el símbolo de la divisa.

Reproducido en la orden 262-1-000019 (3,51 Bs. en Efectivo Bs. y $ 11,12 en Efectivo $).

El código entró en el PR binaural-dev/odoo-venezuela#1704 (commit `ed3b3bf2b`) y la spec del módulo se editó
directo (`c857cf589`), sin change. Este change documenta ese cambio de requisito; la spec de `l10n_ve_pos` queda
igual a la que ya está en la rama.

## What Changes

- `l10n_ve_pos` (`payment_screen.js`, `_paymentOriginLabel`): la etiqueta del popup usa solo el alterno del pago.
  Un pago que vale $ 0,00 sale «$ 0.00». No convierte nada.
- `l10n_ve_pos` (`pos_order.py`, `get_payments_order_refund`): devuelve el `foreign_amount` guardado. A un pago sin
  alterno (bundle anterior o pago del backend) le calcula el de la tasa de su orden con `_amount_to_foreign`, el
  mismo respaldo de `_create_payment_moves`. Una orden sin tasa da 0,00, nunca el monto en Bs. No escribe nada.
- Versión `l10n_ve_pos` 19.0.1.32.2 a 19.0.1.32.4. La 19.0.1.32.3 la usa binaural-dev/odoo-venezuela#1692
  (ticket 16394), que todavía no está en 19.0.

## Capabilities

### New Capabilities

(ninguna)

### Modified Capabilities

- `l10n_ve_pos`: «Consulta de pagos de la orden original en reembolsos». El monto alterno es el guardado o el de
  la tasa de la orden. Suma dos escenarios: pago de unos Bs. que vale 0,00 y pago sin alterno.

## Impact

- **Código:** `l10n_ve_pos/models/pos_order.py` y
  `l10n_ve_pos/static/src/overrides/screens/payment_screen/payment_screen.js`.
- **Pruebas:** `l10n_ve_pos/tests/test_pos_refund_payments_origin.py` (con su import en `tests/__init__.py`) y
  `l10n_ve_pos/static/tests/unit/payment_screen.test.js`.
- **Despliegue:** `-u l10n_ve_pos`. Sin campos nuevos y sin migración.
