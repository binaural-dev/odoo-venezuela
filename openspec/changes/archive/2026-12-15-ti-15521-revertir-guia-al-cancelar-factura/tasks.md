## 1. l10n_ve_stock_account — reversión de la factura de la guía

- [x] 1.1 `account_move.py`: `button_cancel` y `unlink` revierten guía y `qty_invoiced` solo para `from_picking` + `out_invoice`
- [x] 1.2 `account_move.py`: `button_draft` reaplica el estado o bloquea si la guía ya tiene otra factura activa
- [x] 1.3 `stock_picking.py`: `_update_order_sale_invoiced` suma solo lo entregado por la guía; `_revert_order_sale_invoiced` resta lo de la factura cancelada, acotado a la guía
- [x] 1.4 `stock_picking.py`: `_compute_invoice_count` excluye canceladas
- [x] 1.5 Texto traducido en `i18n/es_VE.po`; versión 19.0.2.1.6

## 2. Verificación

- [x] 2.1 `tests/test_create_invoice_cancel.py`: 14 pruebas
- [x] 2.2 Suite completa de `l10n_ve_stock_account` en base limpia: 194/194 (base: 180/180)
