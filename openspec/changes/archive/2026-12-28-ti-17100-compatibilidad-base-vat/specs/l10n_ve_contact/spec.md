## ADDED Requirements

### Requirement: Compatibilidad con la validación nativa del VAT

`l10n_ve_contact` (v19) DEBE (MUST) depender de `base_vat`, y el método nativo `_check_vat(self, validation=...)` NO DEBE (MUST NOT) ser pisado por este módulo: el helper propio de dígitos se llama `_check_vat_ve_digits` y el `onchange` solo lo usa con país Venezuela. `res.partner._run_vat_checks(country, vat, partner_name='', validation='error')` DEBE (MUST) devolver `(vat, False)` sin validar ni reformatear cuando el país es Venezuela, porque el `check_vat_ve` nativo exige una letra más 9 dígitos y bloquearía a los venezolanos, cuyo `vat` lleva solo dígitos; para cualquier otro país DEBE (MUST) delegar en `super()`. Ese override es el contrato estable entre versiones: en v20 el módulo `base_vat` desaparece y su lógica pasa a `base`, sin dependencia nueva.

#### Scenario: Cédula venezolana de 8 dígitos

- **WHEN** se guarda un contacto con país Venezuela, prefijo `V` y `vat` `12345678` con `base_vat` instalado
- **THEN** se guarda sin error y el `vat` no se reformatea

#### Scenario: Identificador extranjero nativo

- **WHEN** se guarda un contacto con país Bélgica y `vat` `BE0477472701`
- **THEN** se guarda; con `BE123` se rechaza con el mensaje nativo de Odoo
