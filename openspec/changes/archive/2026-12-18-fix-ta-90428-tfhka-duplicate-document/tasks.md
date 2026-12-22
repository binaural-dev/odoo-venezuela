## 1. l10n_ve_invoice_digital — rechazo por número duplicado

- [x] 1.1 `generate_document_data` reemplaza el mensaje del `TfhkaBusinessError` con código 201 por `_get_duplicate_document_message` (número, serie, diario, qué revisar y respuesta original), conservando el código
- [x] 1.2 Traducción es_VE
- [x] 1.3 Pruebas: mensaje con número y diario, con serie, y otro código que sube sin cambios

## 2. l10n_ve_invoice_digital — tipo y número de identificación

- [x] 2.1 `_parse_partner_identification` quita la letra de `vat` si coincide con `prefix_vat`, rechaza si se contradicen y exige solo dígitos salvo en pasaporte
- [x] 2.2 Traducción es_VE
- [x] 2.3 Pruebas: letra igual al prefijo, letra contradictoria, número con letras, solo dígitos, pasaporte, comprador bloqueado; fixture de retención con su prefijo J
- [x] 2.4 integra-addons `binaural_third_party_invoice_digital`: pruebas del bloque `Tercero` (letra igual y contradictoria) y fixture del comprador con prefijo J

## 3. Verificación

- [x] 3.1 Correr las pruebas de `l10n_ve_invoice_digital` y `binaural_third_party_invoice_digital` tras el upgrade (las nuevas pasan; quedan 8 fallas de multimoneda que ya estaban antes de este cambio)
- [x] 3.2 Staging TFHKA V20: un documento rechazado por duplicado muestra el número y el diario en el error de la factura (validado por Anderson, 18/12)
- [x] 3.3 Staging TFHKA V20: corregir el contacto del tercero del caso DOC-22 (prefijo J, solo dígitos) y redigitalizar (RIF J/V validado por Anderson, 18/12)

## 4. Numeración de la factura hija en modo con pago

- [x] 4.1 `send_document` envía el número reservado (`tfhka_batch_document_number`) antes que el correlativo local; se retira el hook `_use_printer_numbering` («último de la imprenta + 1»), que en el staging tomó un número de V19 y en producción chocaría con el diario normal
- [x] 4.2 Campo `tfhka_document_number` guardado en `_register_success`; `_get_tfhka_document_number` en descarga del PDF, NC/ND y retenciones; visible en la factura
- [x] 4.3 Hook de espera (hoy `_tfhka_get_blocking_document`) en los dos crons de la cola
- [x] 4.4 Versión 20.0.1.0.2 y traducciones es_VE
- [x] 4.5 Pruebas: local en modo con pago, número reservado, número guardado sin renombrar, respaldo en `sequence_number`, NC con el número de la imprenta, documento en espera en ambos crons
- [x] 4.6 integra-addons: la hija reserva el siguiente número del diario de su padre y espera a su padre, nota de espera una sola vez, pruebas
- [x] 4.7 Staging: padre e hija en modo con pago; la hija sale con el número de la padre + 1 sin intervención manual (validado por Anderson, 18/12)
- [x] 4.8 Con la padre en error, la hija queda en cola con la nota de espera y sale después de corregir y reintentar la padre. No se probó en staging: lo cubren las pruebas `test_waiting_document_does_not_halt_its_journal` (este módulo, el hook en los dos crons) y `test_child_queued_first_waits_for_parent` (integra-addons, la hija entra antes a la cola, la padre falla, se reintenta y salen en orden)

## 5. Revisión del PR #1798 (22/12)

- [x] 5.1 Letra y dígitos se validan solo a contactos de Venezuela o sin país; el pasaporte viaja completo (`P1234567`)
- [x] 5.2 `_tfhka_get_blocking_document` reemplaza a `_tfhka_is_ready_to_process`: el que espera no detiene su diario; aviso en la factura, el chatter y el banner
- [x] 5.3 `tfhka_document_number` se vacía con `is_digitalized` y se rellena en los documentos anteriores (`migrations/20.0.1.0.2`)
- [x] 5.4 Pruebas de los puntos anteriores, en los dos crons
- [ ] 5.5 Staging: la hija espera a una padre sin pagar, con su aviso en el banner, y las demás hijas salen
- [x] 5.6 Validación del consultor (22/12): el número reservado por la hija no es un salto de numeración para la factura siguiente (`_tfhka_get_reserved_documents_since`); un lote exige que la hija ya se haya digitalizado, porque numera corrido y tomaría su número, y rechaza a la hija que ya tiene uno reservado
- [ ] 5.7 Staging: la factura que sigue a la hija entra a la cola sin renumerar
