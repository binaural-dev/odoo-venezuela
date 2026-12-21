## 1. l10n_ve_accountant — pago en Bs no indexado

- [x] 1.1 `wizard/account_payment_register.py`: `_l10n_ve_fixed_invoice_rate` (la regla en un solo método); el monto propuesto son los Bs de emisión; `rate` de `_reconcile_payments` con la proporción de los documentos, salvo que Odoo ya haya forzado una (ajuste a la cuenta de diferencial)
- [x] 1.2 `wizard/account_payment_register.xml`: «Pago indexado» editable también en pagos en Bs
- [x] 1.3 `models/account_move_line.py`: `company_id` en el asiento de diferencial alterno
- [x] 1.4 `tests/test_non_indexed_bs_payment.py` con `Form`: USD y EUR de cliente, proveedor, parcial, cambio de fecha, modo de la compañía, sucursal, pago de más, pago de menos con ajuste a otra cuenta y a la cuenta de diferencial, varias facturas agrupadas y factura en Bs (no aplica)
- [x] 1.5 Versión 19.0.1.0.69

## 2. l10n_ve_igtf — monto de cada pago no agrupado

- [x] 2.1 `wizard/account_payment_register.py`: `_create_payment_vals_from_batch`: en el pago en Bs no indexado (`_l10n_ve_fixed_invoice_rate`), cada pago por los Bs de emisión de su factura
- [x] 2.2 `tests/test_non_indexed_bs_payment_igtf.py`: varias facturas en pagos separados
- [x] 2.3 Versión 19.0.1.2.47

## 3. l10n_ve_exchange_difference — prueba de la casilla

- [x] 3.1 `tests/test_exchange_note_reversal.py`: la prueba que exigía la casilla bloqueada en pagos en Bs pasa a verificar que se puede desmarcar y que el pago no indexado salda sin diferencial en Bs ni nota; versión 19.0.0.0.16

## 4. Verificación
- [x] 4.1 Suites de `l10n_ve_accountant`, `l10n_ve_igtf`, `l10n_ve_igtf_note_debit` y `l10n_ve_exchange_difference` en instalación limpia (`--without-demo=all`): 1187 pruebas, 0 fallos (`l10n_ve_accountant` 710, `l10n_ve_igtf` 410, `l10n_ve_igtf_note_debit` 77, `l10n_ve_exchange_difference` 190)
- [x] 4.2 Matriz `Casos_Pagos_Indexados_y_No_Indexados-V2`: 12 casos de pago en Bs no indexado OK; los indexados y los pagos en moneda extranjera, «No aplica»
