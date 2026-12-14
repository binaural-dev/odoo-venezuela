# Fix: la migración de la UT global no corría en la línea 19.0

## Why

Ticket de helpdesk #15581. El cambio de la UT global (#1633) se hizo en
`maintenance-19.0` con `l10n_ve_accountant` en 19.0.1.0.55 y la migración en
`migrations/19.0.1.0.55/`. Al pasar a `19.0` (#1731), el manifest se quedó en
19.0.1.1.3, la versión que ya tenían instalada las bases de la línea 19.0.

Con eso, en las bases que toman `19.0.4.7.1-alpha.15`:

- `l10n_ve_accountant` no se actualiza, porque su versión no cambió, y la
  vista del formulario de la UT en la base sigue teniendo `company_id`.
- La migración no corre ni forzando `-u`, porque su carpeta (19.0.1.0.55) es
  menor que la versión instalada.
- Al cargar `l10n_ve_payment_extension`, Odoo valida su vista heredada de la
  UT contra esa vista vieja y la base no arranca:
  `El campo "company_id" no existe en el modelo "tax.unit"` (visto en el
  staging de Contiflex el 2026-12-08).

## What Changes

- `l10n_ve_accountant` sube a 19.0.1.1.4.
- La migración pasa de `migrations/19.0.1.0.55/` a
  `migrations/19.0.1.1.4/pre-10-tax_unit_global.py`, sin cambios de lógica.
  Ya revisaba si la columna existe, así que en una base que la corrió desde
  `maintenance-19.0` no hace nada.

## Non-goals

- No se toca `maintenance-19.0`: allí la migración ya está en 19.0.1.0.55,
  que es mayor que lo instalado en esa línea.
- No cambia el modelo, las vistas ni las pruebas del change
  `2026-12-07-ti-15581-unidad-tributaria-global`.

## Impact

- Spec `l10n_ve_accountant`: «La unidad tributaria es global» indica la
  versión de la migración en cada línea y que debe ser mayor que la
  instalada.
