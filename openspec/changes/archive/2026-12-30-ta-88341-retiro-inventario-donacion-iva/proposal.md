## Why

La entrega de donación solo generaba el asiento Debe 613000 Gasto por donaciones / Haber Inventario, al costo, y el recibo. No calculaba IVA ni emitía documento fiscal, y la salida no aparecía en el Libro de Ventas. La Ley del IVA (art. 3 num. 1 y art. 4 num. 3) grava la salida gratuita de bienes del inventario de un contribuyente como retiro. Criterio de Contabilidad (19/11 y 16/12/2026), de Producto (20/11/2026) y decisión C4 del informe de validación de donaciones (tarea [88341](https://binaural.odoo.com/odoo/project.task/88341)).

## What Changes

- `models/res_company.py`, `models/res_config_settings.py`, `views/res_config_setting_views.xml`: ajuste «Cuenta de gasto por IVA de retiros por donación» en el bloque «Ajustes de guía de despacho». Cualquier tipo de cuenta; no puede ser una cuenta de IVA débito fiscal (las de las líneas de impuesto de los impuestos de venta).
- `models/stock_move.py`: `donation_market_value` («Valor de mercado unitario»), propuesto con el precio de venta del producto, y `_get_donation_unit_cost()`.
- `models/stock_picking.py`: `button_validate` exige el valor de mercado y que no sea menor que el costo unitario. `create_invoice()` de una entrega de donación sin venta crea el documento de retiro: factura a nombre de la empresa con la leyenda «Retiro de inventario por donación», impuesto del producto y valor de mercado como base. `donation_withdrawal_move_id` (calculado) lo expone.
- `models/account_move.py`: `is_donation_withdrawal` y `_create_donation_withdrawal_closing_entry()`: asiento de cierre que cancela la cuenta por cobrar contra la cuenta de la base y, si hay IVA, debita la cuenta configurada. Efecto neto: Debe cuenta configurada / Haber IVA débito fiscal.
- `report/donation_receipt_template.xml`: el recibo muestra la referencia del documento de retiro. Montos sin cambios.
- `l10n_ve_stock_account/models/account_move.py`: `_compute_guide_number` ignora los traslados sin número de guía (fallaba con el de una donación).
- Traducción es_VE, pruebas `tests/test_donation_withdrawal.py`, versiones `l10n_ve_donation` 19.0.3.0.12 y `l10n_ve_stock_account` 19.0.2.1.7.

## Out of scope

La venta de donación (decisión C3) y su nota de crédito automática configurable (tarea 90705), las donaciones en dinero, la mercancía recibida en donación (C6) y la anulación automática del documento de retiro: se anula a mano (ver el manual).

## Impact

- **Specs afectadas**: `l10n_ve_donation` (REQ-DON-050 a REQ-DON-054) y `l10n_ve_stock_account` (número de guía de la factura).
- **Datos**: campo nuevo en `stock.move` con valor calculado al actualizar; sin migración de asientos.
- **Qué ve el usuario**: cada línea de una entrega de donación pide el valor de mercado (no menor que el costo). Después de validar, el botón «Crear factura» emite el documento de retiro. Quien no lo use, no cambia: la salida no va al Libro de Ventas. Requiere las alícuotas de venta en Binaural Settings.
- **Validación**: pendiente de Producto y Contabilidad.
