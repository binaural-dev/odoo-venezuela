# Tasks

## 1. Implementación

- [x] 1.1 Quitar `company_id` del modelo `tax.unit` y de su formulario
- [x] 1.2 Migración 19.0.1.0.55 (`pre-10-tax_unit_global.py`): quitar el
      `NOT NULL` y dejar `company_id` en `NULL`
- [x] 1.3 Subir `l10n_ve_accountant` a 19.0.1.0.55

## 2. Pruebas

- [x] 2.1 `test_10_tax_unit_is_global`: sin `company_id`, otra compañía ve la
      UT y no puede crear otra con la misma fecha de gaceta

## 3. OpenSpec

- [x] 3.1 Crear el change con el delta sobre `l10n_ve_accountant` y
      `l10n_ve_payment_extension`
- [x] 3.2 Archivarlo y aplicar el delta a las specs de ambos módulos
