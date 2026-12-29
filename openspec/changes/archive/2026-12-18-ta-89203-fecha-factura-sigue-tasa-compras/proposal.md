## Why

En compras la fecha de tasa (`invoice_date`) se escribe a mano y la fecha de factura (`invoice_date_display`) no la sigue: una factura puede quedar valorada a la tasa de una fecha distinta a la de su documento, y al pagarla la cuenta por pagar no cierra en USD. Lo mismo en las notas creadas a mano desde la factura. (Tarea #89203, R2.)

## What Changes

- `l10n_ve_accountant`: ajuste de compañía `l10n_ve_purchase_date_follows_rate` (apagado por defecto) y grupo `group_edit_purchase_dates`. Con el ajuste activo, en documentos de compra el onchange de `invoice_date` copia la fecha a `invoice_date_display`, que queda de solo lectura salvo para el grupo. El asistente de reversión usa `account.move._l10n_ve_manual_note_document_date` para la fecha de factura de la nota.
- `l10n_ve_invoice`: el asistente de Nota de Débito usa el mismo método.
- `l10n_ve_igtf_note_debit`: la ND de IGTF y su reverso pasan `l10n_ve_note_keeps_document_date` y quedan igual que antes.
- `binaural_purchase` (integra-addons): el ajuste nuevo y `use_invoice_rate_from_purchase_order` son excluyentes.
- Decisión de Producto: la tasa manda; solo compras; nada creado por código cambia; no hay validación nueva al publicar (las fechas futuras ya están bloqueadas).

## Impact

- **Specs afectadas**: `l10n_ve_accountant` (requisito nuevo «En compras, la fecha de factura sigue a la fecha de tasa»; «Fechas de la Nota de Crédito» con la excepción de compras), `l10n_ve_invoice` («Fechas de la Nota de Débito» con la misma excepción), `binaural_purchase` (requisito nuevo de exclusión).
- **No cambia**: ventas, pagos, notas automáticas de diferencial e IGTF, órdenes de compra, integraciones e importaciones.

## References

- Tarea: https://binaural.odoo.com/odoo/action-341/89203
