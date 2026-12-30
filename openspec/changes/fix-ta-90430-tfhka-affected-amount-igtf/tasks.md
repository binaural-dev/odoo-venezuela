## 1. l10n_ve_invoice_digital — monto de la factura afectada

- [x] 1.1 `_get_affected_document_amount` usa el total con IGTF solo si `apply_igtf`; si no, el total de la factura
- [x] 1.2 `test_169` corregida: esperaba el total con el IGTF sugerido en una factura sin IGTF
- [x] 1.3 Pruebas sin y con IGTF cobrado, con el documento en la moneda de la compañía y en otra moneda

## 2. Verificación

- [ ] 2.1 Correr las pruebas de `l10n_ve_invoice_digital` tras el upgrade del módulo
- [ ] 2.2 Staging TFHKA V20: NC y ND de una factura sin IGTF envían `montoFacturaAfectada` igual al total de la factura
