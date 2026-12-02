## Why

Con las validaciones de duplicados apagadas, crear o editar un contacto con NIF o correo
repetido lanzaba un `ValidationError` con mensaje vacio. Ademas, la validacion del NIF solo se
ejecutaba cuando el formulario enviaba a la vez `prefix_vat` y `vat`, por lo que un envio con un
solo campo no se validaba.

## What Changes

- Con ambas validaciones apagadas, la verificacion de NIF y de correo duplicado no hace nada.
- El NIF se valida despues de crear o escribir, con los valores finales del contacto
  (`prefix_vat` y `vat` del registro), aunque el envio traiga solo uno de los dos campos.
- Tests para los tres modos: validaciones apagadas, por compania y general.
- Version de `l10n_ve_contact` a `17.0.0.0.8`.

## Impact

- Modulo: `l10n_ve_contact` (`res.partner`: `check_duplicate_vat`, `check_duplicate_email`,
  `create`, `write`).
- Sin cambios de esquema ni de vistas; no hay textos nuevos para traducir.
