## Why

En el staging de TFHKA V20, la factura hija de terceros (diario FDT) viajó con `numeroDocumento` 1 y The Factory respondió con el código 201 «Documento duplicado» (tarea 90428, hallazgo HT-10, caso DOC-22). El usuario solo veía la respuesta cruda de TFHKA, la factura quedaba en error frenando la cola de su diario, y reintentar mandaba el mismo número y volvía a fallar: un rechazo «sin salida clara», que es uno de los puntos que pide la tarea.

La causa del número repetido (cómo se numera la factura hija cuando la compañía digitaliza con pago y TFHKA lleva una sola numeración) espera una decisión de Producto y no se toca en este cambio. Tampoco el tipo de identificación del tercero, que depende de revisar los datos del contacto en staging.

## What Changes

- Cuando `/Emision` responde con el código 201, `tfhka.document.service` reemplaza el mensaje por uno que dice qué número (y serie, si hay) de qué diario chocó, que reintentar manda el mismo número, y qué revisar: si la factura ya se emitió en The Factory y, si no, alinear la secuencia del diario. Se conserva la respuesta original de TFHKA al final.
- El error sigue siendo un `TfhkaBusinessError` con `tfhka_code` 201, así que la clasificación no cambia: la factura queda en `error` y la cola de su diario se detiene hasta que alguien lo resuelva.
- Cualquier otro rechazo de TFHKA sube sin cambios.
- Traducción al español (es_VE) del mensaje.

## Impact

- Specs afectadas: `l10n_ve_invoice_digital` (nuevo requisito: mensaje del rechazo por número duplicado).
- Código: `l10n_ve_invoice_digital/services/tfhka_document_service.py`, `i18n/es_VE.po`.
- La tarea 90428 queda abierta: falta la numeración de la factura hija FDT y el tipo de identificación del tercero.
