## 1. Cuenta por cobrar del pago

- [x] 1.1 `l10n_ve_pos_igtf/models/pos_payment.py`: `_get_pos_receivable_account` con cadena partner, factura de la orden, valor por defecto de la compañía y `UserError`.
- [x] 1.2 `l10n_ve_pos_igtf/models/pos_payment.py`: `_create_payment_moves` usa esa cuenta en la línea de crédito.
- [x] 1.3 `l10n_ve_pos_igtf/models/pos_order.py`: `_apply_invoice_payments` usa la misma cuenta para conciliar la factura.

## 2. Cuenta IGTF

- [x] 2.1 `l10n_ve_pos_igtf/models/pos_payment.py`: `_get_igtf_account` toma la cuenta de `order.company_id` y lanza `UserError` si falta.

## 3. Traducciones y pruebas

- [x] 3.1 `l10n_ve_pos_igtf/i18n/es_VE.po`: mensajes de error nuevos.
- [x] 3.2 `l10n_ve_pos_igtf/tests/test_pos_payment_receivable_fallback.py`: conciliación sin cuenta del partner, `UserError` sin ninguna cuenta y `UserError` sin cuenta IGTF.
- [x] 3.3 `l10n_ve_pos_igtf/__manifest__.py`: versión actualizada.

## 4. Deuda

- [ ] 4.1 Crear la spec completa de `l10n_ve_pos_igtf` en una tarea aparte.
