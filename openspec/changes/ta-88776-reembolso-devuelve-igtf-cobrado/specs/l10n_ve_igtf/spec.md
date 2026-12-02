## MODIFIED Requirements

### Requirement: Base imponible del IGTF acumulada en la factura

`compute_bi_igtf` de `account.move` DEBE (MUST) mantener por factura: `igtf_top_aply` (tope = `amount_total_signed` por el porcentaje, menos el porcentaje de IGTF de los importes conciliados por pagos sin línea de IGTF), `bi_igtf` (base imponible acumulada de los pagos con IGTF conciliados, limitada a `amount_total_signed`), `alter_bi_igtf` (IGTF acumulado aplicado) y `foreign_bi_igtf` (base convertida a la moneda del documento, limitada a `amount_total`), recorriendo los asientos de pago conciliados y sus conciliaciones parciales -- derivados directamente de `matched_debit_ids`/`matched_credit_ids` sobre las líneas conciliables (no del Many2many computado `reconciled_lines_ids`, que dispara el `Field.write()` completo al escribirse y puede producir `RecursionError` en cadenas de `super()` profundas, ver ticket 14119, PR #1163). El cálculo solo se ejecuta cuando `_igtf_compute_applies()` devuelve verdadero. Por defecto, cuando el residual del documento es distinto de cero o su `payment_state` es `paid`/`in_payment`; en cualquier otro caso los cuatro campos quedan en cero. Los módulos que cubren documentos que ese criterio deja fuera sobrescriben el gancho (`l10n_ve_pos_igtf`: la NC del PdV en `reversed`).

Ese derivado DEBE (MUST) resolverse con `.sudo()` antes de leer las líneas del asiento de pago contraparte: a diferencia de `reconciled_lines_ids` (núcleo), que filtra sus contrapartes con `_filtered_access('read')` antes de devolverlas, `matched_debit_ids`/`matched_credit_ids` no aplica ese mismo filtro -- sin `.sudo()`, este compute ALMACENADO (`store=True`) lanzaría `AccessError` en cuanto el usuario actual no tenga permiso de lectura sobre la contraparte (ej. un pago en OTRA compañía), en vez de simplemente omitir esa línea como hacía el comportamiento anterior.

#### Scenario: Gancho de aplicabilidad

- **WHEN** `compute_bi_igtf` evalúa un documento
- **THEN** consulta `_igtf_compute_applies()`, que por defecto conserva el criterio de residual/`payment_state` de siempre
- **AND** un módulo puede ampliar el criterio sin cambiar el comportamiento contable general
