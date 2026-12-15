## ADDED Requirements

### Requirement: Bloque de datos de importación en la factura de proveedor

El formulario de `account.move` DEBE (MUST) mostrar en la columna izquierda (`header_left_group`) un bloque «Datos de importación» (separador `import_data_separator`) justo antes de `tax_base_for_international_purchase` (Base imponible IVA), que empieza con `declaration_unique_of_customs` (Declaración Única de Aduana) y sigue con `import_file_number_purchase_international` (Nro. de Expediente de Importación). El título y los campos DEBEN (MUST) verse solo con `is_purchase_international`; los campos DEBEN (MUST) seguir obligatorios con `is_purchase_international` y no editables con la factura publicada. Esos dos campos NO DEBEN (MUST NOT) aparecer en la columna derecha ni más de una vez en el formulario. Cuando otro módulo agrega campos al bloque, estos dos DEBEN (MUST) seguir abriéndolo y el bloque DEBE (MUST) terminar antes de la base imponible.

#### Scenario: Factura de compra internacional

- **WHEN** se abre una factura de proveedor de un diario con `is_purchase_international`
- **THEN** la columna izquierda muestra el bloque «Datos de importación» antes de la Base imponible IVA, con la Declaración Única de Aduana y el Nro. de Expediente de Importación, obligatorios
- Prueba: `test_block_is_in_left_column_before_tax_base`, `test_block_only_on_international_purchases`

#### Scenario: Factura nacional

- **WHEN** se abre una factura de proveedor de un diario sin `is_purchase_international`
- **THEN** el bloque y sus campos no se ven
- Prueba: `test_block_only_on_international_purchases`

#### Scenario: Campos fuera de la columna derecha

- **WHEN** se abre el formulario de la factura
- **THEN** la Declaración Única de Aduana y el Nro. de Expediente no están en la columna derecha y aparecen una sola vez
- Prueba: `test_customs_fields_left_the_right_column`

#### Scenario: Bloque extendido por otro módulo

- **WHEN** otro módulo agrega campos al bloque (p. ej. Embarque / BL y Contenedor de `binaural_stock_advance`)
- **THEN** la Declaración Única de Aduana y el Nro. de Expediente siguen abriendo el bloque y el bloque termina antes de la Base imponible IVA
- Prueba: `test_block_is_in_left_column_before_tax_base`
