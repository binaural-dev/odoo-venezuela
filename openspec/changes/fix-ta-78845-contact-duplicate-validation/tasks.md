## 1. Validaciones apagadas y mensajes

- [x] 1.1 Con ambas validaciones apagadas, `check_duplicate_vat` y `check_duplicate_email` no hacen nada (sin `ValidationError` vacio) (`l10n_ve_contact/models/res_partner.py`)

## 2. NIF con valores finales

- [x] 2.1 Validar el NIF despues de `super()` en `create` y `write` con `record.prefix_vat` y `record.vat` (`l10n_ve_contact/models/res_partner.py`)

## 3. Contactos hijos (falsos duplicados)

- [x] 3.1 En `create` y `write`, validar solo entidades comerciales (`commercial_partner_id == partner`) (`l10n_ve_contact/models/res_partner.py`)
- [x] 3.2 En `check_duplicate_vat`, descartar de los resultados de la busqueda a los contactos hijos (`l10n_ve_contact/models/res_partner.py`)
- [x] 3.3 Tests: dos hijos de empresa J (por compania y general), primer hijo de padre V, cambio de VAT de padre con dos hijos, y entidad con hijos que sigue detectandose como duplicada (`l10n_ve_contact/tests/test_l1on_ve_contact.py`)

## 3b. Contactos que pasan a ser entidad comercial

- [x] 3b.1 En `write`, validar tambien cuando el envio trae `parent_id` o `is_company`, solo para las entidades comerciales resultantes (`l10n_ve_contact/models/res_partner.py`)
- [x] 3b.2 Tests: separar hijo del padre, hijo a empresa, separar con validaciones apagadas, mover hijo entre padres, direccion de entrega de empresa y persona V con hijos que sigue detectandose (`l10n_ve_contact/tests/test_l1on_ve_contact.py`)
- [x] 3b.3 Numeros de documento ficticios en tests y spec (`l10n_ve_contact/tests/test_l1on_ve_contact.py`, `openspec/changes/fix-ta-78845-contact-duplicate-validation/`)

## 4. Correo y consulta al CNE

- [x] 4.1 En `create`, no saltar la validacion del correo cuando la consulta al CNE falla (quitar el `continue`) (`l10n_ve_contact/models/res_partner.py`)
- [x] 4.2 Test con la consulta al CNE simulada como fallida y correo duplicado (`l10n_ve_contact/tests/test_l1on_ve_contact.py`)

## 5. Tests base, version y spec

- [x] 5.1 Tests de validaciones apagadas, por compania, general y envio de un solo campo (`l10n_ve_contact/tests/test_l1on_ve_contact.py`)
- [x] 5.2 Subir la version del modulo a `17.0.0.0.8` (`l10n_ve_contact/__manifest__.py`)
- [x] 5.3 Escribir proposal, spec y este `tasks.md` (`openspec/changes/fix-ta-78845-contact-duplicate-validation/`)

## 6. Pendientes

- [x] 6.1 Ejecutar los tests en una instancia v17: `-u l10n_ve_contact --test-tags res_partner` (corrida previa a esta ronda: 28 tests OK, 0 fallos)
- [ ] 6.2 Repetir la corrida en v17 con los cambios de `write` (`parent_id`/`is_company`) y los tests nuevos (sin archivo; validacion)
- [ ] 6.3 Decision del lider tecnico sobre los puntos de "Pendiente de decision" de `proposal.md`
- [ ] 6.4 Archivar el change al mergear: mover a `openspec/specs/l10n_ve_contact/spec.md` (`openspec/changes/fix-ta-78845-contact-duplicate-validation/`)
