## Why

Al validar varios traslados de donación juntos (por ejemplo desde la lista de traslados), quedaban en un solo asiento de valoración. El core de Odoo 19 no crea un asiento por validación: `stock.move._create_account_move` agrupa los movimientos validados juntos por **compañía y contacto contable del traslado**. Dos donaciones al mismo beneficiario, o dos sin beneficiario (solo con motivo), compartían asiento, con tres consecuencias (tarea [88752](https://binaural.odoo.com/odoo/action-341/88752), seguimiento del ticket [16331](https://binaural.odoo.com/odoo/my-tickets/16331), caso señalado por Mariuska Parra el 02/12/2026):

- La referencia del asiento juntaba los motivos de todas las donaciones del lote.
- La sucursal de la cabecera salía de uno solo de los traslados.
- No se podía revertir una donación sin revertir las otras del lote.

## What Changes

- `models/stock_move.py`: `_create_account_move` llama a `super()` una vez por traslado de donación (`grouped("picking_id")`) y no una vez por tipo (entrega o recepción). Cada asiento queda marcado `is_donation`, con solo los apuntes de su traslado y el motivo del traslado como referencia. Un traslado es entrega o recepción, así que una entrega y una recepción siguen sin compartir asiento.
- Prueba `tests/test_donation_batch_entries.py` (10): montos balanceados en bolívares y en la moneda alterna, los mismos montos y tasa que los mismos traslados validados por separado, sin beneficiario, sin motivo, entrega con recepción y reversión como Gestor de Donaciones.
- Versión del manifest de `l10n_ve_donation` a `19.0.3.0.7`.

## Out of scope

Decisiones de Producto (cuestionario respondido por José Hernández, 08/12/2026):

- **2.1** Un traslado sin motivo, como la recepción, lleva el nombre del traslado como referencia.
- **2.2** Los asientos de lotes ya validados no se separan: sin migración ni reescritura de asientos publicados. Falta la confirmación de Contabilidad (Andreína Tortolero) en el chatter de la tarea 88752.
- **2.3** Las entregas que vienen de un pedido de donación siguen fuera de este flujo: su contabilidad no cambia.
- **2.4** La validación en un ambiente real con sucursales la hace Producto cuando exista el staging (`binateluz-sucursales19` con el arreglo del 16331).

Otros límites:

- Un asiento por sucursal y bloquear el lote: descartados en la tarea.
- La sucursal de cada asiento no la resuelve este módulo: sale de `binaural_subsidiary_stock` (arreglo del 16331) cuando está instalado, y `l10n_ve_donation` no depende de él.
- Caso previo a este cambio, leído en el código y no reproducido: `_is_donation_move` trata como donación un desecho (scrap) hecho desde un traslado de donación sin validar o desde una recepción ya hecha, porque el movimiento del desecho hereda el traslado. Queda para un ticket de seguimiento.
- La copia de la spec dentro del módulo (REQ-DON-030, que habla de valorar aparte las entregas y las recepciones «por conjunto») conserva su texto anterior.

## Impact

- **Specs afectadas**: `l10n_ve_donation` (requisito nuevo REQ-DON-040).
- **Código**: solo `_create_account_move` y su prueba. Sin cambios de vistas, reportes ni migración.
- **Qué ve el usuario**: al validar varias donaciones juntas, un asiento por cada una, con su motivo; el Recibo y el Certificado salen igual; y se puede revertir un asiento sin tocar los otros. Los montos no cambian.
- **Validación**: aprobada por José Hernández (Producto) en la tarea 88752, 08/12/2026 19:54 UTC.
