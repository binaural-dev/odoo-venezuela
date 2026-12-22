## Why

Los comprobantes de retención de IVA, ISLR y municipal imprimían solo la fecha. Los usuarios necesitan saber a qué hora se confirmó cada retención (ticket 17117, INC-46). Imprimir la hora junto a la fecha del comprobante no sirve: la fecha del comprobante (`date` / `date_accounting`) puede ser de otro día que el de la confirmación, y saldría una fecha y una hora que nunca coincidieron. Y la hora no puede cambiar según quién imprima: el ticket pide hora de Venezuela.

## What Changes

- Nuevo campo `account.retention.confirmation_datetime` (solo lectura, no se copia): `action_post` lo llena con el momento (UTC) en que la retención pasa a Emitido; `action_draft` lo limpia.
- Los comprobantes de IVA, ISLR y municipal imprimen una línea aparte, «Fecha y hora de confirmación» (DD/MM/AAAA HH:MM:SS), distinta de la fecha del comprobante. Solo con la retención emitida y con hora guardada.
- La hora se muestra en la zona horaria de la compañía de la retención (`company_id.partner_id.tz`) y, si no tiene, en `America/Caracas`. No depende del usuario que imprime.
- El campo se ve de solo lectura en los formularios de IVA, ISLR y municipal; traducción es_VE.
- Pruebas en `tests/test_retention_confirmation_time.py`.
- Versión de `l10n_ve_payment_extension`: 19.0.2.2.16.

## Impact

- **Specs afectadas**: `l10n_ve_payment_extension` (comprobantes de retención).
- **Código**: `models/account_retention.py`, `report/retention_voucher_templates.xml`, vistas de retención de IVA, ISLR y municipal, `i18n/es_VE.po`. Sin migración.
- **Qué ve el usuario**: una línea «Fecha y hora de confirmación» en el comprobante de las retenciones confirmadas desde esta versión.
- **Lo que no cambia**: la fecha del comprobante; las retenciones emitidas antes del cambio (no tienen hora y salen sin esa línea); el reporte XLSX municipal, que sigue sin hora.
