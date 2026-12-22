# Fix: la unidad tributaria es global, no de una compañía

## Why

Ticket de helpdesk #15581 (Donarca): las unidades tributarias (`tax.unit`)
quedaban atadas a la compañía que las creó (Pedrera Santa Rosa) y no se
podían cambiar desde la interfaz, porque `company_id` era obligatorio, de
solo lectura y tomaba la compañía activa al crear.

La UT es un valor nacional que publica el SENIAT en Gaceta Oficial y aplica a
todas las compañías por igual. Además, la fecha de gaceta (`available_date`)
ya era única sin distinguir compañía, así que otra compañía tampoco podía
registrar su propia UT para la misma fecha. Los cálculos de retención nunca
filtraron la UT por compañía: el campo solo generaba un vínculo engañoso.

## What Changes

- `l10n_ve_accountant/models/tax_unit.py`: se elimina `company_id` de
  `tax.unit`. La UT queda sin compañía y visible para todas.
- `l10n_ve_accountant/views/tax_unit.xml`: se quita `company_id` del
  formulario.
- `l10n_ve_accountant/migrations/19.0.1.0.55/pre-10-tax_unit_global.py`:
  quita el `NOT NULL` de `tax_unit.company_id` y lo deja en `NULL` en todas
  las filas; al final de la actualización el ORM elimina la columna junto
  con su `ir.model.fields`.
- `l10n_ve_payment_extension/tests/test_tax_unit.py`: `test_10_tax_unit_is_global`
  comprueba que el modelo no tiene `company_id`, que otra compañía ve la UT
  existente y que no puede registrar otra UT con la misma fecha de gaceta.
- Versión de manifest: `l10n_ve_accountant` 19.0.1.0.55.

## Non-goals

- No se cambia la regla de unicidad por fecha de gaceta de
  `l10n_ve_payment_extension` (`_check_unique_tax_unit`): ya era global; esta
  spec la deja explícita.
- No se toca el cálculo de retenciones ni el sustraendo de las tarifas.
- No se agrega una regla de registro (`ir.rule`) por compañía para `tax.unit`.

## Impact

- Specs afectadas:
  - `l10n_ve_accountant`: requisito nuevo «La unidad tributaria es global».
  - `l10n_ve_payment_extension`: se modifica «Unicidad y vigencia de la
    unidad tributaria» para decir que la fecha de gaceta es única entre todas
    las compañías.
- Migración: la compañía de cada UT se pierde. No se revierte: era solo la
  compañía activa al crearla, sin significado de negocio.
