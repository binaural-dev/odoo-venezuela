## 1. l10n_ve_donation — valor declarado de la recepción de donación

- [x] 1.1 `models/stock_move.py`: campos del valor declarado y de «Sin valor fiable», `_get_value_from_quotation`, `_should_create_account_move`, `_prepare_merge_moves_distinct_fields`, onchange del producto
- [x] 1.2 `models/stock_picking.py`: tipo de soporte y adjuntos, validaciones en `button_validate`
- [x] 1.3 Vista del traslado y reportes (tabla de productos, certificado y recibo)
- [x] 1.4 Traducción a es_VE
- [x] 1.5 Versión del manifest a `19.0.3.0.8`

## 2. Pruebas

- [x] 2.1 `tests/test_donation_declared_value.py` (20): producto sin costo, costo promedio, reemplazo del costo, sin valor, soporte, varios documentos, sin valor fiable (sin asiento, justificación, producto que se compra, recepción mixta), líneas que no se fusionan, backorder, unidad de medida, recepción normal, compañía sin cuentas, propuesta de valor y certificado
- [x] 2.2 Ajuste de las pruebas existentes para documentar las recepciones

## 3. Verificación

- [x] 3.1 `/l10n_ve_donation` completo sobre la rama: 285 pruebas, 0 fallos, cobertura 97 %
- [x] 3.2 En pantalla, sobre el staging de donaciones: 6 flujos (producto sin costo, sin valor, sin soporte, sin valor fiable con justificación, sin valor fiable en producto que se compra, certificado)
- [ ] 3.3 Revisión del código con el revisor contable y el de inventario y costos
- [ ] 3.4 Decisión del revisor del PR sobre los puntos abiertos (ver «Out of scope»)
- [ ] 3.5 Validación de Producto y de Contabilidad

## 4. Spec

- [x] 4.1 REQ-DON-041 a REQ-DON-044 en `openspec/specs/l10n_ve_donation/spec.md` (este change, archivado), a continuación de REQ-DON-040
