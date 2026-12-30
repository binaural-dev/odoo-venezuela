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

### Requirement: El total en moneda de la compañía es la suma de sus montos

El total de una orden y de una factura en moneda extranjera en moneda de la compañía DEBE (MUST) ser la suma de las bases convertidas a la tasa más el impuesto calculado sobre esas bases, redondeado según `tax_calculation_rounding_method`. NO se exige que coincida con el total en moneda extranjera multiplicado por la tasa, y NO DEBE (MUST NOT) ajustarse ningún monto para forzar esa coincidencia.

#### Scenario: Total en divisa por la tasa

- **WHEN** una factura en USD tiene las líneas 3 × 33,33 y 1,5 × 7,77, IVA 16 % no incluido, redondeo por línea y tasa 950,0484
- **THEN** la base es 106.072,90 Bs, el IVA 16.971,66 Bs y el total 123.044,56 Bs, igual en la orden, la factura y el asiento
- **AND** el total en USD (129,52) por la tasa da 123.050,27 Bs: los 5,71 Bs vienen de redondear el IVA en USD (17,864 a 17,87) y no son un error

### Requirement: Impuesto fijo igual en la orden y en su factura

El impuesto fijo en moneda de la compañía de una orden en otra moneda DEBE (MUST) salir de la cantidad por el monto fijo, igual que el apunte de la factura. NO DEBE (MUST NOT) obtenerse convirtiendo el monto ya redondeado en la moneda del documento. El asiento DEBE (MUST) seguir aplicando `account.move._l10n_ve_keep_fixed_tax_amounts` en `_sync_tax_lines`.

#### Scenario: Orden en USD con impuesto fijo

- **WHEN** una orden en USD de 7 unidades con un impuesto fijo de 100 Bs se factura a la tasa 950,0484, con redondeo por línea o global
- **THEN** la orden y la factura muestran 700,00 Bs de impuesto fijo, y no 703,04 (`test_order_company_amounts_match_invoice_with_cents`)

#### Scenario: Editar un borrador

- **WHEN** se edita una factura en borrador en otra moneda con un impuesto fijo
- **THEN** el apunte conserva el monto exacto en moneda de la compañía (`test_draft_edit_keeps_exact_amount`)
