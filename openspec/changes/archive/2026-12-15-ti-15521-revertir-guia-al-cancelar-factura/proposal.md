## Why

Al cancelar o eliminar una factura creada desde una guía de despacho, la guía seguía en «Facturado» y el pedido de venta como «Totalmente facturado», sin ninguna factura activa y sin poder volver a facturar la entrega (ticket 15521). `create_invoice()` marca la guía y suma `qty_invoiced` a mano, fuera del flujo nativo, y nada deshacía esos efectos.

## What Changes

- `account.move`: `button_cancel` y `unlink` revierten el estado de la guía y el `qty_invoiced` de la orden, solo para facturas de cliente creadas desde la guía (`from_picking` y `out_invoice`).
- `account.move.button_draft`: sobre una factura cancelada de la guía, reaplica el estado facturado, o lo bloquea con un error si la guía ya tiene otra factura activa.
- `stock.picking._update_order_sale_invoiced`: suma solo lo que entregó la guía, no el `qty_delivered` de toda la orden.
- `stock.picking._compute_invoice_count`: no cuenta facturas canceladas.
- Versión 19.0.2.1.6. Un texto nuevo traducido en `es_VE.po`.

## Impact

- **Specs afectadas**: `l10n_ve_stock_account` (estado de facturación de la guía, factura de cliente desde el traslado, y dos requirements nuevos).
- **Código**: `l10n_ve_stock_account/models/account_move.py`, `l10n_ve_stock_account/models/stock_picking.py`.
- **Qué ve el usuario**: la guía vuelve a «Por facturar» al cancelar o eliminar su factura, y un aviso si intenta pasar a borrador una factura cancelada de una guía ya refacturada.
- **Lo que no cambia**: la cantidad de cada línea de la factura sigue siendo el `qty_delivered` de toda la línea de venta; se reporta aparte.

## References

- Ticket: https://binaural.odoo.com/odoo/all-tickets/15521
- PR: https://github.com/binaural-dev/odoo-venezuela/pull/1512
