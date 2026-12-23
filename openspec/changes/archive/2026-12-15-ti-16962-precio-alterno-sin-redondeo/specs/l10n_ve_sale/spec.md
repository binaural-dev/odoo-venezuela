## MODIFIED Requirements

### Requirement: Precio y subtotal alterno por línea

`foreign_price` se guarda sin redondear y `foreign_subtotal` aplica descuento, cantidad e impuestos con `account.tax._l10n_ve_foreign_amounts`.

#### Scenario: Base alterna de la orden igual a la de su factura con IVA incluido

- **THEN** `foreign_untaxed_total` y `foreign_total_billed` coinciden con la factura
