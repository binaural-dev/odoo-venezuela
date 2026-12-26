## Why

Tarea 89433 (H-08): TFHKA (`l10n_ve_invoice_digital`) y Unidigital (`binaural_unidigital`) comparten el mismo campo `account.journal.digital_invoice` y ninguna mira de qué imprenta es el diario. Con las dos imprentas activas en la compañía, al postear una factura de un diario de Unidigital TFHKA la ponía en su cola («En cola»), donde queda atascada (una factura en cola no se puede reabrir ni cancelar). Además, el asistente de alerta al postear consultaba la compañía activa del usuario y no la de la factura.

## What Changes

- `l10n_ve_invoice`: nuevo campo `account.journal.digital_invoice_provider` (Selection vacía y extensible, «Imprenta digital»); si hay una sola opción instalada, es el valor por defecto.
- `l10n_ve_invoice_digital`: agrega la opción `tfhka`, el helper `_is_tfhka_journal()` y una restricción (diario digital sin imprenta). Toda decisión de «este diario es de TFHKA» (cola, elegibilidad, «no aplica», validación de fecha, botones, generación manual y lotes) usa el helper y exige la bandera TFHKA de la compañía de la factura.
- El asistente de alerta al postear usa la compañía de la factura.
- Etiquetas de pantalla con «TFHKA» (Digitalizado, Estado y Error de digitalización) para distinguirlas de las de otra imprenta; el formulario del diario muestra la imprenta.
- `_tfhka_process_digitalization`: una factura que ya estaba en la cola y cuyo diario no es de TFHKA pasa a «No aplica» con una nota en el chatter, sin llamar a TFHKA ni detener su diario.
- Migración: los diarios digitales sin imprenta de compañías TFHKA pasan a `tfhka`, salvo los que tengan `unidigital_serie_id`. Después, las facturas de diarios de otra imprenta que estén en la cola o en error pasan a «No aplica», salvo una interrumpida que el log de la API muestre como emitida.

## Impact

- **Módulos:** `l10n_ve_invoice` (20.0.1.0.2) y `l10n_ve_invoice_digital` (20.0.1.0.5), con traducciones es_VE.
- **Usuarios:** quien configura diarios digitales debe elegir la imprenta; las facturas de diarios de otra imprenta quedan «No aplica» para TFHKA.
- **Datos:** migración `20.0.1.0.5`; `binaural_unidigital` debe agregar su opción y asignarla a sus diarios (parte 2 de la tarea).
