## 1. l10n_ve_contact — RIF/CI solo con dígitos en el servidor

- [x] 1.1 `models/res_partner.py`: `_check_vat_format_by_prefix` valida el formato por prefijo solo para contactos con país Venezuela
- [x] 1.2 `tests/test_l1on_ve_contact.py`: casos del ticket, pasaporte, escritura sobre contacto existente, extranjeros y contacto sin país; `test_check_vat_invalid_characters` fija el valor por SQL
- [x] 1.3 `i18n/es_VE.po`: mensajes nuevos
- [x] 1.4 Versión 19.0.1.9.4 en `__manifest__.py`
- [x] 1.5 `openspec/specs/l10n_ve_contact/spec.md`: criterio permanente y validación en el servidor

## 2. Verificación

- [x] 2.1 Suite de `l10n_ve_contact` en `deps19` sobre maintenance-19.0: 29 ejecutadas, 0 fallos, 0 errores (3 omitidas), cobertura 77 %
