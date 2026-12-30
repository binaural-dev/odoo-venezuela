## Why

Una factura con tarifa en bolívares y «Mostrar cuadro de pago» pasa a dos monedas al cobrarla en divisa. Su nota de crédito o de débito hereda esa configuración, pero no el cobro que la justifica, y Odoo no deja crearla: «'Multi-Currency Invoice' cannot be enabled when the selected pricelist is in the company base currency».

## What Changes

- La nota de una factura en dos monedas admite la multimoneda y la moneda de línea de su factura, aunque su tarifa esté en la moneda base y no tenga cobros.
- Al abrir la nota ya no se apaga la multimoneda heredada.
- Una nota de una factura en una sola moneda sigue igual.

## Impact

- **Specs afectadas**: `l10n_ve_invoice_digital`.
- **Código**: `multi_currency_available`, `allowed_line_currency_ids` y `multi_currency_invoice_lock` en `models/account_move.py`.
- **Usuarios**: esas notas se pueden crear y se informan a The Factory HKA en bolívares y en divisa, como la factura. El usuario puede quitar la multimoneda en la nota.
