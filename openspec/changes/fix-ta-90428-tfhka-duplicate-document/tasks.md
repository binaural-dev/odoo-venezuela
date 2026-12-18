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

- [ ] 3.1 Correr las pruebas de `l10n_ve_invoice_digital` y `binaural_third_party_invoice_digital` tras el upgrade
- [ ] 3.2 Staging TFHKA V20: un documento rechazado por duplicado muestra el número y el diario en el error de la factura
- [ ] 3.3 Staging TFHKA V20: corregir el contacto del tercero del caso DOC-22 (prefijo J, solo dígitos) y redigitalizar

## 4. Sin cambio

- [x] 4.1 Numeración de la factura hija FDT: el consultor confirmó que la hija debe ser el número siguiente a la padre (FDT-00001 → FDT-00002) por normativa de facturación a terceros; la hija quedó en cola porque la padre falló, que es el comportamiento esperado de la cola por diario
