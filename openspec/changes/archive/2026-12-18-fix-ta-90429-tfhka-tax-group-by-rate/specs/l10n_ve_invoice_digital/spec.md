## MODIFIED Requirements

### Requirement: Conjunto cerrado de grupos y alícuotas de impuesto admitidos

La construcción de los subtotales de impuestos (`impuestosSubtotal`) y de los ítems DEBE (MUST) traducir cada impuesto a TFHKA por su alícuota, no por el nombre del grupo, que depende del idioma y de cada cliente. Las alícuotas aceptadas son `0.0` → código `E`, `8.0` → `R`, `16.0` → `G` y `31.0` → `A`, y la alícuota enviada es la del propio impuesto (`0.0`, `8.0`, `16.0`, `31.0`).

La alícuota de un grupo de `tax_totals` DEBE (MUST) leerse de sus impuestos (`involved_tax_ids`) cuando todos son porcentuales y tienen la misma alícuota. Solo si el grupo no trae sus impuestos, o estos tienen alícuotas distintas, DEBE (MUST) usarse como respaldo el nombre del plan en español: `Exento` e `IVA 0%` → `0.0`, `IVA 8%` → `8.0`, `IVA 16%` → `16.0` e `IVA 31%` → `31.0`. Un grupo es exento cuando su código es `E`, y esa misma regla separa `montoExentoTotal` de `montoGravadoTotal` en los totales y calcula `montoExento` de la factura afectada en la retención.

Cualquier grupo de impuesto o alícuota fuera de ese conjunto DEBE (MUST) interrumpir la digitalización con un error de datos antes de llamar a la API. El IGTF se envía con código `IGTF` y su alícuota se busca por el nombre que le da `l10n_ve_igtf` (`3.0 %`), con `3.0` como valor por defecto.

#### Scenario: Grupos con el nombre del plan en inglés

- **WHEN** se digitaliza una factura con un grupo «VAT 8%» (impuesto al 8 %) y un grupo «VAT 0%» (impuesto al 0 %)
- **THEN** los subtotales viajan con códigos `R` y `E` y alícuotas `8.0` y `0.0`
- **AND** la base del grupo «VAT 0%» se suma a `montoExentoTotal` y no a `montoGravadoTotal`

#### Scenario: Grupo renombrado por el cliente

- **WHEN** el grupo de un impuesto al 16 % se llama «Impuesto general», o se llama «Exento» pero su impuesto es al 16 %
- **THEN** se envía con código `G`, por la alícuota de su impuesto

#### Scenario: Factura con IVA 16% y renglón exento

- **WHEN** se digitaliza una factura con grupos `IVA 16%` y `Exento`
- **THEN** los subtotales viajan con códigos `G` y `E` y alícuotas `16.0` y `0.0`

#### Scenario: Grupo sin impuestos reconocibles

- **WHEN** un grupo tiene impuestos de alícuotas distintas y su nombre no está entre los del respaldo, o su alícuota no es 0, 8, 16 ni 31
- **THEN** la construcción de los subtotales falla con un error de datos y el documento no se emite

#### Scenario: Monto exento de la factura afectada en la retención

- **WHEN** la factura de proveedor retenida tiene un grupo «VAT 0%» con un impuesto al 0 %
- **THEN** su base se reporta en `montoExento` de la retención

#### Scenario: Ítem con alícuota no mapeada

- **WHEN** una línea de la factura tiene un impuesto con alícuota distinta de 0, 8, 16 o 31
- **THEN** el detalle del ítem no se puede construir y la digitalización se interrumpe
