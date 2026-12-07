## 1. l10n_ve_location — duplicados de ciudades y estados

- [x] 1.1 `utils.normalize_name` como única regla de normalización
- [x] 1.2 `res.country.city._check_name_normalized_unique` (nombre normalizado por estado y país)
- [x] 1.3 `res.country.state._check_name_normalized_unique_in_country` (omitida en `install_mode`)
- [x] 1.4 Pre-migración 19.0.1.3.0 que une estados y ciudades repetidos y mueve sus referencias
- [x] 1.5 `no_quick_create` en estado y ciudad del contacto
- [x] 1.6 Traducciones es_VE de los mensajes nuevos
- [x] 1.7 Pruebas con `Form` (validación) y de la migración (tag `l10n_ve_location`)

## 2. Verificación

- [x] 2.1 Correr el tag `l10n_ve_location` en base limpia
- [x] 2.2 Actualizar (`-u`) una base con duplicados en la versión anterior: la migración los une y el índice se crea sin error
- [ ] 2.3 Staging: confirmar que el build ya no registra `could not create unique index`
