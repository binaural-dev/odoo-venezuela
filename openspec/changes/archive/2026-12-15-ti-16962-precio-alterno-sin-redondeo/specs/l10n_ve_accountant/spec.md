## MODIFIED Requirements

### Requirement: Precio y subtotal en moneda alterna por línea

`foreign_price` se guarda sin redondear (`res.currency._l10n_ve_foreign_price`); «Foreign Product Price» solo fija los decimales que se muestran. `foreign_subtotal` y `foreign_price_total` salen de `account.tax._l10n_ve_foreign_amounts`.

#### Scenario: La precisión «Foreign Product Price» no cambia los montos

- **GIVEN** «Foreign Product Price» en 2 y una factura en Bs de 1.000 unidades a 9.520,00 Bs con tasa 849,564
- **THEN** `foreign_price` guarda 11,205747889… y `foreign_subtotal` es 11.205,75

### Requirement: Débito y crédito alterno por apunte contable

Las líneas `payment_term`/`tax` en la moneda alterna con `amount_currency` distinto de cero usan `amount_currency` como monto alterno.

## ADDED Requirements

### Requirement: Las órdenes de venta y compra con impuesto incluido usan la regla de la factura

Base = precio incluido / (1 + tasa) redondeada; impuesto = precio incluido redondeado − base, en `account.tax._round_base_lines_tax_details` para líneas de orden.

#### Scenario: Orden en USD con IVA 16 % incluido

- **THEN** la orden muestra base 0,36, IVA 0,05 y total 0,41, igual que su factura
