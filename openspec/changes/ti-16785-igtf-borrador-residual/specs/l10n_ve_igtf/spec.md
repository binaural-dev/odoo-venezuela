## MODIFIED Requirements

### Requirement: Bloque IGTF en el resumen de impuestos

`_get_tax_totals_summary` de `account.tax` DEBE (MUST) agregar al resumen la clave `igtf` con: `apply_igtf` (verdadero solo cuando `bi_igtf > 0`), `igtf_show` (verdadero cuando el importe es solo sugerido), el nombre con el porcentaje, y la base y el monto del IGTF en moneda del documento y de la compañía con sus formatos; cuando `bi_igtf` es cero la base usada es el total del documento, de modo que el bloque reporta un IGTF sugerido en lugar de cero. En la raíz del resumen (no dentro de `igtf`) DEBE (MUST) agregar `amount_total_igtf` / `foreign_amount_total_igtf` con sus versiones formateadas. Para `out_invoice` agrega además el bloque `igtf_free_form` con el IGTF calculado sobre el total de la factura y el flag `show_igtf_suggested_account_move` de la compañía, que se expone como dato del bloque y no condiciona su creación. Cuando el documento está en borrador, DEBE (MUST) calcular el total y el total con signo desde sus líneas contables y usar `bi_igtf = 0`, `foreign_bi_igtf = 0` y `payment_state = not_paid`, SIN leer los campos almacenados `bi_igtf`, `payment_state`, `amount_total` ni `amount_total_signed`: `_compute_amount` lee `tax_totals` en borrador, y leerlos desde aquí reentra su cálculo con `tax_totals` protegido y deja el residual en 0.

#### Scenario: Factura con IGTF aplicado

- **WHEN** una factura tiene `bi_igtf` mayor que cero
- **THEN** `tax_totals['igtf']` reporta `apply_igtf` verdadero con la base real acumulada y el monto del impuesto

#### Scenario: Factura de venta sin pagos

- **WHEN** la factura de cliente no tiene IGTF aplicado
- **THEN** `tax_totals['igtf']` reporta `apply_igtf` falso con la base igual al total de la factura y el bloque `igtf_free_form` sugiere el IGTF sobre ese total

El widget `TaxVesTotalsField` (`static/src/components/tax_totals.xml`, usado cuando el documento se opera en moneda de la compañía) DEBE (MUST) renderizar en la fila "IGTF(sugerido)" el monto `totals.igtf.foreign_igtf_amount` (el porcentaje ya aplicado sobre la base), nunca `totals.igtf.foreign_igtf_base_amount` (la base/total del documento) -- ambas claves conviven en el mismo dict y son fáciles de confundir al extender la plantilla.

#### Scenario: IGTF sugerido en la vista de moneda de la compañía

- **WHEN** se muestra el bloque de totales de una factura en moneda de la compañía con `igtf_show` verdadero
- **THEN** la fila "IGTF(sugerido)" muestra el 3% de la base (`foreign_igtf_amount`), no el total de la factura (`foreign_igtf_base_amount`)

#### Scenario: Borrador en divisa al que se le escribe una línea

- **WHEN** a un borrador de factura en USD se le escribe una línea (por ejemplo desde un botón)
- **THEN** su `amount_residual` es el total de la factura y su `payment_state` es `not_paid`, no «Pagado» con residual 0
