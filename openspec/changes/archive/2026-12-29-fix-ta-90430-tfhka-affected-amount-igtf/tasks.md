## 1. l10n_ve_invoice_digital — monto de la factura afectada

- [x] 1.1 `_get_affected_document_amount` usa el total con IGTF solo si `apply_igtf`; si no, el total de la factura
- [x] 1.2 `test_169` corregida: esperaba el total con el IGTF sugerido en una factura sin IGTF
- [x] 1.3 Pruebas sin y con IGTF cobrado, con el documento en la moneda de la compañía y en otra moneda
- [x] 1.3b Pruebas con documentos reales (ticket 17363): factura en bolívares sin cobrar y cobrada en bolívares, factura en USD y factura con IGTF cobrado; NC total, NC parcial y ND
- [x] 1.4 Versión `19.0.1.4.22`

## 2. Verificación

- [ ] 2.1 Suite del módulo antes y después
- [ ] 2.2 Pre-commit con la configuración de GitHub
