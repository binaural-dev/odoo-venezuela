## 1. l10n_ve_invoice_digital — impuesto por alícuota

- [x] 1.1 `tfhka.service.base`: `_get_tax_group_rate`, `_get_tax_group_tfhka_code` y `_is_exempt_tax_group`, con la alícuota de `involved_tax_ids` y el nombre en español como respaldo
- [x] 1.2 `_prepare_tax_subtotals` y `_build_amounts` usan esa resolución; se retiran `TFHKA_TAX_CODE`, `EXEMPT_TAX_GROUPS` y las entradas de IVA de `TFHKA_TAX_RATE` (queda `TFHKA_IGTF_RATE`)
- [x] 1.3 `tfhka.retention.service._get_exempt_amount` usa `_is_exempt_tax_group`
- [x] 1.4 Pruebas: factura con grupos «VAT 0%» y «VAT 8%» (subtotales y totales), grupo renombrado, grupo sin impuestos, grupo con alícuotas mezcladas y monto exento de la retención

## 2. Verificación

- [x] 2.1 Correr las pruebas de `l10n_ve_invoice_digital` tras el upgrade del módulo (pasan las de este cambio; quedan 8 fallas de multimoneda, test_171 y otras, que ya estaban antes)
- [x] 2.2 Staging TFHKA V20: una factura con grupos «VAT 0%»/«VAT 8%» se digitaliza sin renombrarlos (validado por Anderson el 18/12, factura 00-00003135)
