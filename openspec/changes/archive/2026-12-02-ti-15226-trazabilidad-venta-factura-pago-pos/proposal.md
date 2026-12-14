## Why

Cuando una orden de venta se cobra y factura en el PdV, los montos, impuestos y asientos cuadran, pero se pierde la navegación (tickets 15226 y 16766):

- La orden de venta no muestra el botón **Facturas**: `sale` arma `invoice_ids` e `invoice_count` desde `order_line.invoice_lines`, y `pos_sale` no llena `sale_line_ids` en la factura del PdV.
- La factura del PdV no muestra sus pagos: el botón **Pagos** de `account` cuenta `account.payment`, y el PdV concilia la factura con asientos misceláneos ligados a `pos.payment`, sin `account.payment`.

Llenar `sale_line_ids` no es una opción: `pos_sale` suma `pos_order_line_ids` encima de las líneas facturadas en `qty_invoiced`, `untaxed_amount_invoiced` y `amount_unpaid`, y `_get_downpayment_lines` asume esas líneas vacías. Se duplicarían los montos.

## What Changes

- `sale.order`: `invoice_count` y `action_view_invoice` suman las facturas y notas de crédito de las órdenes del PdV que liquidaron la orden (`pos_order_line_ids` y sus reembolsos → `account_move`). `invoice_ids` y su búsqueda quedan como en `sale`.
- `account.move`: campo `pos_payment_count` y botón **Pagos del PdV** (grupo usuario del PdV) que abre los `pos.payment` de las órdenes de la factura; `sale_order_count` y `action_view_source_sale_orders` incluyen la orden de venta de origen de las líneas del PdV.
- Pruebas: `l10n_ve_pos_sale/tests/test_pos_sale_traceability.py`.
- Versión de `l10n_ve_pos_sale`: 19.0.0.1.0.

## Impact

- **Specs afectadas**: `l10n_ve_pos_sale` (nueva).
- **Código**: `l10n_ve_pos_sale/models/sale_order.py`, `l10n_ve_pos_sale/models/account_move.py`, `l10n_ve_pos_sale/views/account_move_views.xml`, `i18n/es_VE.po`.
- **Qué ve el usuario**: en la orden de venta liquidada en el PdV aparece **Facturas**; en la factura del PdV aparecen **Pagos del PdV** y **Órdenes de venta**.
- **Lo que no cambia**: cantidades y montos facturados, `amount_unpaid`, anticipos, asientos, impuestos, `invoice_ids` (lo leen el costo de ventas y la valoración de `sale_stock`, el asistente de anticipos y la cancelación de facturas en borrador).
- **Permisos**: los contadores se leen en sudo (como `pos_order_count`); el botón de pagos solo se muestra al grupo usuario del PdV, el único con acceso a `pos.payment`.
