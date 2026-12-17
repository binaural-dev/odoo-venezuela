## 1. l10n_ve_invoice_digital — rechazo por número duplicado

- [x] 1.1 `generate_document_data` reemplaza el mensaje del `TfhkaBusinessError` con código 201 por `_get_duplicate_document_message` (número, serie, diario, qué revisar y respuesta original), conservando el código
- [x] 1.2 Traducción es_VE
- [x] 1.3 Pruebas: mensaje con número y diario, con serie, y otro código que sube sin cambios

## 2. Verificación

- [ ] 2.1 Correr las pruebas de `l10n_ve_invoice_digital` tras el upgrade del módulo
- [ ] 2.2 Staging TFHKA V20: un documento rechazado por duplicado muestra el número y el diario en el error de la factura

## 3. Pendiente (fuera de este cambio)

- [ ] 3.1 Numeración de la factura hija FDT en modo «digitalizar con pago» (decisión de Producto)
- [ ] 3.2 Tipo de identificación del tercero (revisar `vat`/`prefix_vat` del caso DOC-22 en staging)
