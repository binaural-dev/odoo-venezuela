## 1. l10n_ve_pos_sale — orden de venta → factura del PdV

- [x] 1.1 `models/sale_order.py`: `_get_pos_invoices`, `invoice_count` y `action_view_invoice` con las facturas del PdV; `invoice_ids` sin cambios
- [x] 1.2 Pruebas: botón Facturas, sin duplicar `qty_invoiced` / `untaxed_amount_invoiced` / `amount_unpaid`, nota de crédito del reembolso, vendedor sin grupo del PdV

## 2. l10n_ve_pos_sale — factura del PdV → pagos y orden de venta

- [x] 2.1 `models/account_move.py`: `pos_payment_count`, `action_view_pos_payments`; `sale_order_count` y `action_view_source_sale_orders` con la orden de venta de origen
- [x] 2.2 `views/account_move_views.xml`: botón Pagos del PdV; `i18n/es_VE.po`
- [x] 2.3 Pruebas: pagos con la sesión abierta y cerrada, enlace inverso a la orden de venta, factura sin PdV
- [x] 2.4 Versión 19.0.0.1.0 en `__manifest__.py`

## 3. Verificación

- [x] 3.1 Suite de `l10n_ve_pos_sale` en base limpia (sin demo) con `binaural_pos_sale`, `l10n_ve_pos_igtf` y `binaural_pos_multicurrency`: 9/9
- [x] 3.2 Ambiente `19consultoriapos` (rama `release`): con `l10n_ve_pos_sale` instalado, las 7 órdenes de venta liquidadas en el PdV muestran Facturas 1 con `qty_invoiced` 1/1 y `amount_unpaid` 0; la factura INV/2026/0035 muestra Órdenes de venta y Pagos del PdV, que abre el pago de una sesión cerrada
