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
- [ ] 3.2 Staging TFHKA V20: un documento rechazado por duplicado muestra el número y el diario en el error de la factura
- [ ] 3.3 Staging TFHKA V20: corregir el contacto del tercero del caso DOC-22 (prefijo J, solo dígitos) y redigitalizar

## 4. Numeración de la factura hija en modo con pago

- [x] 4.1 `send_document` envía el número reservado (`tfhka_batch_document_number`) antes que el correlativo local; se retira el hook `_use_printer_numbering` («último de la imprenta + 1»), que en el staging tomó un número de V19 y en producción chocaría con el diario normal
- [x] 4.2 Campo `tfhka_document_number` guardado en `_register_success`; `_get_tfhka_document_number` en descarga del PDF, NC/ND y retenciones; visible en la factura
- [x] 4.3 Hook `_tfhka_is_ready_to_process` en los dos crons de la cola
- [x] 4.4 Versión 20.0.1.0.2 y traducciones es_VE
- [x] 4.5 Pruebas: local en modo con pago, número reservado, número guardado sin renombrar, respaldo en `sequence_number`, NC con el número de la imprenta, documento en espera en ambos crons
- [x] 4.6 integra-addons: la hija reserva el siguiente número del diario de su padre y espera a su padre, nota de espera una sola vez, pruebas
- [ ] 4.7 Staging: padre e hija en modo con pago; la hija sale con el número de la padre + 1 sin intervención manual
- [ ] 4.8 Staging: con la padre en error, la hija queda en cola con la nota de espera y sale después de corregir y reintentar la padre
