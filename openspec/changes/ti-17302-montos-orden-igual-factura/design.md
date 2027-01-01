# Análisis

## Orden contra factura

El núcleo calcula el impuesto de la orden sobre la divisa y lo convierte; la factura lo calculaba sobre la base ya convertida, con un ajuste que solo corría en facturas. La regla se movió a `account.tax` para que venta, compra y factura usen la misma.

## Total en divisa por la tasa

No es un criterio de validación. El total en moneda de la compañía suma montos convertidos y redondeados; el total en divisa trae sus propios redondeos. El artículo 25 de la Ley del IVA pide convertir la base imponible y calcular el impuesto sobre ella (texto consultado: 2005; no se confirmó si reformas posteriores lo cambiaron). Sí es obligatorio que orden, factura y asiento coincidan.

## Al resolver conflictos en el cálculo de impuestos

Este cambio reemplaza un bloque grande de `_sync_tax_lines`. Al fusionarlo con el impuesto fijo (ticket 17379) es fácil borrar con él la llamada a `_l10n_ve_keep_fixed_tax_amounts`, que queda definida y sin uso. Lo detecta `test_draft_edit_keeps_exact_amount`: correr `--test-tags=l10n_ve_fixed_tax_currency` después de cada fusión que toque estos archivos.
