## MODIFIED Requirements

### Requirement: Totales de factura en moneda alterna

Las facturas DEBEN (MUST) exponer `foreign_total_billed`, `foreign_untaxed_total` y `foreign_taxable_income` calculados desde las claves `total_amount_foreign_currency` / `base_amount_foreign_currency` de `tax_totals`; cuando la factura está en una tercera moneda, `foreign_total_billed` y `foreign_untaxed_total` se obtienen convirtiendo `amount_total` / `amount_untaxed` a la moneda alterna a la fecha de factura. Los asientos que no son factura (pagos, cierres del PdV, asientos diversos) DEBEN (MUST) exponer `foreign_total_billed` como la suma de `foreign_debit` de sus líneas, el mismo criterio con el que Odoo calcula `amount_total` de un asiento, y recalcularlo cuando cambian esas líneas. (Antes: solo se calculaba para facturas y los demás asientos quedaban en 0, y la columna «Total USD» de la lista de asientos salía en 0,00.)

#### Scenario: Factura en moneda de la compañía

- **WHEN** una factura publicada está en la moneda de la compañía
- **THEN** `foreign_total_billed` es el `total_amount_foreign_currency` del resumen de impuestos

#### Scenario: Factura en tercera moneda

- **WHEN** la factura está en una moneda que no es la de la compañía ni la alterna
- **THEN** `foreign_total_billed` es la conversión de `amount_total` a la moneda alterna

#### Scenario: Asiento que no es factura

- **WHEN** un asiento de 4.000 Bs a tasa 40 (pago, cierre del PdV o asiento manual) tiene líneas con 100,00 USD en el debe
- **THEN** `foreign_total_billed` es 100,00, el equivalente en moneda alterna de su total en Bs

#### Scenario: Se editan las líneas del asiento

- **WHEN** se editan las líneas de ese asiento a 8.000 Bs
- **THEN** `foreign_total_billed` se recalcula a 200,00

#### Scenario: Asientos existentes

- **WHEN** se actualiza el módulo a 19.0.1.0.54
- **THEN** la migración llena `foreign_total_billed` de los asientos `entry` que lo tenían en 0 con la suma de `foreign_debit` de sus líneas, sin tocar facturas ni asientos que ya tenían valor
