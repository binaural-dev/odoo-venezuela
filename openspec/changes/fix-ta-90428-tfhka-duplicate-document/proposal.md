## Why

En el staging de TFHKA V20, la factura hija de terceros (diario FDT) viajó con `numeroDocumento` 1 y The Factory respondió con el código 201 «Documento duplicado» (tarea 90428, hallazgo HT-10, caso DOC-22). El usuario solo veía la respuesta cruda de TFHKA, la factura quedaba en error frenando la cola de su diario, y reintentar mandaba el mismo número y volvía a fallar: un rechazo «sin salida clara», que es uno de los puntos que pide la tarea.

La numeración de la factura hija no cambia: el consultor confirmó que la hija debe llevar el número siguiente al de la padre (FDT-00001 → FDT-00002) por la normativa de facturación a terceros, y que quedó en cola porque la padre falló.

El tercero del caso viajó con `TipoIdentificacion` «V» y `NumeroIdentificacion` «501234570» siendo un RIF J. El formulario de contactos solo deja dígitos en `vat`, pero una importación o la API pueden guardar la letra ahí («J501234570») con `prefix_vat` en su valor por defecto «V»; el payload quitaba la letra del número y mandaba el prefijo. TFHKA espera en el número solo dígitos y el tipo correcto.

## What Changes

- Cuando `/Emision` responde con el código 201, `tfhka.document.service` reemplaza el mensaje por uno que dice qué número (y serie, si hay) de qué diario chocó, que reintentar manda el mismo número, y qué revisar: si la factura ya se emitió en The Factory y, si no, alinear la secuencia del diario. Se conserva la respuesta original de TFHKA al final.
- El error sigue siendo un `TfhkaBusinessError` con `tfhka_code` 201, así que la clasificación no cambia: la factura queda en `error` y la cola de su diario se detiene hasta que alguien lo resuelva.
- Cualquier otro rechazo de TFHKA sube sin cambios.
- `_parse_partner_identification` (compartido por comprador, sujeto retenido y el bloque `Tercero`): quita la letra de `vat` si coincide con `prefix_vat`; si se contradicen, detiene la digitalización con un error que nombra el contacto; salvo en pasaporte (P), exige que el número quede solo con dígitos. Antes el prefijo pisaba la letra sin avisar.
- Traducción al español (es_VE) del mensaje.

## Impact

- Specs afectadas: `l10n_ve_invoice_digital` (nuevos requisitos: mensaje del rechazo por número duplicado; tipo y número de identificación del contacto).
- Código: `l10n_ve_invoice_digital/services/tfhka_document_service.py`, `services/tfhka_service_base.py`, `i18n/es_VE.po`.
- Contactos con la letra del RIF en `vat` distinta de su prefijo dejan de digitalizar hasta que se corrijan: antes viajaban con el tipo equivocado. Afecta también guías de despacho y retenciones, que usan el mismo parseo.
- integra-addons `binaural_third_party_invoice_digital`: solo pruebas (el bloque `Tercero` ya usa el parseo compartido).
