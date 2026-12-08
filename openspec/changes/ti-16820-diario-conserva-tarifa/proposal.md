## Why

En una factura de cliente en borrador creada desde un pedido de venta en USD, al cambiar solo el **Diario** (a uno sin moneda propia, de otra sucursal) la tarifa pasaba a la predeterminada del cliente (VEF), la moneda de la factura pasaba de USD a VEF y los precios de las líneas se recalculaban (de 640,43 USD a 1,00 Bs). Al guardar, además, fallaba con «La tarifa y la factura deben tener la misma divisa».

Causa: `_compute_pricelist_id` de `account_invoice_pricelist` depende de `partner_id` y `company_id`. Al cambiar el diario el núcleo recalcula `company_id` (y el cliente web lo envía en el write junto con `currency_id`), así que la tarifa se pisaba con la del cliente mientras la moneda enviada seguía en USD; `_check_currency` (solo se omite en pruebas) lanzaba el error.

## What Changes

- `_compute_pricelist_id` de `account.move` (`l10n_ve_accountant`): una factura que ya tiene tarifa solo la recalcula si cambia el cliente. En el formulario compara con el cliente guardado; en `write` se marcan las facturas cuyo `partner_id` cambia y cada marca se consume al recalcular. Si la tarifa pertenece a una compañía que no es la de la factura ni una de sus padres, se recalcula.
- Pruebas en `tests/test_invoice_price_unit_pricelist.py`, con la restricción `force_check_currecy` activa y escribiendo como el cliente web.
- Versión de `l10n_ve_accountant`: 19.0.1.0.58. Sin textos nuevos ni migración.

## Impact

- **Specs afectadas**: `l10n_ve_accountant` (tarifa de la factura).
- **Código**: `l10n_ve_accountant/models/account_move.py`. No se toca `account_invoice_pricelist` (repo de terceros).
- **Qué ve el usuario**: cambiar el diario ya no cambia la tarifa, la moneda ni los precios de la factura.
- **Lo que no cambia**: cambiar el cliente sigue recalculando la tarifa.

## References

- Ticket: https://binaural.odoo.com/odoo/helpdesk.ticket/16820
- PR: https://github.com/binaural-dev/odoo-venezuela/pull/1726
