## Why

En el PdV con compania en USD y moneda alterna VES, la tasa usada para convertir a Bs salia del
campo `foreign_rate`, que es de solo presentacion y esta redondeado. El total en Bs del ticket
podia diferir del total en Bs de la factura generada, que si usa la tasa con precision completa
(`foreign_inverse_rate`).

## What Changes

- `init_conversion_rate` del pedido usa siempre `foreign_inverse_rate` (precision completa) para
  las bases VEF, VES y USD.
- Version de `l10n_ve_pos` a `17.0.0.2.2`.

## Impact

- Modulo: `l10n_ve_pos` (JS del PdV, `order_model.js`).
- Solo cambia el calculo en el cliente del PdV; la factura ya usaba `foreign_inverse_rate`.
