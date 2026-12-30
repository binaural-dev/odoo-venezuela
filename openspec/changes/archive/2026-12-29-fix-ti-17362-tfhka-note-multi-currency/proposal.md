## Why

Una factura con tarifa en bolívares y «Mostrar cuadro de pago» pasa a dos monedas al cobrarla en divisa. Su nota de crédito o de débito hereda esa configuración, pero no el cobro que la justifica, y Odoo no deja crearla: «'Multi-Currency Invoice' cannot be enabled when the selected pricelist is in the company base currency».

## What Changes

- La nota de una factura en dos monedas admite la multimoneda y la moneda de línea de su factura, aunque su tarifa esté en la moneda base y no tenga cobros.
- Al abrir la nota ya no se apaga la multimoneda heredada.
- Abrir una factura publicada ya no le apaga la multimoneda: con «Revertir y crear factura» la perdían la factura y su nota.
- Si no tiene nota, quitarle el cobro en divisa sí la devuelve a una sola moneda.
- Una factura digitalizada no cambia de moneda por un cobro posterior.
- Marcar «Mostrar cuadro de pago» después de cobrar en divisa dejaba la moneda de línea en bolívares y la factura no se podía digitalizar; ahora toma la del cobro.
- Una nota de una factura en una sola moneda sigue igual.

## Impact

- **Specs afectadas**: `l10n_ve_invoice_digital`.
- **Código**: `multi_currency_available`, `allowed_line_currency_ids`, `multi_currency_invoice_lock`, `_apply_payment_driven_multi_currency` y el onchange de `multi_currency_invoice` en `models/account_move.py`.
- **Usuarios**: esas notas se pueden crear y se informan a The Factory HKA en bolívares y en divisa, como la factura. El usuario puede quitar la multimoneda en la nota.
