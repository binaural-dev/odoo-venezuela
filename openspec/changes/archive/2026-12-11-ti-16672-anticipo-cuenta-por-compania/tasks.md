## 1. l10n_ve_igtf — cuenta de anticipos por empresa

- [x] 1.1 `models/res_partner.py`: campos `company_dependent`; helpers `_get_partner_advance_account` y `_get_advance_account`; `_check_igtf_apply_improved` usa el primero
- [x] 1.2 `models/account_payment.py`: `_compute_destination_account_id` (depende de `company_id`) y `_create_igtf_moves_in_payments` usan `_get_advance_account`
- [x] 1.3 `wizard/account_payment_register.py`: `_create_move_to_reconcile_with_payment_difference` usa `_get_advance_account`
- [x] 1.4 `models/l10n_ve_igtf_utils.py`: `check_advance_config` valida con `_get_advance_account`
- [x] 1.5 `models/account_move.py`: los dos cruces de anticipo y el asiento de IGTF del pago usan `_get_advance_account`
- [x] 1.6 `res.partner._auto_init`: columnas a jsonb por empresa (era la migración `19.0.1.2.41`, ver 4.2)
- [x] 1.7 `tests/test_advance_account_per_company.py`: anticipo de proveedor y de cliente desde otra empresa, empresa dueña de la cuenta, sucursal, cuenta personalizada, cuenta distinta por empresa en un contacto compartido, contacto sin cuenta, cuenta de otra empresa guardada
- [x] 1.8 Versión 19.0.1.2.42 en `__manifest__.py`

## 2. l10n_ve_igtf_note_debit

- [x] 2.1 `models/account_move.py`: el cruce usa `_get_advance_account`
- [x] 2.2 Versión 19.0.1.0.11 en `__manifest__.py`

## 3. Verificación

- [x] 3.1 Conversión en una base en 19.0.1.2.40 con matriz, sucursal y otra empresa: jsonb por empresa, sin columnas `_moved0`, lectura correcta por el ORM
- [x] 3.2 `TestAdvanceAccountPerCompany`: 10 pruebas, 0 fallos; sin el cambio fallan 7
- [x] 3.3 Suites de `l10n_ve_igtf`, `l10n_ve_igtf_note_debit` y `l10n_ve_exchange_difference` en base limpia: 394 pruebas, 0 fallos

## 4. Review: la migración no corría en staging

- [x] 4.1 Versión 19.0.1.2.42: la 19.0.1.2.41 ya la tenía la base por TI-16874 y Odoo saltaba la migración (`cannot cast type integer to jsonb` al cargar el registro)
- [x] 4.2 Sin script de migración: la conversión pasa a `res_partner.convert_advance_accounts_to_company_dependent` y la llama `res.partner._auto_init`, así corre con cualquier versión instalada (solo convierte una columna integer)
- [x] 4.3 Pruebas: `_auto_init` convierte una columna integer con la cuenta por empresa; sobre una columna ya convertida no cambia nada

## 5. Review: contactos nuevos en las otras empresas

- [x] 5.1 Un campo company_dependent guarda el valor solo para la empresa activa: un contacto compartido creado en una empresa quedaba sin cuenta en las demás y ahí `_check_igtf_apply_improved` dejaba de aplicar el IGTF
- [x] 5.2 `res.partner.create` llena la cuenta en cada empresa que ve al contacto (`_set_advance_accounts_in_other_companies`), con la misma regla que la conversión; con la cuenta indicada vacía no llena nada
- [x] 5.3 Pruebas: contacto nuevo compartido, cuenta indicada válida o no para la otra empresa, creado sin cuenta y contacto de una sola empresa

## 6. Review: sucursal, formulario y dominio

- [x] 6.1 `_get_partner_advance_account` lee la cuenta de las empresas padre con `sudo`: un usuario que solo tiene la sucursal recibía «Access to unauthorized or invalid companies»; la validación contra `company.parent_ids` sigue impidiendo una cuenta de otra empresa
- [x] 6.2 Formulario del contacto: los campos dejan de ser `required`, porque pueden quedar vacíos en una sucursal o en una empresa sin cuentas de anticipo; el pago usa la cuenta de la empresa padre o la de la empresa
- [x] 6.3 Campos con `check_company`, como las cuentas `company_dependent` del core: el selector solo muestra cuentas de la empresa activa o de sus empresas padre y no se puede guardar una de otra empresa
- [x] 6.4 La consulta de `information_schema.columns` filtra por `table_schema = current_schema()`
- [x] 6.5 Pruebas: usuario con acceso solo a la sucursal, formulario sin la cuenta obligatoria, cuenta de otra empresa rechazada; sin el cambio fallan las 3
