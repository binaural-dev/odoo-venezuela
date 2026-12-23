## 1. l10n_ve_accountant — pago en Bs no indexado

- [x] 1.1 `wizard/account_payment_register.py`: `_l10n_ve_fixed_invoice_rate` (la regla en un solo método); el monto propuesto son los Bs de emisión; `rate` de `_reconcile_payments` con `invoice_currency_rate` de la factura en moneda extranjera (prueba `test_only_foreign_currency_invoices_force_their_rate`), salvo que Odoo ya haya forzado una (ajuste a la cuenta de diferencial)
- [x] 1.2 `wizard/account_payment_register.xml`: «Pago indexado» editable también en pagos en Bs
- [x] 1.3 `models/account_move_line.py`: `company_id` en el asiento de diferencial alterno
- [x] 1.4 `tests/test_non_indexed_bs_payment.py` con `Form`: USD y EUR de cliente, proveedor, parcial, cambio de fecha, modo de la compañía, sucursal, pago de más, pago de menos con ajuste a otra cuenta y a la cuenta de diferencial, varias facturas agrupadas y factura en Bs (no aplica)
- [x] 1.5 La casilla recuerda la elección del usuario al cambiar de moneda (`l10n_ve_indexed_chosen`, `l10n_ve_indexed_choice`, `_onchange_l10n_ve_indexed_choice`), con su prueba y traducciones
- [x] 1.6 La validación de una sola tasa pasa a `action_force_register_payment`, para que también valga desde el botón «Pagar» de la lista; pruebas `test_invoices_of_different_rates_cannot_be_paid_together`, `test_list_button_pays_invoices_of_the_same_rate_together`, `test_grouped_invoices_with_different_amounts_due` (varias facturas del mismo contacto con adeudos distintos, una ya abonada) y, en `l10n_ve_igtf`, `test_both_pay_buttons_apply_the_same_checks` (tasa, moneda y contacto)
- [x] 1.7 Versión 19.0.1.0.71
- [x] 1.8 Pruebas de pronto pago (no aplica al pago en Bs; agrupado y, en `l10n_ve_igtf`, pagos separados) y de nota de crédito de cliente y de proveedor

## 2. l10n_ve_igtf — monto de cada pago no agrupado

- [x] 2.1 `wizard/account_payment_register.py`: `_create_payment_vals_from_batch`: en el pago en Bs no indexado (`_l10n_ve_fixed_invoice_rate`), cada pago por los Bs de emisión de su factura
- [x] 2.2 `tests/test_non_indexed_bs_payment_igtf.py`: varias facturas en pagos separados
- [x] 2.3 Versión 19.0.1.2.47

## 3. l10n_ve_exchange_difference — prueba de la casilla

- [x] 3.1 `tests/test_exchange_note_reversal.py`: la prueba que exigía la casilla bloqueada en pagos en Bs pasa a verificar que se puede desmarcar y que el pago no indexado salda sin diferencial en Bs ni nota; versión 19.0.0.0.16
- [x] 3.2 `views/exchange_mode_views.xml`: «Registrar diferencial como» solo con diferencial en Bs, en el asistente de pago y en la revisión del cruce; pruebas `test_alternate_only_difference_offers_no_note` y `test_bs_difference_offers_the_note`

## 4. Verificación
- [x] 4.1 Suites de `l10n_ve_accountant`, `l10n_ve_igtf`, `l10n_ve_igtf_note_debit` y `l10n_ve_exchange_difference` sobre copias de una base instalada con `--without-demo=all`: 1208 pruebas, 0 fallos (`l10n_ve_accountant` 628, `l10n_ve_igtf` 345, `l10n_ve_igtf_note_debit` 61, `l10n_ve_exchange_difference` 174)
- [x] 4.2 Matriz `Casos_Pagos_Indexados_y_No_Indexados-V2`: 12 casos de pago en Bs no indexado OK; los indexados y los pagos en moneda extranjera, «No aplica»
- [x] 4.3 Con las pruebas de 1.8, los cuatro módulos en una misma base limpia (`-i`, `--without-demo=all`): 1201 pruebas, 0 fallos
