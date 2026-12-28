## Why

Ticket https://binaural.odoo.com/odoo/helpdesk.ticket/17100 (PR 2 del plan de Saúl, tras el #1823). `res.partner._check_vat(self)` de `l10n_ve_contact` pisaba el `_check_vat(self, validation=...)` nativo: al instalar `base_vat`, el `onchange` de `vat` y el `inverse` fallaban con un `TypeError`. Renombrarlo no basta: el `check_vat_ve` nativo exige letra + 9 dígitos y bloquearía guardar a todos los venezolanos. En v20 `base_vat` desaparece y el choque sería permanente.

## What Changes

- `_check_vat` pasa a `_check_vat_ve_digits`; el `onchange` lo llama solo con país Venezuela.
- Override de `_run_vat_checks`: país Venezuela devuelve `(vat, False)`; otro país, `super()`.
- `base_vat` en `depends` (solo v19). Versión 19.0.1.9.5.
- Pruebas: cédula de 8 dígitos se guarda; extranjero con identificador nativo válido se guarda y uno inválido se rechaza con el mensaje nativo; las pruebas de `_check_vat` llaman al nombre nuevo; las pruebas de extranjeros del PR 1 usan identificadores nativos válidos.

## Impact

- **Specs afectadas**: `l10n_ve_contact`.
- **Código**: `models/res_partner.py`, `tests/test_l1on_ve_contact.py`, `__manifest__.py`.
- **Despliegue**: `-u l10n_ve_contact` instala `base_vat`.
- **Pendiente**: evidencia de instalación limpia en el staging de contabilidad.
