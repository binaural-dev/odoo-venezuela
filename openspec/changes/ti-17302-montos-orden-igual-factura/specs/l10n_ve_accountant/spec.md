## ADDED Requirements

### Requirement: La orden y su factura calculan los montos con la misma regla

Las líneas de documento (orden de venta, orden de compra y factura) DEBEN (MUST) calcular los montos en moneda de la compañía desde la base redondeada en la moneda del documento convertida con la tasa de la factura, y el impuesto sobre esa base convertida (`account.tax._apply_tax_on_company_base`). El resumen en moneda alterna de una orden y de una factura sin guardar DEBE (MUST) coincidir con el de la factura publicada.

#### Scenario: Orden facturada

- **WHEN** una orden en VEF, USD o EUR se factura, con IVA incluido o excluido y redondeo por línea o global
- **THEN** la base, el IVA y el total en moneda de la compañía y alterna de la orden coinciden con los de su factura (`test_11` y `test_14` de `l10n_ve_sale`)

#### Scenario: Factura sin guardar

- **WHEN** se edita una factura en el formulario sin guardarla
- **THEN** `tax_totals` muestra los mismos montos alternos que tendrá al guardarse (`test_13`)

### Requirement: Impuesto alterno que redondea a cero

En una factura en la moneda alterna, el apunte de impuesto DEBE (MUST) llevar en moneda alterna su propio `amount_currency`. En las demás monedas, con redondeo por línea, cuando el cálculo alterno de un apunte de impuesto da cero, se toma la conversión del impuesto en moneda de la compañía; `tax_totals` DEBE (MUST) mostrar el mismo valor.

#### Scenario: Factura en USD con impuesto de céntimos

- **WHEN** el IVA de una factura en USD redondea a 0,00 USD y su equivalente en VEF no es cero
- **THEN** el apunte de impuesto registra 0,00 en moneda alterna (`test_14`)
