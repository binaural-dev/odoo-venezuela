## Why

Ticket helpdesk 16941. En un reembolso del PdV, «Ver Pagos del Origen» debe leer un pago con Efectivo EUR como
«Efectivo EUR 200,00 € / 203.479,69 Bs.F / $ 217,17», igual que la línea de pago del reembolso. El commit 91e786634
agregó los euros, pero en segundo lugar: «Efectivo EUR 203.479,69 Bs.F / 200,00 € / $ 217,17».

## What Changes

- `l10n_ve_pos` (`payment_screen.js`, `_paymentOriginLabel`): con moneda de cobro, el orden es
  `<método> <cobrado> / <monto local> / <alterno>`. La referencia del pago (`name`, p. ej. la de un
  pago registrado desde el backend) queda junto al método, no entre los montos. Sin moneda de cobro la etiqueta no cambia.
- `l10n_ve_pos` sube a 19.0.1.32.7: 19.0 ya tiene la 19.0.1.32.4, y la .5 y la .6 están en uso en
  binaural-dev/odoo-venezuela#1770 y #1771.
- Sin cambios en el código Python (solo una prueba) ni en textos traducibles.

## Capabilities

### Modified Capabilities

- `l10n_ve_pos`: «Consulta de pagos de la orden original en reembolsos». Lo cobrado va primero.

## Impact

- **Código:** `l10n_ve_pos/static/src/overrides/screens/payment_screen/payment_screen.js`.
- **Pruebas:** `l10n_ve_pos/static/tests/unit/payment_screen.test.js` (Hoot) y
  `l10n_ve_pos/tests/test_pos_tender_currency.py` (el RPC devuelve la referencia delante del monto).
- **Despliegue:** `-u l10n_ve_pos` (assets del PdV).
