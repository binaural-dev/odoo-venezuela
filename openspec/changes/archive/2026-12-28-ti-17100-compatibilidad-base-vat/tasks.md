## 1. l10n_ve_contact — compatibilidad con base_vat

- [x] 1.1 Renombrar `_check_vat` a `_check_vat_ve_digits` y llamarlo solo con país Venezuela
- [x] 1.2 Override de `_run_vat_checks` para Venezuela
- [x] 1.3 `base_vat` en `depends`; versión 19.0.1.9.5
- [x] 1.4 Pruebas nuevas y ajustadas

## 2. Verificación

- [x] 2.1 Suite de `l10n_ve_contact` en `deps19` sobre maintenance-19.0: 32 ejecutadas, 0 fallos, 0 errores (3 omitidas), cobertura 77 %
- [ ] 2.2 Instalación limpia en el staging de contabilidad
