## Why

En CONCRETOS SANTA ROSA, un pago de anticipo al proveedor «PEDRERA SANTA ROSA CA – Carabali» tomaba la cuenta de anticipos de Pedrera (id 1654) en lugar de la de Concretos (id 4393, 1.1.2.07.001), y al confirmar Odoo lo bloqueaba por cruce entre empresas.

Causa: `default_advance_customer_account_id` y `default_advance_supplier_account_id` de `res.partner` no dependían de la compañía: cada contacto guardaba una sola cuenta de anticipos para todas las empresas. Los contactos compartidos del grupo (las propias empresas y los usuarios) tenían guardadas las cuentas de Pedrera, y `l10n_ve_igtf` las usaba sin revisar la compañía del documento. Compartir la cuenta entre empresas no sirve: el anticipo quedaría en la cuenta de otra empresa, con un código distinto en cada plan (en Concretos sería 1.1.1.1, Caja y Bancos). Además, un mismo contacto compartido no podía tener una cuenta personalizada distinta en cada empresa.

## What Changes

- Los dos campos pasan a `company_dependent`: cada empresa guarda su propia cuenta de anticipos por contacto, y un contacto puede tener una cuenta personalizada, distinta de la de la empresa, en cada empresa.
- `res.partner._get_partner_advance_account(is_customer, company)`: la cuenta del contacto para `company` o, si no tiene, la de sus empresas padre (una sucursal usa la de su matriz), solo si pertenece a `company` o a una de sus empresas padre. `_check_igtf_apply_improved` la usa: sin cuenta del contacto no se aplica IGTF, como antes.
- `res.partner._get_advance_account(is_customer, company)`: la anterior o, si no hay, la cuenta de anticipos de la compañía (`advance_customer_account_id` / `advance_supplier_account_id`). Se usa en todos los puntos que leían la cuenta del contacto: cuenta destino del pago (`_compute_destination_account_id`, ahora depende también de `company_id`), asientos de IGTF del pago, asiento por diferencia del asistente de registro de pagos, validación `check_advance_config`, los cruces de anticipo de `account.move` y el cruce de `l10n_ve_igtf_note_debit`.
- `res.partner._auto_init` (función `convert_advance_accounts_to_company_dependent`): antes de que el ORM revise las columnas, si siguen en integer las convierte a jsonb por empresa. No es un script de migración para no depender de la versión instalada. Para cada contacto con cuenta y cada empresa que lo ve (todas si es compartido; su empresa y sus sucursales si no), guarda la cuenta del contacto si es válida para esa empresa y, si no, la cuenta de anticipos de la empresa.
- Pruebas en `l10n_ve_igtf/tests/test_advance_account_per_company.py`.
- Versiones: `l10n_ve_igtf` 19.0.1.2.42 y `l10n_ve_igtf_note_debit` 19.0.1.0.11. Sin textos nuevos.

## Impact

- **Specs afectadas**: `l10n_ve_igtf` (cuentas de anticipo del contacto y cuenta destino de los pagos anticipados).
- **Código**: `l10n_ve_igtf/models/{res_partner,account_payment,account_move,l10n_ve_igtf_utils}.py`, `l10n_ve_igtf/wizard/account_payment_register.py`, `l10n_ve_igtf_note_debit/models/account_move.py`.
- **Qué ve el usuario**: en el formulario del contacto, la cuenta de anticipos que se ve y se edita es la de la empresa activa. Cada empresa registra el anticipo en la cuenta que tiene el contacto para ella o, si no tiene, en su propia cuenta de anticipos. Pedrera y sus sucursales (Cal y Caruceña) siguen usando la cuenta de Pedrera.
- **Integraciones** (integra-addons): `binaural_integration_o`, `binaural_integration_h` y `binaural_mobile_igtf` leen y escriben estos campos; ahora leen y escriben el valor de la empresa del usuario de la integración.
- **Datos**: en staging de Donarca hay que revertir el ajuste que compartió la cuenta 1654 con Concretos antes de validar.

## References

- Ticket: https://binaural.odoo.com/odoo/helpdesk.ticket/16672
