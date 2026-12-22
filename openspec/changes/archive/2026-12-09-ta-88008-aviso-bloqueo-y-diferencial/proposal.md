## Why

Al crear o cruzar un pago, Odoo puede cambiar la fecha en silencio y crear un diferencial cambiario que el usuario no ve hasta después:

- **Fecha:** si la fecha del pago cae en un periodo bloqueado, `_post` la mueve a la primera fecha libre (`_get_accounting_date`). Con la regla de secuencia mensual queda al cierre del mes siguiente al bloqueo. Cuentan las excepciones de bloqueo del usuario (`account.lock_exception`); el bloqueo duro no tiene excepción.
- **Diferencial:** al cruzar facturas y pagos de fechas distintas nace un asiento de diferencial (o una nota con `l10n_ve_exchange_difference`) con montos que el usuario no conoce antes de guardar.

TA-88008 pide avisar ambos ANTES de guardar, con los montos exactos, sin bloquear a los demás usuarios que pagan y cruzan al mismo tiempo.

## What Changes

- **Aviso de bloqueo** (`payment_date_check_mixin`):
  - `_l10n_ve_locked_posting` calcula la fecha real de publicación con el mismo código de Odoo (`_get_violated_lock_dates` / `_get_accounting_date`) sobre un `account.move.new`: no escribe nada.
  - `_l10n_ve_lock_message` arma el texto con las fechas de bloqueo, la fecha de publicación y el monto (y su equivalente en la moneda de la compañía a la tasa de la fecha del pago).
- **Pago en borrador** (`account.payment`): muestra solo el aviso de bloqueo, nunca el diferencial. Al confirmar desde el botón (contexto `l10n_ve_confirm_lock_date`) abre `l10n_ve.payment.lock.confirm` con «Confirmar con esa fecha» o «Volver y cambiar la fecha». Si la fecha cambió, deja una nota en el chatter. Las llamadas desde código no abren el diálogo.
- **Ensayo real en savepoint** (`exchange_preview._l10n_ve_exchange_attempt`):
  - se ejecuta la operación de verdad, con todo lo que agregan los módulos (IGTF, anticipos, notas);
  - sin diferencial ni cambio de fecha se conserva (costo 1x);
  - si no, se deshace (savepoint, precommit/postcommit y colas propias) y se muestra la revisión;
  - al confirmar se repite y solo se conserva si sale idéntico (misma clave). Si cambió (otra tasa, otro usuario), se vuelve a mostrar sin guardar.
  - mientras corre (y en la vista previa) deja una marca en el cursor: un módulo que envía a otro sistema (H, O, Unidigital) consulta `_l10n_ve_skip_external()` y no envía. Si el ensayo se iba a conservar y algún módulo omitió un envío, se deshace y se ejecuta de verdad sin la marca (costo 2x solo en ese caso). Una cola de envíos no alcanza: O pide el número fiscal de la nota al publicarla;
  - los documentos del cruce se bloquean (`FOR UPDATE`) antes del savepoint, así que nadie los cambia entre el ensayo y la ejecución real.
- **Wizard de pago de la factura** (`account.payment.register`): revisión con fecha de publicación, monto publicado, diferencial nativo y alterno, documento, diario y fecha; casilla obligatoria. Funciona igual en pago múltiple, agrupado o no (totales).
- **«Agregar» en la factura** y **conciliación bancaria** (enterprise): el widget llama a `l10n_ve_assign_outstanding_reviewed` y el selector de apuntes a `l10n_ve_set_line_reviewed`. Con diferencial devuelven `l10n_ve.exchange.review.wizard`; sin él, cruzan directo como antes.
- **Cruce de anticipos en Bs** (`l10n_ve_igtf`, `revalorize_advance_wizard`, solo en Mixto): vista previa por opción en modo preview (nombres PREVIEW, sin asientos de diferencial, `lock_timeout` de 1 s) y casilla de confirmación. En Activo y Desactivado el anticipo se aplica directo desde «Agregar», con la revisión de arriba.
- **Fechas movidas:** un gancho en `_get_accounting_date` anota, durante el ensayo o la vista previa, cada fecha que Odoo mueve por período bloqueado o por la secuencia del diario; las revisiones avisan las que quedan en un asiento creado, con diario, fecha original, fecha real y motivo, y exigen la casilla aunque no haya diferencial.
- **Ubicación y traducciones:** en el wizard de pago la revisión va debajo de los campos nativos, antes de los botones, y la casilla queda alineada con su texto en las tres revisiones; todo texto nuevo del cambio tiene su traducción es_VE, verificada contra la plantilla de la base.
- **Concurrencia:** el ensayo vive en un savepoint de la misma transacción; los bloqueos de fila tomados en el ensayo se liberan al deshacer, y el de los documentos del cruce dura hasta el commit (otro usuario que pague la misma factura espera; las demás no). La vista previa de anticipos usa `lock_timeout` para no esperar a otros usuarios.
- Traducciones es_VE de todos los textos nuevos.

## Out of scope

Siguen cruzando sin revisión, como antes, porque no pasan por un botón del usuario o no son de este repo:

- La conciliación bancaria automática (cron y modelos de conciliación de enterprise: `_try_auto_reconcile_statement_lines`), que llama a `set_line_bank_statement_line` desde el servidor.
- El popover de monto parcial de `account_payment_widget_amount` (third-party-addons), que llama a `js_assign_outstanding_line` directamente.
- El detalle por factura en la revisión del pago múltiple: hoy muestra los totales del lote.

## Hallazgo no corregido

Cuando el bloqueo mueve la fecha, los Bs. del pago conservan la tasa de la fecha original (solo cambia la fecha), pero la cabecera muestra `foreign_rate` de la fecha nueva. Queda reportado.

## Impact

- `l10n_ve_accountant`: `models/payment_date_check_mixin.py`, `models/payment_lock_warning.py`, `models/exchange_preview.py`, `wizard/payment_register_review.py`, `wizard/exchange_review_wizard.py`, vistas, `static/src/components/exchange_review/*.js`, seguridad, es_VE.
- `l10n_ve_igtf`: `wizard/revalorize_advance_wizard.*`, es_VE, pruebas.
- `l10n_ve_exchange_difference`: gancho de vista previa de notas.
