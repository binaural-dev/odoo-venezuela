## MODIFIED Requirements

### Requirement: Base imponible del IGTF acumulada en la factura

`compute_bi_igtf` de `account.move` DEBE (MUST) mantener por factura: `igtf_top_aply` (tope = `amount_total_signed` por el porcentaje, menos el porcentaje de IGTF de los importes conciliados por pagos sin línea de IGTF), `bi_igtf` (base imponible acumulada de los pagos con IGTF conciliados, limitada a `amount_total_signed`), `alter_bi_igtf` (IGTF acumulado aplicado) y `foreign_bi_igtf` (base convertida a la moneda del documento, limitada a `amount_total`), recorriendo los asientos de pago conciliados y sus conciliaciones parciales -- derivados directamente de `matched_debit_ids`/`matched_credit_ids` sobre las líneas conciliables (no del Many2many computado `reconciled_lines_ids`, que dispara el `Field.write()` completo al escribirse y puede producir `RecursionError` en cadenas de `super()` profundas, ver ticket 14119, PR #1163). El cálculo solo se ejecuta cuando `_igtf_compute_applies()` devuelve verdadero. Por defecto, cuando el residual del documento es distinto de cero o su `payment_state` es `paid`/`in_payment`; en cualquier otro caso los cuatro campos quedan en cero. Los módulos que cubren documentos que ese criterio deja fuera sobrescriben el gancho (`l10n_ve_pos_igtf`: la NC del PdV en `reversed`).

Ese derivado DEBE (MUST) resolverse con `.sudo()` antes de leer las líneas del asiento de pago contraparte: a diferencia de `reconciled_lines_ids` (núcleo), que filtra sus contrapartes con `_filtered_access('read')` antes de devolverlas, `matched_debit_ids`/`matched_credit_ids` no aplica ese mismo filtro -- sin `.sudo()`, este compute ALMACENADO (`store=True`) lanzaría `AccessError` en cuanto el usuario actual no tenga permiso de lectura sobre la contraparte (ej. un pago en OTRA compañía), en vez de simplemente omitir esa línea como hacía el comportamiento anterior.

#### Scenario: Gancho de aplicabilidad

- **WHEN** `compute_bi_igtf` evalúa un documento
- **THEN** consulta `_igtf_compute_applies()`, que por defecto conserva el criterio de residual/`payment_state` de siempre
- **AND** un módulo puede ampliar el criterio sin cambiar el comportamiento contable general

#### Scenario: Factura pagada con IGTF

- **WHEN** una factura tiene un pago conciliado cuyo asiento contiene línea de IGTF
- **THEN** `bi_igtf` acumula la base del pago, `alter_bi_igtf` acumula el IGTF y ninguno supera los topes de la factura

#### Scenario: Pago sin IGTF

- **WHEN** el pago conciliado no tiene línea de IGTF
- **THEN** el tope `igtf_top_aply` se reduce en el porcentaje de IGTF del importe conciliado por ese pago

#### Scenario: Documento sin residual y sin pagos

- **WHEN** el documento tiene residual cero y su `payment_state` no es `paid` ni `in_payment`
- **THEN** `igtf_top_aply`, `bi_igtf`, `alter_bi_igtf` y `foreign_bi_igtf` quedan en cero

#### Scenario: Pago conciliado en una compañía sin acceso de lectura para el usuario actual

- **GIVEN** una factura conciliada contra un pago cuyo asiento vive en una compañía a la que el usuario actual no tiene acceso de lectura
- **WHEN** se recomputa `compute_bi_igtf` para esa factura
- **THEN** el cálculo se completa sin `AccessError`, incluyendo ese pago en la base imponible

**Decisión sobre bases ya instaladas (sin recompute retroactivo):** cuando la fórmula de este compute cambió (PR #1163, del derivado por `reconciled_lines_ids` al de `matched_debit_ids`/`matched_credit_ids`), NO se agregó ningún script de migración para forzar el recálculo de los 4 campos en facturas ya cerradas de bases existentes -- decisión CONFIRMADA con el responsable del ticket. Los 4 campos son `@api.depends('amount_residual')`, así que cualquier factura que vuelva a tocarse (nueva conciliación, romper una existente) recomputa sola con la fórmula nueva; una factura cerrada que nadie vuelve a tocar conserva su base imponible tal como quedó reportada en su momento -- alterar en silencio la base imponible de un período fiscal ya declarado sería peor que la inconsistencia entre facturas viejas y nuevas en la misma base.

El propio compute también lee `rec.payment_state` en su guard (`if abs(rec.amount_residual) > 0 or rec.payment_state in ['paid','in_payment']`), campo que NO está en el `@api.depends` -- estructuralmente, un cambio de `payment_state` sin un cambio acompañante de `amount_residual` no dispara el recompute por sí solo. Investigado (`l10n_ve_exchange_difference`, Requirement "Corrección de `payment_state`...") si esto era explotable en la práctica -- vía el único caso real donde `payment_state` se corrige DESPUÉS de que el núcleo lo calculó mal (factura cerrada por anticipo + NC de diferencial, sin pago real de por medio) -- y NO lo es, por dos razones independientes: (1) el acceso a un campo marcado "por computar" en Odoo siempre dispara su cómputo completo de forma síncrona antes de devolver el valor, así que no hay forma de leer un `payment_state` a medio corregir vía la API de campos; y (2) en ese mismo escenario (cero pagos reales en todo el historial de conciliación), la fórmula de este compute tampoco encuentra ningún pago real del cual sacar base imponible, así que da 0 de todas formas, con o sin `payment_state` corregido -- no hay base real que una lectura obsoleta pudiera perder. Confirmado con test (`test_invoice_closed_by_advance_cross_and_note_does_not_end_up_reversed`, `l10n_ve_exchange_difference`). La ausencia de `payment_state` en el `@api.depends` sigue siendo una simplificación de la decisión de arriba, no una garantía separada -- pero no hay hoy un escenario conocido donde importe.
