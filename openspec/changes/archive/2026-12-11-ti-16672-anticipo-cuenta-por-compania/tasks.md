## 1. l10n_ve_igtf — cuenta de anticipos por empresa

- [x] 1.1 `models/res_partner.py`: campos `company_dependent`; helpers `_get_partner_advance_account` y `_get_advance_account`; `_check_igtf_apply_improved` usa el primero
- [x] 1.2 `models/account_payment.py`: `_compute_destination_account_id` (depende de `company_id`) y `_create_igtf_moves_in_payments` usan `_get_advance_account`
- [x] 1.3 `wizard/account_payment_register.py`: `_create_move_to_reconcile_with_payment_difference` usa `_get_advance_account`
- [x] 1.4 `models/l10n_ve_igtf_utils.py`: `check_advance_config` valida con `_get_advance_account`
- [x] 1.5 `models/account_move.py`: los dos cruces de anticipo y el asiento de IGTF del pago usan `_get_advance_account`
- [x] 1.6 `migrations/19.0.1.2.41/pre-10-partner_advance_accounts_company_dependent.py`: columnas a jsonb por empresa
- [x] 1.7 `tests/test_advance_account_per_company.py`: anticipo de proveedor y de cliente desde otra empresa, empresa dueña de la cuenta, sucursal, cuenta personalizada, cuenta distinta por empresa en un contacto compartido, contacto sin cuenta, cuenta de otra empresa guardada
- [x] 1.8 Versión 19.0.1.2.41 en `__manifest__.py`

## 2. l10n_ve_igtf_note_debit

- [x] 2.1 `models/account_move.py`: el cruce usa `_get_advance_account`
- [x] 2.2 Versión 19.0.1.0.11 en `__manifest__.py`

## 3. Verificación

- [x] 3.1 Migración en una base en 19.0.1.2.40 con matriz, sucursal y otra empresa: jsonb por empresa, sin columnas `_moved0`, lectura correcta por el ORM
- [x] 3.2 `TestAdvanceAccountPerCompany`: 10 pruebas, 0 fallos; sin el cambio fallan 7
- [x] 3.3 Suites de `l10n_ve_igtf`, `l10n_ve_igtf_note_debit` y `l10n_ve_exchange_difference` en base limpia: 394 pruebas, 0 fallos
