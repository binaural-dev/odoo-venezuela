## Why

En el staging de TFHKA V20, la factura hija de terceros (diario FDT) viajó con `numeroDocumento` 1 y The Factory respondió con el código 201 «Documento duplicado» (tarea 90428, hallazgo HT-10, caso DOC-22). El usuario solo veía la respuesta cruda de TFHKA, la factura quedaba en error frenando la cola de su diario, y reintentar mandaba el mismo número y volvía a fallar: un rechazo «sin salida clara», que es uno de los puntos que pide la tarea.

En la validación del consultor, con la compañía en modo «digitalizar con pago», la padre salió con el número 3137 y la hija (diario de terceros) con `numeroDocumento` 3, su correlativo local FDT, y TFHKA la rechazó por duplicada. En ese modo `send_document` envía `invoice.sequence_number`, porque da por hecho que el correlativo de cada diario es el de The Factory; el diario de terceros lleva su propia secuencia (normativa) mientras la imprenta tiene una sola numeración. Reintentar mandaba el mismo 3. Con 3138 (el siguiente al de la padre) TFHKA la aceptó.

Una primera versión hacía que la hija tomara «último de la imprenta + 1». En el staging la aceptó, pero con 180003646: la cuenta demo es compartida con V19 y `/UltimoDocumento` solo filtra por tipo y serie, no por rango. Además, con una cuenta propia la hija tomaría el siguiente número que la próxima factura del diario normal envía como correlativo local (modo con pago), y esa factura chocaría por duplicada. Por eso la hija reserva el siguiente número de la secuencia del diario de su padre.

El tercero del caso viajó con `TipoIdentificacion` «V» y `NumeroIdentificacion` «501234570» siendo un RIF J. El formulario de contactos solo deja dígitos en `vat`, pero una importación o la API pueden guardar la letra ahí («J501234570») con `prefix_vat` en su valor por defecto «V»; el payload quitaba la letra del número y mandaba el prefijo. TFHKA espera en el número solo dígitos y el tipo correcto.

## What Changes

- Cuando `/Emision` responde con el código 201, `tfhka.document.service` reemplaza el mensaje por uno que dice qué número (y serie, si hay) de qué diario chocó, que reintentar manda el mismo número, y qué revisar: si la factura ya se emitió en The Factory y, si no, alinear la secuencia del diario. Se conserva la respuesta original de TFHKA al final.
- El error sigue siendo un `TfhkaBusinessError` con `tfhka_code` 201, así que la clasificación no cambia: la factura queda en `error` y la cola de su diario se detiene hasta que alguien lo resuelva.
- Cualquier otro rechazo de TFHKA sube sin cambios.
- `_parse_partner_identification` (compartido por comprador, sujeto retenido y el bloque `Tercero`): quita la letra de `vat` si coincide con `prefix_vat`; si se contradicen, detiene la digitalización con un error que nombra el contacto; y exige que el número quede solo con dígitos. Las dos reglas aplican a contactos de Venezuela o sin país; el pasaporte (P) viaja completo. Antes el prefijo pisaba la letra sin avisar.
- `send_document` ya enviaba el número reservado en `tfhka_batch_document_number` (lotes) antes que el correlativo local; `binaural_third_party_invoice_digital` (integra-addons) reserva ahí el número de la hija, el siguiente de la secuencia del diario de su padre. Aquí solo cambia el comentario.
- Campo `account.move.tfhka_document_number`: el número que aceptó TFHKA, guardado en `_register_success`. La hija no se renombra (sigue FDT-00003); la descarga del PDF y el número de la factura afectada de NC/ND y retenciones leen `_get_tfhka_document_number()` (ese campo o, si no hay, `sequence_number`).
- Hook `tfhka.digitalization.mixin._tfhka_get_blocking_document()` (por defecto, ninguno): si devuelve un documento, el que espera sigue en `queued` sin enviarse y los de detrás de su diario siguen su curso. El mixin guarda a quién espera, publica una nota por documento esperado, muestra el motivo en la factura y lo lista en el banner («En espera») si alguien tiene que actuar. La hija lo usa para salir después de su padre.
- Hook `account.move._tfhka_get_reserved_documents_since()`: la validación de salto de numeración cuenta los números que tomó un documento de otro diario. En el staging, la 3180 no podía entrar a la cola porque el 3179 lo había tomado la hija.
- Traducción al español (es_VE) de los mensajes y del campo.
- Versión del módulo 20.0.1.0.2, para que Odoo.sh lo actualice (campo nuevo y traducciones).

## Impact

- Specs afectadas: `l10n_ve_invoice_digital` (nuevos requisitos: mensaje del rechazo por número duplicado; tipo y número de identificación del contacto).
- Specs afectadas también: numeración en modo con pago y espera en la cola.
- Código: `l10n_ve_invoice_digital/services/tfhka_document_service.py`, `services/tfhka_service_base.py`, `services/tfhka_retention_service.py`, `models/account_move.py`, `models/tfhka_digitalization_mixin.py`, `views/account_move_view.xml`, `i18n/es_VE.po`, `__manifest__.py`.
- Sin cambio para cualquier otra factura en modo con pago: sin número reservado sigue enviando su correlativo local.
- Contactos de Venezuela o sin país con la letra del RIF en `vat` distinta de su prefijo dejan de digitalizar hasta que se corrijan: antes viajaban con el tipo equivocado. Los de otro país no se validan. Afecta también guías de despacho y retenciones, que usan el mismo parseo.
- integra-addons `binaural_third_party_invoice_digital`: reserva el número de la hija y la hace esperar a su padre, con su nota en el chatter, y pruebas del bloque `Tercero`.
