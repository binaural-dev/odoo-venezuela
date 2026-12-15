## 1. Vistas

- [x] 1.1 `l10n_ve_invoice/views/account_move.xml`: bloque «Datos de importación» antes de `tax_base_for_international_purchase`, con `declaration_unique_of_customs` e `import_file_number_purchase_international`; se quitan de la columna derecha
- [x] 1.2 `l10n_ve_stock_account/views/account_move_views.xml`: `guide_number` debajo de `invoice_origin` en `header_right_group`, con `invisible="not guide_number"`
- [x] 1.3 `l10n_ve_invoice/i18n/es_VE.po`: «Import Data» → «Datos de importación»
- [x] 1.4 Versiones de los manifests

## 2. Pruebas

- [x] 2.1 `l10n_ve_invoice/tests/test_import_data_block_view.py`: posición y condición del bloque, los campos abren el bloque, termina antes de la base imponible y los campos ya no están a la derecha
- [x] 2.2 `l10n_ve_stock_account/tests/test_guide_number_view.py`: guía debajo del Nro. de Pedido, oculta si está vacía y una sola vez en el formulario

## 3. Spec

- [ ] 3.1 Al mergear: aplicar las specs de cambios sobre `openspec/specs/l10n_ve_invoice/spec.md` y `openspec/specs/l10n_ve_stock_account/spec.md` y archivar el change
