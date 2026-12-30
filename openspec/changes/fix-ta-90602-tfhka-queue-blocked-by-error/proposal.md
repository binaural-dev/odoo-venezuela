## Why

Dos hallazgos de la validación V20 en el staging TFHKA (tareas 90602, HT-11, y 90462, HT-13) con la misma causa: la cola de digitalización se detiene por diario cuando hay un documento en `error` o `data_error`, y lo hace sin decir nada. El documento que espera queda «En cola» sin mensaje ni llamada en `tfhka.api.log`, y parece colgado.

- 90602: la factura hija FDT/2026/0001 se canceló estando en `error` («Documento duplicado»). `button_cancel` lo permite en ese estado, pero la regla de bloqueo solo miraba el estado de digitalización: el documento cancelado, que nunca se va a enviar, detuvo el diario de terceros para siempre.
- 90462: una factura activa en `data_error` (6 formas de pago) detuvo a la siguiente del mismo diario hasta que se corrigió.

El orden estricto por diario se mantiene a propósito (decisión del 2026-12-18): TFHKA exige numeración consecutiva, y un documento que se adelanta deja al anterior con un número de control mayor y una fecha «anterior a la última digitalizada». El criterio de aceptación de la 90462 admite esa vía: que el documento en cola muestre cuál lo detiene.

## What Changes

- `tfhka.digitalization.mixin._tfhka_queue_blocker_domain`: un documento detiene la cola de su ámbito si está en `error`/`data_error` y no está cancelado. Aplica a facturas, retenciones y guías de despacho (las tres tienen estado `cancel`). Uno devuelto a borrador para corregirlo sigue deteniéndola: conserva su número y sale primero.
- `_tfhka_notify_queue_blocked`: cuando el ámbito está detenido, cada documento en cola recibe, una sola vez por documento que bloquea, un aviso en `tfhka_digitalization_error` y en el chatter con el nombre y el estado del que lo detiene. El cron registra el bloqueo en el log del servidor.
- Los dos crons (`_tfhka_cron_process_queue` y `_tfhka_cron_process_queue_multi`) usan esa regla y ese aviso.
- El banner de documentos bloqueados (`_tfhka_digitalization_alert_data`) usa la misma regla: deja de listar cancelados.
- Formularios de factura, retenciones IVA/ISLR y guía de despacho: el campo del error también se ve en un documento en cola que tiene aviso.
- Traducción es_VE. Versión 20.0.1.0.1 de `l10n_ve_invoice_digital` y de `l10n_ve_dispatch_guide_digital` (vistas).

## Impact

- Specs afectadas: `l10n_ve_invoice_digital` (requisito modificado: cola de digitalización TFHKA con cron unificado).
- Código: `l10n_ve_invoice_digital/models/tfhka_digitalization_mixin.py`, vistas de factura y retenciones, `i18n/es_VE.po`, `__manifest__.py`; `l10n_ve_dispatch_guide_digital/views/stock_picking.xml`, `__manifest__.py`.
- En el staging, el FDT/2026/0001 cancelado en `error` deja de detener el diario de terceros sin tocar datos.
