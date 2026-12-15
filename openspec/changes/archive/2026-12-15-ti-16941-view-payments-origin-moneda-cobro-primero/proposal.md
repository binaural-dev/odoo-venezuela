## Why

Ticket helpdesk 16941. En un reembolso del PdV, «Ver Pagos del Origen» debe leer un pago con Efectivo EUR como
«Efectivo EUR 200,00 € / 203.479,69 Bs.F / $ 217,17», igual que la línea de pago del reembolso. El commit 91e786634
agregó los euros, pero en segundo lugar: «Efectivo EUR 203.479,69 Bs.F / 200,00 € / $ 217,17».

## What Changes

- `l10n_ve_pos` (`payment_screen.js`, `_paymentOriginLabel`): con moneda de cobro, el orden es
  `<método> <cobrado> / <monto local> / <alterno>`. El nombre del pago (`name`, p. ej. «return») queda junto al método,
  no entre los montos. Sin moneda de cobro la etiqueta no cambia.
- Sin cambios de Python, textos traducibles ni versión.

## Capabilities

### Modified Capabilities

- `l10n_ve_pos`: «Consulta de pagos de la orden original en reembolsos». Lo cobrado va primero.

## Impact

- **Código:** `l10n_ve_pos/static/src/overrides/screens/payment_screen/payment_screen.js`.
- **Pruebas:** `l10n_ve_pos/static/tests/unit/payment_screen.test.js` (Hoot).
- **Despliegue:** `-u l10n_ve_pos` (assets del PdV).
