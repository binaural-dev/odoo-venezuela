## 1. l10n_ve_accountant — la tarifa de la factura no cambia con el diario

- [x] 1.1 `models/account_move.py`: `_compute_pricelist_id` conserva la tarifa salvo cambio de cliente o tarifa de compañía no emparentada; `write` marca los cambios de `partner_id`
- [x] 1.2 `tests/test_invoice_price_unit_pricelist.py`: cambio de diario con restricción activa, cambio de cliente (USD→USD y USD→VEF), cliente y luego diario, tarifa de otra compañía
- [x] 1.3 Versión 19.0.1.0.58 en `__manifest__.py`

## 2. Verificación

- [x] 2.1 `TestInvoicePriceUnitPricelist`: 10 pruebas, 0 fallos
- [x] 2.2 Staging (factura S00047, USD): cambio de diario guardado sin error, tarifa USD y precios 640,43 / 143,40 intactos
