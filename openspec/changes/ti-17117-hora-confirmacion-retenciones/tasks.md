## 1. l10n_ve_payment_extension — hora de confirmación

- [x] 1.1 `models/account_retention.py`: campo `confirmation_datetime`, lo llena `action_post`, lo limpia `action_draft`, no se copia
- [x] 1.2 `models/account_retention.py`: `_get_confirmation_timezone` (zona de la compañía, Caracas por defecto) y `_get_confirmation_datetime_display`
- [x] 1.3 `report/retention_voucher_templates.xml`: línea aparte «Fecha y hora de confirmación», sin corte de línea, en IVA, ISLR y municipal
- [x] 1.4 Vistas de retención de IVA, ISLR y municipal: campo de solo lectura; `i18n/es_VE.po`
- [x] 1.5 `tests/test_retention_confirmation_time.py`: zona de la compañía, Caracas por defecto, usuario con otra zona, día de confirmación, borrador y retenciones anteriores sin hora, render de los tres comprobantes
- [x] 1.6 Versión 19.0.2.2.16 en `__manifest__.py`

## 2. Verificación

- [x] 2.1 Módulo `l10n_ve_payment_extension` completo: 640 pruebas, 0 fallos
- [x] 2.2 Staging: IVA, ISLR y municipal imprimen la línea aparte con la hora de Caracas
